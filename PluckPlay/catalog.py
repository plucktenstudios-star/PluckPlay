import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from classification import movie_tags, normalize


KINDS = ('TV ao vivo', 'Filmes', 'Séries')
PAGE_SIZE = 18
MAX_BYTES = 200 * 1024 * 1024
MAX_LINE = 64 * 1024
ATTR = re.compile(r'''([\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s,]+))''')
EXTINF = re.compile(r'''^([^"']|"[^"]*"|'[^']*')*?,''')
FILM_SUFFIXES = ('.mp4', '.mkv', '.avi', '.mov', '.webm', '.m4v', '.wmv')
SCOPES = {'all': '(personal=1 OR official=1)', 'personal': 'personal=1', 'official': 'official=1'}
HLS_MARKERS = ('#EXT-X-STREAM-INF:', '#EXT-X-I-FRAME-STREAM-INF:', '#EXT-X-TARGETDURATION:',
               '#EXT-X-MEDIA-SEQUENCE:', '#EXT-X-PLAYLIST-TYPE:', '#EXT-X-PART:', '#EXT-X-MAP:')


def valid_web(address):
    if any(ord(char) < 32 or ord(char) == 127 for char in address):
        return False
    try:
        url = urlsplit(address)
        return url.scheme in ('https', 'http') and bool(url.hostname) and (url.port is None or url.port > 0)
    except ValueError:
        return False


class WebRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not valid_web(newurl):
            raise ValueError('O endereço redireciona para um formato inválido.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def web_open(address, timeout, headers=None):
    if not valid_web(address):
        raise ValueError('Informe um endereço HTTP ou HTTPS válido.')
    return build_opener(WebRedirects()).open(
        Request(address, headers={'User-Agent': 'PluckPlay/1.3', **(headers or {})}), timeout=timeout)


def classify(name, group, address, genre='', studio=''):
    category = normalize(group)
    path = urlsplit(address).path.replace('\\', '/').lower()
    if '/series/' in path or re.search(r'\bs\d{1,2}[\s._-]*e\d{1,3}\b', name, re.I):
        return 'Séries'
    if '/movie/' in path or re.search(r'\b(?:filmes?|movies?|cinema)\b', category):
        return 'Filmes'
    if re.search(r'\b(?:tv ao vivo|canais|esportes?|sports|iptv|live)\b', category) or '/live/' in path:
        return 'TV ao vivo'
    if re.search(r'\b(?:series?|tv shows)\b', category):
        return 'Séries'
    if path.endswith(FILM_SUFFIXES) or re.search(r'\bvod\b', category) or studio.strip() or movie_tags(name, group, genre, studio):
        return 'Filmes'
    return 'TV ao vivo'


def resolve_reference(value, source):
    if not value:
        return ''
    if valid_web(value):
        return value
    if isinstance(source, str):
        address = urljoin(source, value)
        return address if valid_web(address) else ''
    if '://' in value:
        return ''
    try:
        local = (source.parent / value).resolve()
        return str(local) if local.is_file() else ''
    except (OSError, ValueError):
        return ''


def read_lines(stream):
    total = 0
    while raw := stream.readline(MAX_LINE + 1):
        total += len(raw)
        if total > MAX_BYTES:
            raise ValueError('A playlist ultrapassa o limite de 200 MiB.')
        if len(raw) > MAX_LINE:
            raise ValueError('A playlist contém uma linha acima do limite de 64 KiB.')
        try:
            line = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            line = raw.decode('cp1252', errors='replace')
        yield line.strip()


def read_entries(stream, source, playback_source):
    pending = None
    hls = False
    has_record = False
    for line in read_lines(stream):
        upper = line.upper()
        if upper.startswith(HLS_MARKERS) and not has_record:
            hls = True
            continue
        if not line or hls:
            continue
        if upper.startswith('#EXTINF:'):
            content = line.partition(':')[2]
            match = EXTINF.match(content)
            divider = match.end() if match else len(content) + 1
            attrs = {key.lower(): double or single or plain for key, double, single, plain
                     in ATTR.findall(content[:divider - 1])}
            pending = {**(pending or {}), 'name': content[divider:].strip() or attrs.get('tvg-name', ''),
                       'group': attrs.get('group-title', ''), 'logo': attrs.get('tvg-logo', ''),
                       'genre': attrs.get('tvg-genre', '') + ' ' + attrs.get('genre', ''),
                       'studio': ' '.join(attrs.get(key, '') for key in ('tvg-studio', 'studio', 'producer'))}
        elif upper.startswith('#EXTGRP:'):
            pending = pending or {}
            pending['group'] = line.partition(':')[2].strip()
        elif upper.startswith('#EXTVLCOPT:'):
            key, _, value = line.partition(':')[2].partition('=')
            field = {'http-user-agent': 'agent', 'http-referrer': 'referrer'}.get(key.strip().lower())
            if field:
                pending = pending or {}
                pending[field] = ''.join(char for char in value.strip() if ord(char) >= 32)[:2048]
        elif not line.startswith('#'):
            address = resolve_reference(line, source)
            info, pending = pending or {}, None
            if address:
                has_record = True
                fallback = Path(urlsplit(address).path).name if valid_web(address) else Path(address).name
                name = (info.get('name') or fallback or 'Sem título')[:512]
                group = (info.get('group') or 'Sem categoria')[:256]
                logo = resolve_reference(info.get('logo', ''), source)
                genre, studio = info.get('genre', '')[:512], info.get('studio', '')[:512]
                yield (name, group, classify(name, group, address, genre, studio), address, logo,
                       info.get('agent', ''), info.get('referrer', ''), genre, studio,
                       normalize(name + ' ' + group))
    if hls:
        name = (Path(urlsplit(str(source)).path).stem if isinstance(source, str) else source.stem)
        name = name[:512] or 'Transmissão HLS'
        yield (name, 'Transmissões', 'TV ao vivo', playback_source, '', '', '', '', '',
               normalize(name + ' Transmissões'))


def connect(db):
    connection = sqlite3.connect(db, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.create_function('normalized', 1, normalize, deterministic=True)
    return connection


def initialize(db):
    db.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(db)) as connection, connection:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('''CREATE TABLE IF NOT EXISTS media (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, grp TEXT NOT NULL,
            kind TEXT NOT NULL, url TEXT NOT NULL UNIQUE, favorite INTEGER DEFAULT 0,
            played INTEGER DEFAULT 0)''')
        columns = {row['name'] for row in connection.execute('PRAGMA table_info(media)')}
        for field, schema in {'logo': "TEXT NOT NULL DEFAULT ''", 'agent': "TEXT NOT NULL DEFAULT ''",
                              'referrer': "TEXT NOT NULL DEFAULT ''", 'added': 'INTEGER NOT NULL DEFAULT 0',
                              'position': 'INTEGER NOT NULL DEFAULT 0', 'duration': 'INTEGER NOT NULL DEFAULT 0',
                              'genre_hint': "TEXT NOT NULL DEFAULT ''", 'studio_hint': "TEXT NOT NULL DEFAULT ''",
                              'search_text': "TEXT NOT NULL DEFAULT ''", 'tmdb_poster': "TEXT NOT NULL DEFAULT ''",
                              'personal': 'INTEGER NOT NULL DEFAULT 1', 'official': 'INTEGER NOT NULL DEFAULT 0',
                              'tmdb_details': "TEXT NOT NULL DEFAULT ''", 'official_details': "TEXT NOT NULL DEFAULT ''",
                              'official_poster': "TEXT NOT NULL DEFAULT ''"}.items():
            if field not in columns:
                connection.execute(f'ALTER TABLE media ADD COLUMN {field} {schema}')
        if 'search_text' not in columns:
            connection.execute("UPDATE media SET search_text=normalized(name || ' ' || grp)")
        connection.execute('CREATE INDEX IF NOT EXISTS idx_kind ON media(kind)')
        connection.execute('CREATE INDEX IF NOT EXISTS idx_played ON media(played DESC) WHERE played > 0')
        connection.execute('CREATE INDEX IF NOT EXISTS idx_favorite ON media(played DESC, added DESC, id DESC) WHERE favorite=1')
        connection.execute('CREATE INDEX IF NOT EXISTS idx_added ON media(added DESC, id DESC)')
        connection.execute('CREATE INDEX IF NOT EXISTS idx_kind_added ON media(kind, added DESC, id DESC)')
        connection.execute('CREATE INDEX IF NOT EXISTS idx_kind_art ON media(kind, added DESC, id DESC) '
                           "WHERE (tmdb_poster<>'' OR official_poster<>'' OR logo<>'')")
        connection.execute('CREATE INDEX IF NOT EXISTS idx_resume ON media(played DESC, id DESC) '
                           'WHERE position>0 AND duration>position')
        connection.execute('CREATE INDEX IF NOT EXISTS idx_official ON media(official) WHERE official=1')
        connection.execute('CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        connection.execute('''CREATE TABLE IF NOT EXISTS tmdb_lookup (title TEXT NOT NULL, year TEXT NOT NULL,
            poster_path TEXT NOT NULL, checked INTEGER NOT NULL, PRIMARY KEY(title, year))''')
        connection.execute('''CREATE TABLE IF NOT EXISTS official_detail_cache (title TEXT PRIMARY KEY,
            details TEXT NOT NULL, checked INTEGER NOT NULL)''')
        connection.execute('''CREATE TABLE IF NOT EXISTS media_tags (media_id INTEGER NOT NULL,
            facet TEXT NOT NULL, label TEXT NOT NULL, PRIMARY KEY(media_id, facet, label))''')
        connection.execute('CREATE INDEX IF NOT EXISTS idx_tags ON media_tags(facet, label, media_id)')
        if preference(connection, 'classification_version') != '1':
            live = connection.execute("SELECT id, name, grp, url FROM media WHERE kind='TV ao vivo'")
            movies = [(row['id'],) for row in live if classify(row['name'], row['grp'], row['url']) == 'Filmes']
            connection.executemany("UPDATE media SET kind='Filmes' WHERE id=?", movies)
            connection.execute('DELETE FROM media_tags')
            index_tags(connection, connection.execute("SELECT * FROM media WHERE kind='Filmes'"))
            connection.execute("INSERT OR REPLACE INTO preferences VALUES ('classification_version', '1')")


def index_tags(connection, rows):
    connection.executemany('INSERT INTO media_tags VALUES (?, ?, ?)',
        ((row['id'], facet, label) for row in rows
         for facet, label in movie_tags(row['name'], row['grp'], row['genre_hint'], row['studio_hint'])))


def import_stream(db, stream, source, playback_source, notify):
    statement = '''INSERT INTO staging VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(url) DO UPDATE SET name=excluded.name, grp=excluded.grp,
                   kind=excluded.kind, logo=excluded.logo, agent=excluded.agent, referrer=excluded.referrer,
                   genre_hint=excluded.genre_hint, studio_hint=excluded.studio_hint, search_text=excluded.search_text'''
    # Parse into a temporary table before acquiring the catalog's write lock.
    with closing(connect(db)) as connection, connection:
        connection.execute('''CREATE TEMP TABLE staging (name TEXT, grp TEXT, kind TEXT,
                              url TEXT PRIMARY KEY, logo TEXT, agent TEXT, referrer TEXT,
                              genre_hint TEXT, studio_hint TEXT, search_text TEXT)''')
        batch = []
        count = 0
        for entry in read_entries(stream, source, playback_source):
            batch.append(entry)
            count += 1
            if len(batch) == 1000:
                connection.executemany(statement, batch)
                batch.clear()
                notify(count)
        connection.executemany(statement, batch)
        if not count:
            raise ValueError('Nenhum endereço de mídia válido foi encontrado na playlist.')
        unique = connection.execute('SELECT count(*) FROM staging').fetchone()[0]
        connection.execute('CREATE TEMP TABLE staging_tags (url TEXT, facet TEXT, label TEXT)')
        films = connection.execute("SELECT * FROM staging WHERE kind='Filmes'")
        connection.executemany('INSERT INTO staging_tags VALUES (?, ?, ?)',
            ((row['url'], facet, label) for row in films
             for facet, label in movie_tags(row['name'], row['grp'], row['genre_hint'], row['studio_hint'])))
        connection.commit()
        connection.execute('''INSERT INTO media (name, grp, kind, url, logo, agent, referrer, added,
            genre_hint, studio_hint, search_text)
            SELECT name, grp, kind, url, logo, agent, referrer, ?, genre_hint, studio_hint, search_text FROM staging WHERE 1
            ON CONFLICT(url) DO UPDATE SET name=excluded.name, grp=excluded.grp, kind=excluded.kind,
            logo=excluded.logo, agent=excluded.agent, referrer=excluded.referrer,
            genre_hint=excluded.genre_hint, studio_hint=excluded.studio_hint,
            search_text=excluded.search_text, personal=1,
            tmdb_details=CASE WHEN excluded.name=media.name AND excluded.kind=media.kind THEN media.tmdb_details ELSE '' END,
            tmdb_poster=CASE WHEN excluded.name=media.name AND excluded.kind='Filmes' THEN media.tmdb_poster ELSE '' END''',
            (time.time_ns() // 1_000_000,))
        connection.execute('DELETE FROM media_tags WHERE media_id IN (SELECT media.id FROM staging JOIN media USING(url))')
        connection.execute('INSERT INTO media_tags SELECT id, facet, label FROM staging_tags JOIN media USING(url)')
        return unique


def import_playlist(db, mode, value, notify):
    if mode == 'file':
        path = Path(value).resolve()
        if path.stat().st_size > MAX_BYTES:
            raise ValueError('A playlist ultrapassa o limite de 200 MiB.')
        with path.open('rb') as stream:
            return import_stream(db, stream, path, str(path), notify)
    try:
        with web_open(value, timeout=15) as stream:
            length = stream.headers.get('Content-Length', '')
            if length.isdecimal() and int(length) > MAX_BYTES:
                raise ValueError('A playlist ultrapassa o limite de 200 MiB.')
            return import_stream(db, stream, stream.geturl(), value, notify)
    except HTTPError as error:
        raise ValueError(f'O servidor retornou HTTP {error.code}. Confira o endereço da playlist.') from None
    except (URLError, TimeoutError):
        raise ValueError('O servidor da playlist não respondeu. Confira a conexão e tente novamente.') from None


def film_filters(connection, scope='all'):
    options = {'genre': [], 'studio': []}
    for facet, label in connection.execute(f'''SELECT DISTINCT facet, label FROM media_tags
            JOIN media ON media.id=media_tags.media_id WHERE {SCOPES[scope]} ORDER BY label COLLATE NOCASE'''):
        options[facet].append(label)
    return options


def tags_by_media(connection, item_ids):
    tags = {}
    if item_ids:
        placeholders = ','.join('?' for _ in item_ids)
        for item, facet, value in connection.execute(
                f'SELECT media_id, facet, label FROM media_tags WHERE media_id IN ({placeholders}) ORDER BY label',
                item_ids):
            tags.setdefault(item, {}).setdefault(facet, []).append(value)
    return tags


def query(connection, section, term='', group='', page=0, genre='', studio='', scope='all'):
    filters, values = [SCOPES[scope]], []
    if section in KINDS:
        filters.append('kind=?')
        values.append(section)
    elif section == 'Favoritos':
        filters.append('favorite=1')
    elif section == 'Histórico':
        filters.append('played>0')
    for word in normalize(term[:256]).split():
        filters.append('instr(search_text, ?) > 0')
        values.append(word)
    where = ' WHERE ' + ' AND '.join(filters) if filters else ''
    groups = []
    if section in KINDS:
        groups = [row[0] for row in connection.execute(
            'SELECT DISTINCT grp FROM media' + where + ' ORDER BY grp COLLATE NOCASE', values)]
    if group:
        where += (' AND ' if where else ' WHERE ') + 'grp=?'
        values.append(group)
    for facet, label in (('genre', genre), ('studio', studio)):
        if label and section == 'Filmes':
            where += ' AND id IN (SELECT media_id FROM media_tags WHERE facet=? AND label=?)'
            values.extend((facet, label))
    total = connection.execute('SELECT count(*) FROM media' + where, values).fetchone()[0]
    page = min(max(0, page), max(0, (total - 1) // PAGE_SIZE))
    order = 'played DESC, id DESC' if section == 'Histórico' else 'name COLLATE NOCASE, id'
    rows = connection.execute(f'SELECT * FROM media{where} ORDER BY {order} LIMIT ? OFFSET ?',
                              [*values, PAGE_SIZE, page * PAGE_SIZE]).fetchall()
    return rows, total, page, groups


def recent(connection, watched=False, limit=6, scope='all', *, kind=None, covered=False):
    where = SCOPES[scope]
    params = []
    if kind:
        where += ' AND kind=?'
        params.append(kind)
    if covered:
        where += " AND (tmdb_poster<>'' OR official_poster<>'' OR logo<>'')"
    if watched:
        where += ' AND position>0 AND duration>position'
    order = 'played' if watched else 'added'
    return connection.execute(f'SELECT * FROM media WHERE {where} ORDER BY {order} DESC, id DESC LIMIT ?',
                              (*params, limit)).fetchall()


def shortlist(connection, scope='all', limit=4):
    return connection.execute(f'''SELECT * FROM media WHERE {SCOPES[scope]} AND favorite=1
            ORDER BY played DESC, added DESC, id DESC LIMIT ?''', (limit,)).fetchall()


def counts(connection, scope='all'):
    return dict(connection.execute(f'SELECT kind, count(*) FROM media WHERE {SCOPES[scope]} GROUP BY kind').fetchall())


MISSING_ARTWORK = "personal=1 AND kind='Filmes' AND logo='' AND tmdb_poster='' AND official_poster=''"


def missing_artwork_range(connection):
    return connection.execute(f'SELECT count(*), max(id) FROM media WHERE {MISSING_ARTWORK}').fetchone()


def missing_artwork(connection, last):
    first = 0
    while first < last:
        rows = connection.execute(f'''SELECT id, name FROM media WHERE {MISSING_ARTWORK} AND id>? AND id<=?
            ORDER BY id LIMIT 160''', (first, last)).fetchall()
        if not rows:
            return
        yield from rows
        first = rows[-1]['id']


def cached_poster(connection, title, year):
    record = connection.execute('SELECT poster_path, checked FROM tmdb_lookup WHERE title=? AND year=?',
                                (title, year)).fetchone()
    if record:
        days = 30 if record['poster_path'] else 7
        if record['checked'] >= time.time() - days * 86400:
            return record['poster_path']
    return None


def cache_poster(connection, title, year, path):
    with connection:
        connection.execute('INSERT OR REPLACE INTO tmdb_lookup VALUES (?, ?, ?, ?)', (title, year, path, int(time.time())))


def set_poster(connection, item_id, name, url):
    with connection:
        return connection.execute(f'UPDATE media SET tmdb_poster=? WHERE id=? AND name=? AND {MISSING_ARTWORK}',
                                  (url, item_id, name)).rowcount


def set_details(connection, item_id, name, details, poster):
    with connection:
        connection.execute('''UPDATE media SET tmdb_details=?,
            tmdb_poster=CASE WHEN tmdb_poster='' THEN ? ELSE tmdb_poster END WHERE id=? AND name=?''',
            (details, poster, item_id, name))


def preference(connection, key, default=''):
    row = connection.execute('SELECT value FROM preferences WHERE key=?', (key,)).fetchone()
    return row[0] if row else default


def set_preference(connection, key, value):
    with connection:
        connection.execute('INSERT OR REPLACE INTO preferences VALUES (?, ?)', (key, str(value)))


def favorite(connection, item_id):
    with connection:
        connection.execute('UPDATE media SET favorite=1-favorite WHERE id=?', (item_id,))
        return bool(connection.execute('SELECT favorite FROM media WHERE id=?', (item_id,)).fetchone()[0])


def save_progress(connection, item_id, position, duration, mark_played=False):
    with connection:
        connection.execute('''UPDATE media SET position=?, duration=?,
            played=CASE WHEN ? THEN ? ELSE played END WHERE id=?''',
            (position, duration, mark_played, time.time_ns() // 1_000_000, item_id))
