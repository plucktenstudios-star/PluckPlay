"""The Electron catalog adapter. Playback, import and storage remain in PluckPlay."""
import json
import os
import re
import sqlite3
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from itertools import chain
from pathlib import Path
from threading import Event, Lock
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parent
if not getattr(sys, 'frozen', False):
    BASE = BASE.parent
sys.path.insert(0, str(BASE))

import artwork
import catalog
import media_details
import official_catalog
import tmdb
from classification import normalize, words
from film_versions import FilmIndex, version_labels
from player import locate_vlc
from public_profile import PublicProfile

KINDS = {'Filmes': 'film', 'Séries': 'series', 'TV ao vivo': 'live'}
SEASON = re.compile(r'\bS(\d{1,3})[\s._-]*E(\d{1,4})\b', re.I)
ACTIVE = '(personal=1 OR official=1)'
REFERENCE = re.compile(r'([mfs]):([1-9]\d{0,15})')


def database():
    profile = 'PluckPlayPublic' if os.environ.get('PLUCKPLAY_PUBLIC_CONFIG') else 'PluckPlay'
    default = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / profile / 'catalog.db'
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
    details = {}
    for field in ('tmdb_details', 'official_details'):
        try:
            details.update((key, value) for key, value in media_details.decode(row[field]).items() if value)
        except ValueError:
            continue
    return details


def duration(minutes):
    if not minutes or minutes < 1:
        return ''
    hours, rest = divmod(int(minutes), 60)
    return f'{hours}h {rest:02}min' if hours else f'{rest} min'


def cover_reference(row, details):
    return next((url for value in (details.get('poster', ''), row['tmdb_poster'], row['official_poster'], row['logo'])
                 if (url := public_art(value))), '')


def title_metadata(details):
    rating = details.get('rating', 0)
    fields = {'title': details.get('title'), 'poster': public_art(details.get('poster', '')),
              'backdrop': public_art(details.get('backdrop', '')), 'year': details.get('release', '')[:4],
              'runtime': duration(details.get('runtime')), 'certification': details.get('certificate'),
              'genres': details.get('genres'), 'overview': details.get('overview'),
              'rating': rating if details.get('votes') and 0 < rating <= 10 else None}
    return {field: value for field, value in fields.items() if value}


class MetadataLookup:
    def __init__(self, db, public=None):
        self.db = db
        self.public = public
        self.posters = artwork.PosterLookup(db)
        self.locks = tuple(Lock() for _ in range(32))

    def enrich(self, reference, full):
        match = REFERENCE.fullmatch(reference)
        if not match or type(full) is not bool:
            raise ValueError('Título inválido.')
        with closing(catalog.connect(self.db)) as connection:
            row = connection.execute(f'SELECT * FROM media WHERE id=? AND {ACTIVE}', (int(match[2]),)).fetchone()
            if row is None or row['kind'] == 'TV ao vivo':
                return {}
            details = metadata(row)
            media, title, year, alternate = media_details.identity(row['name'], row['kind'])
            normalized = words(alternate or title).strip()
            if not normalized:
                return {}
            key = '\x1f'.join((media, normalized, year))
            with self.locks[hash(key) % len(self.locks)]:
                saved = connection.execute('SELECT details,checked FROM official_detail_cache WHERE title=?', (key,)).fetchone()
                fresh = saved and time.time() - saved['checked'] < (30 if saved['details'] else 3) * 86400
                if fresh and saved['details']:
                    details = {**details, **media_details.decode(saved['details'])}
                if full:
                    if not fresh and not all(details.get(field) for field in ('poster', 'backdrop', 'overview', 'rating', 'votes')):
                        fetched = self.fetch(connection, row, key)
                        if fetched:
                            details = {**details, **fetched}
                    encoded = media_details.encode(details)
                    if encoded and encoded != row['tmdb_details']:
                        catalog.set_details(connection, row['id'], row['name'], encoded, details.get('poster', ''))
                    if details.get('genres'):
                        with connection:
                            connection.executemany(
                                'INSERT OR IGNORE INTO media_tags (media_id, facet, label) VALUES (?, ?, ?)',
                                [(row['id'], 'genre', g) for g in details['genres'] if isinstance(g, str) and g.strip()])
                    return title_metadata(details)
                poster = cover_reference(row, details)
                if self.public and not poster:
                    cached = self.public.metadata(row['url'], False)
                    poster = public_art(cached.get('poster', ''))
                    if poster:
                        catalog.set_details(connection, row['id'], row['name'], media_details.encode({**details, **cached}), poster)
                elif not poster:
                    poster = self.posters.resolve((media, normalized, year), [row])
                return {'poster': poster} if poster else {}

    def fetch(self, connection, row, key):
        with self.posters.lock:
            if time.monotonic() < self.posters.paused_until:
                return {}
        try:
            if self.public:
                details = self.public.metadata(row['url'], True)
            else:
                credential = tmdb.saved_credential(connection)
                if credential:
                    details = media_details.fetch(tmdb.Client(credential, self.posters.stop), row['name'], row['kind'])
                else:
                    details = remote_tmdb(row['name'], row['kind'])
                    if not details:
                        return {}
        except tmdb.TmdbError as error:
            with self.posters.lock:
                self.posters.paused_until = time.monotonic() + (60 if error.status in (401, 403, 429) else 15)
            return {}
        with connection:
            connection.execute('INSERT OR REPLACE INTO official_detail_cache VALUES (?, ?, ?)',
                               (key, media_details.encode(details), int(time.time())))
        return details


def remote_tmdb(name, kind):
    candidates = (Path.cwd() / 'tmdb-proxy.json', Path(__file__).resolve().parent / 'tmdb-proxy.json')
    config_path = next((path for path in candidates if path.is_file()), None)
    if config_path is None:
        return {}
    try:
        key = json.loads(config_path.read_text(encoding='utf-8')).get('publishableKey', '')
    except (OSError, ValueError):
        return {}
    if not key:
        return {}
    _, title, year, _ = media_details.identity(name, kind)
    if not title:
        return {}
    params = {'title': title, 'kind': KINDS.get(kind, 'film'), 'full': '1'}
    if year:
        params['year'] = year
    url = 'https://owslvysogpudchvhrafh.supabase.co/functions/v1/pluckplay-tmdb?' + urlencode(params)
    try:
        with urlopen(Request(url, headers={'Accept': 'application/json', 'apikey': key}), timeout=8) as response:
            if response.status != 200:
                return {}
            raw = json.loads(response.read(524288).decode('utf-8'))
    except Exception:
        return {}
    if not isinstance(raw, dict) or not raw:
        return {}
    out = {}
    for field in ('poster', 'backdrop', 'overview', 'genres'):
        if raw.get(field):
            out[field] = raw[field]
    if raw.get('year'):
        out['release'] = str(raw['year'])
    if raw.get('certification'):
        out['certificate'] = raw['certification']
    if isinstance(raw.get('rating'), (int, float)) and raw['rating'] > 0:
        out['rating'] = raw['rating']
        out['votes'] = 1
    return out


class Library:
    def __init__(self, db):
        self.db = db
        catalog.initialize(db)
        self.conn = catalog.connect(db)
        self.conn.execute('PRAGMA temp_store=MEMORY')
        self.backfill_genres()
        self.films = FilmIndex(self.conn)
        config = os.environ.get('PLUCKPLAY_PUBLIC_CONFIG')
        self.public = PublicProfile(config) if config else None
        self.series_signature = None
        self.series_version = None

    def backfill_genres(self):
        rows = self.conn.execute(f"""SELECT id, tmdb_details, official_details FROM media
            WHERE {ACTIVE} AND kind='Filmes' AND (tmdb_details<>'' OR official_details<>'')""").fetchall()
        tags = []
        for row in rows:
            for field in ('tmdb_details', 'official_details'):
                if row[field]:
                    for g in media_details.decode(row[field]).get('genres') or ():
                        if isinstance(g, str) and g.strip():
                            tags.append((row['id'], 'genre', g.strip()))
        if tags:
            with self.conn:
                self.conn.executemany('INSERT OR IGNORE INTO media_tags (media_id, facet, label) VALUES (?, ?, ?)', tags)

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
        if match[1] == 'f' and row['kind'] != 'Filmes':
            raise ValueError('Filme indisponível.')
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
        if genres is None:
            genres = catalog.tags_by_media(self.conn, [row['id']]).get(row['id'], {}).get('genre', [])
        title = group or details.get('title') or row['name']
        _, _, year, _ = media_details.identity(row['name'], row['kind'])
        item = {
            'id': ref or f"m:{row['id']}", 'kind': KINDS[row['kind']], 'title': title,
            'group': row['grp'], 'genres': details.get('genres') or genres[:4],
            'poster': cover_reference(row, details), 'backdrop': public_art(details.get('backdrop', '')),
            'year': details.get('release', '')[:4] or year, 'overview': details.get('overview', ''),
            'runtime': duration(details.get('runtime')), 'certification': details.get('certificate', ''),
            'favorite': bool(row['favorite']),
        }
        if details.get('votes') and 0 < details.get('rating', 0) <= 10:
            item['rating'] = details['rating']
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
        rows = list(rows)
        tags = catalog.tags_by_media(self.conn, [row['id'] for row in rows])
        items, seen = [], set()
        for row in rows:
            if row['kind'] == 'Filmes':
                group = self.films.group(row['id'])
                if not group or group['id'] in seen:
                    continue
                seen.add(group['id'])
                items.append(self.film_card(group))
            else:
                title = series_name(row['name'])[0] if row['kind'] == 'Séries' else None
                items.append(self.card(row, title, genres=tags.get(row['id'], {}).get('genre', [])))
        return items

    def film_card(self, group, editions=None):
        editions = self.films.editions(group['id']) if editions is None else editions
        row = max(editions, key=lambda item: (bool(item['tmdb_details'] or item['official_details']),
                                              bool(item['tmdb_poster'] or item['official_poster'] or item['logo'])))
        title = self.card(row, metadata(row).get('title') or group['title'], f"f:{group['id']}")
        if not title['poster']:
            title['poster'] = next((poster for item in editions if (poster := cover_reference(item, metadata(item)))), '')
        title['versionCount'] = len(editions)
        title['favorite'] = any(item['favorite'] for item in editions)
        resume = max((item for item in editions if 0 < item['position'] < item['duration']),
                     key=lambda item: (item['played'], item['id']), default=None)
        if resume:
            title['resumeId'] = f"m:{resume['id']}"
            title['progress'] = resume['position'] / resume['duration']
            title['resumeLabel'] = f"Restam {max(1, (resume['duration'] - resume['position']) // 60000)} min"
        return title

    def series_id(self, name):
        self.prepare_series()
        title, _, _ = series_name(name)
        return self.conn.execute('SELECT id,title,key FROM pp_series WHERE key=?', (normalize(title) or title.lower(),)).fetchone()

    def home(self):
        watched = self.cards(catalog.recent(self.conn, watched=True, limit=20))[:9]
        detailed = self.cards(self.conn.execute(f"""SELECT * FROM media WHERE {ACTIVE}
            AND kind='Filmes' AND (tmdb_details<>'' OR official_details<>'')
            ORDER BY played DESC,added DESC,id DESC LIMIT 12""").fetchall())
        covered = self.cards(catalog.recent(self.conn, limit=80 if self.public else 32, kind='Filmes', covered=True))
        recent = covered[:16]
        features = [item for item in detailed if item['backdrop']][:4] or [item for item in recent if item['poster']][:3]
        if not features:
            features = self.cards(catalog.recent(self.conn, limit=1, kind='Filmes'))
        films = self.cards(catalog.recent(self.conn, limit=26, kind='Filmes'))
        if self.public:
            shown = {item['id'] for item in (*features, *recent)}
            ready = [item for item in covered if item['poster'] and item['id'] not in shown][:9]
            chosen = {item['id'] for item in ready}
            films = ready + [item for item in films if item['id'] not in chosen]
        series = []
        seen = set()
        candidates = catalog.recent(self.conn, limit=1600, kind='Séries')
        if self.public:
            candidates = chain(catalog.recent(self.conn, limit=1600, kind='Séries', covered=True), candidates)
        for row in candidates:
            title = series_name(row['name'])[0]
            key = normalize(title)
            if key in seen:
                continue
            seen.add(key)
            series.append(self.card(row, title))
            if len(series) == 9:
                break
        live = self.cards(catalog.recent(self.conn, limit=12, kind='TV ao vivo', covered=True)) or self.cards(catalog.recent(self.conn, limit=12, kind='TV ao vivo'))
        if not features:
            features = [item for item in live if item['poster']][:5] or live[:1]
        if not recent:
            recent = [item for item in live if item['poster']][:12]
        genres = self.genres('film')[:16] or self.genres('live')[:16]
        return {'features': features, 'watching': watched, 'around': recent,
                'films': films[:12], 'series': series, 'live': live[:12],
                'genres': genres}

    def genres(self, kind):
        group = next((label for label, value in KINDS.items() if value == kind), '')
        if group == 'Filmes':
            filters = catalog.film_filters(self.conn)
            groups = [row[0] for row in self.conn.execute(
                f"SELECT DISTINCT grp FROM media WHERE {ACTIVE} AND kind='Filmes' AND grp<>'' AND lower(grp)<>'filmes' ORDER BY grp COLLATE NOCASE LIMIT 40")]
            return list(dict.fromkeys([*filters['genre'], *groups, *filters['studio']]))[:50]
        if group:
            return [row[0] for row in self.conn.execute(
                f'SELECT DISTINCT grp FROM media WHERE {ACTIVE} AND kind=? ORDER BY grp COLLATE NOCASE LIMIT 70', (group,))]
        return []

    def listing(self, query):
        limit = min(75, max(1, int(query.get('limit', 60))))
        offset = max(0, int(query.get('offset', 0)))
        kind = query.get('kind')
        if kind and kind not in KINDS.values():
            return {'items': [], 'more': False}
        words = normalize(str(query.get('term') or '')[:180]).split()
        genre = str(query.get('genre') or '')[:256]
        mine = bool(query.get('mine'))
        selects, args = [], []
        if not kind or kind in ('film', 'live'):
            filters = [ACTIVE, *('instr(m.search_text,?)>0' for _ in words)]
            filter_args = list(words)
            if genre:
                filters.append('(m.grp=? OR m.id IN (SELECT media_id FROM media_tags WHERE label=?))')
                filter_args.extend((genre, genre))
            if mine:
                filters.append('m.favorite=1')
            where = ' AND '.join(filters)
            if not kind or kind == 'film':
                self.films.prepare()
                selects.append(f'''SELECT f.id,f.title,'f' AS reference FROM pp_films f
                    JOIN pp_film_editions e ON e.film_id=f.id JOIN media m ON m.id=e.id WHERE {where} GROUP BY f.id''')
                args.extend(filter_args)
            if not kind or kind == 'live':
                selects.append(f"SELECT m.id,m.name AS title,'m' AS reference FROM media m WHERE m.kind='TV ao vivo' AND {where}")
                args.extend(filter_args)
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
            selects.append(f"SELECT s.id,s.title,'s' AS reference FROM pp_series s WHERE {' AND '.join(filters)}")
        rows = self.conn.execute(f"""SELECT * FROM ({' UNION ALL '.join(selects)})
            ORDER BY title COLLATE NOCASE,id LIMIT ? OFFSET ?""", [*args, limit + 1, offset]).fetchall()
        window = rows[:limit]
        ids = [row['id'] for row in window]
        records = {row['id']: row for row in self.conn.execute(f"SELECT * FROM media WHERE id IN ({','.join('?' for _ in ids)})", ids)}
        tags = catalog.tags_by_media(self.conn, ids)
        items = [self.film_card(row) if row['reference'] == 'f' else self.card(
            records[row['id']], row['title'] if row['reference'] == 's' else None,
            f"{row['reference']}:{row['id']}", tags.get(row['id'], {}).get('genre', [])) for row in window]
        return {'items': items, 'more': len(rows) > limit}

    def build_detail(self, reference):
        row, series = self.get(reference)
        if row['kind'] == 'Filmes':
            group = self.films.group(row['id'])
            editions = self.films.editions(group['id'])
            title = self.film_card(group, editions)
            variants = [{'id': f"m:{item['id']}", 'labels': version_labels(item['name']) or ['Padrão'],
                         'name': item['name'], 'resume': title.get('resumeId') == f"m:{item['id']}"} for item in editions]
            variants.sort(key=lambda variant: ('Legendado' in variant['labels'], variant['labels'] != ['Padrão'], len(variant['labels'])))
            tags = catalog.tags_by_media(self.conn, [item['id'] for item in editions])
            categories = [label for group_tags in tags.values() for label in group_tags.get('studio', []) + group_tags.get('genre', [])]
            related = self.listing({'kind': 'film', 'genre': categories[0] if categories else row['grp'], 'limit': 48})['items']
            pool = [item for item in related if item['id'] != title['id']]
            pool.sort(key=lambda item: zlib.crc32(f"{row['id']}:{item['id']}".encode()))
            return {'title': title, 'seasons': [], 'versions': variants,
                    'related': pool[:8]}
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
            related = self.listing({'kind': 'series', 'genre': row['grp'], 'limit': 36})['items']
            pool = [item for item in related if item['id'] != reference]
            pool.sort(key=lambda item: zlib.crc32(f"{reference}:{item['id']}".encode()))
            related = pool[:6]
        else:
            related = self.cards(self.conn.execute(f'''SELECT * FROM (SELECT * FROM media WHERE {ACTIVE} AND kind=? AND grp=? AND id<>?
                ORDER BY (tmdb_poster<>'' OR official_poster<>'' OR logo<>'') DESC,id DESC LIMIT 48)''',(row['kind'], row['grp'], row['id'])).fetchall())
            related.sort(key=lambda item: zlib.crc32(f"{row['id']}:{item['id']}".encode()))
            related = related[:8]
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
        if row['kind'] == 'Filmes':
            group = self.films.group(row['id'])
            editions = self.films.editions(group['id'])
            if not any(item['favorite'] for item in editions):
                return catalog.favorite(self.conn, group['id'])
            with self.conn:
                self.conn.execute('UPDATE media SET favorite=0 WHERE id IN (SELECT id FROM pp_film_editions WHERE film_id=?)',
                                  (group['id'],))
            return False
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
        self.films.signature = None
        return f'Catálogo oficial atualizado com {total:,} itens.'.replace(',', '.')

    def bootstrap(self):
        if not self.public:
            return
        try:
            official_catalog.sync(self.db, self.public.seed, origin=self.public.catalog_url,
                                  playback_allowed=self.public.stream_id, headers=self.public.headers, local_first=True)
        except (OSError, ValueError, EOFError, sqlite3.Error):
            if not self.conn.execute('SELECT 1 FROM media WHERE official=1 LIMIT 1').fetchone():
                raise
        if not self.conn.execute('SELECT 1 FROM media WHERE official=1 LIMIT 1').fetchone():
            raise ValueError('Catálogo público indisponível.')
        self.films.signature = self.series_signature = None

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
        self.films.signature = None
        return f'Playlist importada com {total:,} itens.'.replace(',', '.')

    def play(self, reference):
        if reference == 'demo':
            return 'demo'
        row, series = self.get(reference)
        if self.public and not self.public.stream_id(row['url']):
            raise ValueError('Endereço de reprodução indisponível.')
        if reference.startswith('f:'):
            film = self.film_card(self.films.group(row['id']))
            return self.play(film.get('resumeId') or f"m:{row['id']}")
        if not series:
            return str(row['id'])
        episode = self.conn.execute('''SELECT m.id FROM pp_episodes e JOIN media m USING(id)
            WHERE e.key=? ORDER BY (m.position>0 AND m.duration>m.position) DESC,m.played DESC,e.season,e.number,e.id LIMIT 1''',
            (series['key'],)).fetchone()
        return self.play(f'm:{episode[0]}')


def serve():
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    output_lock = Lock()
    with closing_library() as library, ThreadPoolExecutor(max_workers=4) as workers:
        lookup = MetadataLookup(library.db, library.public)
        methods = {'home': library.home, 'list': library.listing, 'genres': library.genres,
                   'detail': library.build_detail, 'episodes': library.episodes, 'favorite': library.favorite,
                   'play': library.play, 'playbackSettings': library.playback_settings}
        if library.public:
            methods['bootstrap'] = library.bootstrap
        else:
            methods.update(importPlaylist=library.import_playlist, sync=library.sync, setVlc=library.set_vlc, setTmdb=library.set_tmdb)

        def reply(command, method=None):
            try:
                operation = method or methods[command['operation']]
                response = {'id': command['id'], 'value': operation(*command.get('args', []))}
            except (OSError, TypeError, KeyError, ValueError, EOFError, sqlite3.Error, tmdb.TmdbError, tmdb.Cancelled):
                response = {'id': command.get('id') if isinstance(command, dict) else None,
                            'error': 'Não foi possível concluir a operação do catálogo.'}
            with output_lock:
                print(json.dumps(response, ensure_ascii=False, separators=(',', ':')), flush=True)

        for line in sys.stdin:
            try:
                command = json.loads(line)
            except ValueError:
                continue
            if isinstance(command, dict) and command.get('operation') == 'enrichTitle':
                workers.submit(reply, command, lookup.enrich)
            else:
                reply(command)


@contextmanager
def closing_library():
    library = Library(database())
    with closing(library.conn):
        yield library


if __name__ == '__main__':
    serve()
