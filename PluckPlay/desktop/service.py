"""The Electron catalog adapter. Playback, import and storage remain in PluckPlay."""
import json
import os
import re
import sqlite3
import sys
from threading import Event
from contextlib import closing, contextmanager
from pathlib import Path

BASE = Path(__file__).resolve().parent
if not getattr(sys, 'frozen', False):
    BASE = BASE.parent
sys.path.insert(0, str(BASE))

import catalog
import media_details
import official_catalog
import tmdb
from classification import normalize
from player import locate_vlc

KINDS = {'Filmes': 'film', 'Séries': 'series', 'TV ao vivo': 'live'}
SEASON = re.compile(r'\bS(\d{1,3})[\s._-]*E(\d{1,4})\b', re.I)
ACTIVE = '(personal=1 OR official=1)'
REFERENCE = re.compile(r'([ms]):([1-9]\d{0,15})')


def database():
    default = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'PluckPlay' / 'catalog.db'
    return Path(os.environ.get('PLUCKPLAY_DESKTOP_DB', default))


def series_name(name):
    match = SEASON.search(name)
    if not match:
        return name, 0, 0
    title = name[:match.start()].rstrip(' -:._|') or name
    return title, int(match[1]), int(match[2])


def public_art(value):
    return official_catalog.public_address(value) if value.startswith('https://') else ''


def metadata(row):
    if not (row['official_details'] or row['tmdb_details']):
        return {}
    try:
        return media_details.decode(row['official_details'] or row['tmdb_details'])
    except ValueError:
        return {}


def duration(minutes):
    if not minutes or minutes < 1:
        return ''
    hours, rest = divmod(int(minutes), 60)
    return f'{hours}h {rest:02}min' if hours else f'{rest} min'


class Library:
    def __init__(self, db):
        self.db = db
        catalog.initialize(db)
        self.conn = catalog.connect(db)
        self.conn.execute('PRAGMA temp_store=MEMORY')
        self.series_signature = None
        self.series_version = None

    def prepare_series(self):
        version = self.conn.execute('PRAGMA data_version').fetchone()[0]
        if self.series_signature and version == self.series_version:
            return
        signature = tuple(self.conn.execute(f"""SELECT count(*),max(id),max(added) FROM media
            WHERE kind='Séries' AND {ACTIVE}""").fetchone())
        self.series_version = version
        if signature == self.series_signature:
            return
        with self.conn:
            self.conn.execute('DROP TABLE IF EXISTS temp.pp_series')
            self.conn.execute('DROP TABLE IF EXISTS temp.pp_episodes')
            self.conn.execute('''CREATE TEMP TABLE pp_episodes (
                id INTEGER PRIMARY KEY, key TEXT, title TEXT, season INTEGER, number INTEGER)''')
            source = self.conn.execute(f"SELECT id,name FROM media WHERE kind='Séries' AND {ACTIVE}")

            def episodes():
                keys = {}
                for row in source:
                    title, season, episode = series_name(row['name'])
                    if title not in keys:
                        keys[title] = normalize(title) or title.lower()
                    yield row['id'], keys[title], title, season, episode

            self.conn.executemany('INSERT INTO pp_episodes VALUES(?,?,?,?,?)', episodes())
            self.conn.execute('CREATE INDEX temp.pp_episode_group ON pp_episodes(key,season,number,id)')
            self.conn.execute('''CREATE TEMP TABLE pp_series AS SELECT min(e.id) AS id,e.key,e.title,m.grp
                FROM pp_episodes e JOIN media m USING(id) GROUP BY e.key''')
            self.conn.execute('CREATE UNIQUE INDEX temp.pp_series_id ON pp_series(id)')
            self.conn.execute('CREATE UNIQUE INDEX temp.pp_series_key ON pp_series(key)')
        self.series_signature = signature

    def get(self, reference):
        match = REFERENCE.fullmatch(reference)
        if not match:
            raise ValueError('Título inválido.')
        self_id = int(match[2])
        row = self.conn.execute(f'SELECT * FROM media WHERE id=? AND {ACTIVE}', (self_id,)).fetchone()
        if row is None:
            raise ValueError('Título indisponível.')
        if match[1] == 's':
            self.prepare_series()
            group = self.conn.execute('SELECT * FROM pp_series WHERE id=?', (self_id,)).fetchone()
            if group is None:
                raise ValueError('Série indisponível.')
        else:
            group = None
        return row, group

    def card(self, row, group=None, ref=None, genres=None):
        details = metadata(row)
        poster = next((url for value in (details.get('poster', ''), row['tmdb_poster'], row['official_poster'], row['logo'])
                       if (url := public_art(value))), '')
        if genres is None:
            genres = catalog.tags_by_media(self.conn, [row['id']]).get(row['id'], {}).get('genre', [])
        title = group or details.get('title') or row['name']
        _, _, year, _ = media_details.identity(row['name'], row['kind'])
        item = {
            'id': ref or f"m:{row['id']}", 'kind': KINDS[row['kind']], 'title': title,
            'group': row['grp'], 'genres': details.get('genres') or genres[:4],
            'poster': poster, 'backdrop': public_art(details.get('backdrop', '')),
            'year': details.get('release', '')[:4] or year, 'overview': details.get('overview', ''),
            'runtime': duration(details.get('runtime')), 'certification': details.get('certificate', ''),
            'favorite': bool(row['favorite']),
        }
        if row['duration'] > row['position'] > 0:
            item['progress'] = row['position'] / row['duration']
            item['resumeId'] = f"m:{row['id']}"
            if row['kind'] == 'Séries':
                _, season, episode = series_name(row['name'])
                item['resumeLabel'] = f'T{season} · E{episode}' if season and episode else row['name']
            else:
                item['resumeLabel'] = f"Restam {max(1, (row['duration'] - row['position']) // 60000)} min"
        return item

    def cards(self, rows):
        tags = catalog.tags_by_media(self.conn, [row['id'] for row in rows])
        return [self.card(row, genres=tags.get(row['id'], {}).get('genre', [])) for row in rows]

    def series_id(self, name):
        self.prepare_series()
        title, _, _ = series_name(name)
        return self.conn.execute('SELECT id,title,key FROM pp_series WHERE key=?', (normalize(title) or title.lower(),)).fetchone()

    def home(self):
        watched = []
        for row in catalog.recent(self.conn, watched=True, limit=9):
            if row['kind'] == 'Séries':
                # Defer indexing all episodes until a series is selected.
                watched.append(self.card(row, series_name(row['name'])[0], f"m:{row['id']}"))
            else:
                watched.append(self.card(row))
        detailed = self.cards(self.conn.execute(f"""SELECT * FROM media WHERE {ACTIVE}
            AND kind='Filmes' AND (tmdb_details<>'' OR official_details<>'')
            ORDER BY played DESC,added DESC,id DESC LIMIT 12""").fetchall())
        recent = self.cards(catalog.recent(self.conn, limit=16, kind='Filmes', covered=True))
        features = [item for item in detailed if item['backdrop']][:4] or [item for item in recent if item['poster']][:3]
        if not features:
            features = self.cards(catalog.recent(self.conn, limit=1, kind='Filmes'))
        series = []
        seen = set()
        candidates = self.conn.execute(f"""SELECT * FROM media WHERE kind='Séries' AND {ACTIVE}
            ORDER BY added DESC,id DESC LIMIT 1600""")
        for row in candidates:
            title = series_name(row['name'])[0]
            key = normalize(title)
            if key in seen:
                continue
            seen.add(key)
            series.append(self.card(row, title))
            if len(series) == 9:
                break
        return {'features': features, 'watching': watched, 'around': recent,
                'films': self.cards(catalog.recent(self.conn, limit=12, kind='Filmes')), 'series': series,
                'genres': self.genres('film')[:16]}

    def genres(self, kind):
        group = next((label for label, value in KINDS.items() if value == kind), '')
        if group == 'Filmes':
            filters = catalog.film_filters(self.conn)
            return list(dict.fromkeys([*filters['genre'], *filters['studio']]))[:50]
        if group:
            return [row[0] for row in self.conn.execute(
                f'SELECT DISTINCT grp FROM media WHERE {ACTIVE} AND kind=? ORDER BY grp COLLATE NOCASE LIMIT 70', (group,))]
        return []

    def listing(self, query):
        limit = min(75, max(1, int(query.get('limit', 60))))
        offset = max(0, int(query.get('offset', 0)))
        kind = query.get('kind')
        words = normalize(str(query.get('term') or '')[:180]).split()
        genre = str(query.get('genre') or '')[:256]
        mine = bool(query.get('mine'))
        selects, args = [], []
        if kind != 'series':
            filters = [ACTIVE, "kind<>'Séries'"]
            if kind:
                filters.append('kind=?')
                args.append(next((name for name, value in KINDS.items() if value == kind), ''))
            for word in words:
                filters.append('instr(search_text,?)>0')
                args.append(word)
            if genre:
                filters.append('(grp=? OR id IN (SELECT media_id FROM media_tags WHERE label=?))')
                args.extend((genre, genre))
            if mine:
                filters.append('favorite=1')
            selects.append(f"SELECT id,name AS title,0 AS grouped FROM media WHERE {' AND '.join(filters)}")
        if not kind or kind == 'series':
            self.prepare_series()
            filters = ['1']
            for word in words:
                filters.append('instr(s.key,?)>0')
                args.append(word)
            if genre:
                filters.append('s.grp=?')
                args.append(genre)
            if mine:
                filters.append('''EXISTS (SELECT 1 FROM pp_episodes e JOIN media m USING(id)
                    WHERE e.key=s.key AND m.favorite=1)''')
            selects.append(f"SELECT s.id,s.title,1 AS grouped FROM pp_series s WHERE {' AND '.join(filters)}")
        rows = self.conn.execute(f"""SELECT * FROM ({' UNION ALL '.join(selects)})
            ORDER BY title COLLATE NOCASE,id LIMIT ? OFFSET ?""", [*args, limit + 1, offset]).fetchall()
        window = rows[:limit]
        ids = [row['id'] for row in window]
        records = {row['id']: row for row in self.conn.execute(f"SELECT * FROM media WHERE id IN ({','.join('?' for _ in ids)})", ids)}
        tags = catalog.tags_by_media(self.conn, ids)
        items = [self.card(records[row['id']], row['title'] if row['grouped'] else None,
                 f"{'s' if row['grouped'] else 'm'}:{row['id']}", tags.get(row['id'], {}).get('genre', [])) for row in window]
        return {'items': items, 'more': len(rows) > limit}

    def build_detail(self, reference):
        row, series = self.get(reference)
        if series is None and row['kind'] == 'Séries':
            series = self.series_id(row['name'])
            if series:
                return self.build_detail(f"s:{series['id']}")
        title = self.card(row, series['title'] if series else None, reference)
        seasons = []
        if series:
            seasons = [{'number': entry[0], 'name': f'Temporada {entry[0]}' if entry[0] else 'Episódios',
                        'episodes': []} for entry in self.conn.execute(
                'SELECT DISTINCT season FROM pp_episodes WHERE key=? ORDER BY season', (series['key'],))]
            if seasons:
                title['runtime'] = f"{len(seasons)} {'temporada' if len(seasons) == 1 else 'temporadas'}"
            previous = self.conn.execute('''SELECT m.*,e.season FROM pp_episodes e JOIN media m USING(id)
                WHERE e.key=? AND m.position>0 AND m.duration>m.position ORDER BY m.played DESC,m.id DESC LIMIT 1''',
                (series['key'],)).fetchone()
            if previous:
                title.update(progress=previous['position'] / previous['duration'], resumeId=f"m:{previous['id']}",
                             resumeSeason=previous['season'])
            title['favorite'] = self.series_favorite(series['key'])
        if series:
            related = self.listing({'kind': 'series', 'genre': row['grp'], 'limit': 8})['items']
            related = [item for item in related if item['id'] != reference][:6]
        else:
            related = self.cards(self.conn.execute(f'''SELECT * FROM media WHERE {ACTIVE} AND kind=? AND grp=? AND id<>?
                ORDER BY (tmdb_poster<>'' OR official_poster<>'' OR logo<>'') DESC,id DESC LIMIT 8''',
                (row['kind'], row['grp'], row['id'])).fetchall())
        return {'title': title, 'seasons': seasons, 'related': related}

    def episodes(self, reference, season, offset):
        row, series = self.get(reference)
        if series is None:
            series = self.series_id(row['name']) if row['kind'] == 'Séries' else None
        if not series:
            return {'items': [], 'more': False}
        entries = self.conn.execute('''SELECT e.*,m.name,m.duration,m.tmdb_details,m.official_details
            FROM pp_episodes e JOIN media m USING(id) WHERE e.key=? AND e.season=?
            ORDER BY e.number,e.id LIMIT 25 OFFSET ?''', (series['key'], int(season), max(0, int(offset)))).fetchall()
        items = []
        for entry in entries[:24]:
            details = metadata(entry)
            label = entry['name']
            if match := SEASON.search(label):
                label = label[match.end():].strip(' -:._|') or f"Episódio {entry['number']}"
            items.append({'id': f"m:{entry['id']}", 'title': label,
                          'subtitle': duration(entry['duration'] / 60_000) if entry['duration'] else '',
                          'backdrop': public_art(details.get('backdrop', ''))})
        return {'items': items, 'more': len(entries) > 24}

    def series_favorite(self, key):
        return self.conn.execute('''SELECT 1 FROM pp_episodes e JOIN media m USING(id)
            WHERE e.key=? AND m.favorite=1 LIMIT 1''', (key,)).fetchone() is not None

    def favorite(self, reference):
        row, series = self.get(reference)
        if series is None:
            return catalog.favorite(self.conn, row['id'])
        if not self.series_favorite(series['key']):
            return catalog.favorite(self.conn, row['id'])
        with self.conn:
            self.conn.execute('UPDATE media SET favorite=0 WHERE favorite=1 AND id IN (SELECT id FROM pp_episodes WHERE key=?)',
                              (series['key'],))
        return False

    def sync(self):
        installed = self.db.parent.parent / 'Programs' / 'PluckPlay' / '_internal'
        bundled = installed / official_catalog.BUNDLED_PLAYLIST
        total = official_catalog.sync(self.db, BASE / official_catalog.SNAPSHOT, bundled=bundled)
        if total is None:
            return 'Catálogo oficial já está atualizado.' if catalog.preference(self.conn, 'official_revision') else 'Nenhum catálogo oficial está disponível para sincronizar.'
        self.series_signature = None
        return f'Catálogo oficial atualizado com {total:,} itens.'.replace(',', '.')

    def playback_settings(self):
        vlc = locate_vlc(catalog.preference(self.conn, 'vlc'))
        return {'vlcDirectory': str(vlc) if vlc else '', 'tmdbConfigured': bool(catalog.preference(self.conn, tmdb.CREDENTIAL_PREF))}

    def set_vlc(self, filename):
        executable = Path(filename)
        directory = executable.parent
        if executable.name.lower() != 'vlc.exe' or not executable.is_file() or locate_vlc(str(directory)) != directory:
            raise ValueError('Selecione uma instalação completa do VLC de 64 bits.')
        catalog.set_preference(self.conn, 'vlc', str(directory))
        return self.playback_settings()

    def set_tmdb(self, secret):
        if secret is None:
            catalog.set_preference(self.conn, tmdb.CREDENTIAL_PREF, '')
        else:
            if not isinstance(secret, str) or len(secret) > 2055:
                raise ValueError('Credencial inválida.')
            value = secret.strip() or tmdb.saved_credential(self.conn)
            tmdb.Client(value, Event()).image_base()
            tmdb.save_credential(self.conn, value)
        return self.playback_settings()

    def import_playlist(self, value, source='file'):
        if source not in ('file', 'url') or not isinstance(value, str):
            raise ValueError('Origem de playlist inválida.')
        if source == 'url' and (len(value) > 8192 or not catalog.valid_web(value)):
            raise ValueError('Endereço de playlist inválido.')
        total = catalog.import_playlist(self.db, source, value, lambda _count: None)
        self.series_signature = None
        return f'Playlist importada com {total:,} itens.'.replace(',', '.')

    def play(self, reference):
        if reference == 'demo':
            return 'demo'
        row, series = self.get(reference)
        if not series:
            return str(row['id'])
        return str(self.conn.execute('''SELECT m.id FROM pp_episodes e JOIN media m USING(id)
            WHERE e.key=? ORDER BY (m.position>0 AND m.duration>m.position) DESC,m.played DESC,e.season,e.number,e.id LIMIT 1''',
            (series['key'],)).fetchone()[0])


def serve():
    with closing_library() as library:
        methods = {'home': library.home, 'list': library.listing, 'genres': library.genres,
                   'detail': library.build_detail, 'episodes': library.episodes, 'favorite': library.favorite,
                   'importPlaylist': library.import_playlist, 'sync': library.sync, 'play': library.play,
                   'playbackSettings': library.playback_settings, 'setVlc': library.set_vlc, 'setTmdb': library.set_tmdb}
        for line in sys.stdin:
            command = None
            try:
                command = json.loads(line)
                answer = methods[command['operation']](*command.get('args', []))
                response = {'id': command['id'], 'value': answer}
            except (OSError, TypeError, KeyError, ValueError, EOFError, sqlite3.Error, tmdb.TmdbError):
                response = {'id': command.get('id') if isinstance(command, dict) else None,
                            'error': 'Não foi possível concluir a operação do catálogo.'}
            print(json.dumps(response, ensure_ascii=False, separators=(',', ':')), flush=True)


@contextmanager
def closing_library():
    library = Library(database())
    with closing(library.conn):
        yield library


if __name__ == '__main__':
    serve()
