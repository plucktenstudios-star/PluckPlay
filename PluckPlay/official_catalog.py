import gzip
import hashlib
import io
import ipaddress
import json
import os
import re
import shutil
import subprocess
import time
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qsl, unquote, urlsplit
from urllib.request import Request, build_opener

import catalog
import media_details
import tmdb
from classification import movie_tags, normalize, words


REPOSITORY = 'plucktenstudios-star/PluckPlay'
BRANCH = 'catalogo'
SNAPSHOT = 'catalogo.json.gz'
BUNDLED_PLAYLIST = 'playlist-integrada.m3u'
SOURCE = f'https://raw.githubusercontent.com/{REPOSITORY}/{BRANCH}/{SNAPSHOT}'
MAX_ITEMS = 500_000
MAX_COMPRESSED = 32 * 1024 * 1024
MAX_DECODED = 192 * 1024 * 1024
CREDENTIAL_QUERY = re.compile(r'^(?:.*[_-])?(?:token|auth|key|api[_-]?key|password|pass|user|username|signature|sig|session|secret|jwt|expires)$', re.I)
CREDENTIAL_PATH = re.compile(r'/(?:live|movie|series|timeshift)/[^/]+/[^/]+/(?:\d+\b|[^/]+\.(?:mp4|ts|m3u8|mkv)\b)', re.I)
CREDENTIAL_KEYS = {'accesstoken', 'refreshtoken', 'authkey', 'authorization', 'bearertoken', 'clientsecret'}


def public_address(value):
    if not isinstance(value, str) or len(value) > 8192 or not catalog.valid_web(value):
        return ''
    parsed = urlsplit(value)
    if parsed.username is not None or parsed.password is not None:
        return ''
    host = parsed.hostname.rstrip('.').lower()
    try:
        if not ipaddress.ip_address(host).is_global:
            return ''
    except ValueError:
        if '.' not in host or host.endswith(('.localhost', '.local', '.internal')):
            return ''
    if any(CREDENTIAL_QUERY.search(key) or key.lower().startswith(('x-amz-', 'x-goog-'))
           or re.sub(r'[^a-z]', '', key.lower()) in CREDENTIAL_KEYS
           for key, _ in parse_qsl(parsed.query)):
        return ''
    if CREDENTIAL_PATH.search(unquote(parsed.path)) or parsed.fragment:
        return ''
    return value


def read_playlist(path):
    path = Path(path).resolve()
    items, blocked = {}, 0
    with path.open('rb') as stream:
        for name, group, kind, url, logo, agent, referrer, genre, studio, _ in catalog.read_entries(stream, path, str(path)):
            if not public_address(url) or agent or referrer:
                blocked += 1
                continue
            items[url] = {'name': name, 'group': group, 'kind': kind, 'url': url,
                          'logo': public_address(logo), 'genre': genre, 'studio': studio}
            if len(items) > MAX_ITEMS:
                raise ValueError('O catálogo oficial aceita até 500 mil itens por publicação.')
    return list(items.values()), blocked


def encode(items, details):
    payload = {'schema': 1, 'items': items, 'details': details}
    raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    if len(raw) > MAX_DECODED:
        raise ValueError('O catálogo é grande demais para distribuir. Reduza a quantidade de itens.')
    data = gzip.compress(raw, compresslevel=6, mtime=0)
    if len(data) > MAX_COMPRESSED:
        raise ValueError('O catálogo compactado ultrapassa 32 MiB.')
    return data


def decode(data, playback_allowed=None):
    if len(data) > MAX_COMPRESSED:
        raise ValueError('O catálogo oficial ultrapassou o tamanho permitido.')
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
        raw = compressed.read(MAX_DECODED + 1)
    if len(raw) > MAX_DECODED:
        raise ValueError('O catálogo oficial ultrapassou o tamanho permitido.')
    gallery = json.loads(raw)
    if not isinstance(gallery, dict) or gallery.get('schema') != 1:
        raise ValueError('Formato do catálogo oficial incompatível.')
    source, metadata = gallery.get('items'), gallery.get('details')
    if not isinstance(source, list) or not isinstance(metadata, dict) or len(source) > MAX_ITEMS or len(metadata) > MAX_ITEMS:
        raise ValueError('Dados do catálogo oficial inválidos.')
    details = {}
    for key, value in metadata.items():
        if len(key) <= 48:
            info = media_details.sanitize(value)
            details[key] = (info, media_details.encode(info))
    rows, urls = [], set()
    for item in source:
        if not isinstance(item, dict) or item.get('kind') not in catalog.KINDS:
            raise ValueError('O catálogo oficial contém um item inválido.')
        url = public_address(item.get('url'))
        if not url or url in urls or (playback_allowed and not playback_allowed(url)):
            raise ValueError('O catálogo oficial contém um endereço inválido ou duplicado.')
        urls.add(url)
        kind = item['kind']
        name = media_details.clean(item.get('name'), 512) or 'Sem título'
        group = media_details.clean(item.get('group'), 256) or 'Sem categoria'
        detail_key = media_details.clean(item.get('detail'), 48)
        info, encoded = details.get(detail_key, ({}, ''))
        genre = media_details.clean(item.get('genre'), 512) + ' ' + ' '.join(info.get('genres', []))
        studio = media_details.clean(item.get('studio'), 512) + ' ' + ' '.join(info.get('studios', []))
        rows.append((name, group, kind, url, public_address(item.get('logo')), genre[:1024], studio[:1024],
                     normalize(name + ' ' + group + ' ' + info.get('title', '')), encoded,
                     info.get('poster', '')))
    return rows


def bundled_rows(path):
    with path.open('rb') as stream:
        count = 0
        for name, group, kind, url, logo, agent, referrer, genre, studio, search in catalog.read_entries(
                stream, path, str(path)):
            if not catalog.valid_web(url):
                continue
            count += 1
            if count > MAX_ITEMS:
                raise ValueError('A playlist integrada aceita até 500 mil itens.')
            yield name, group, kind, url, public_address(logo), genre, studio, search, '', '', agent, referrer


def sync_bundled(db, path):
    with path.open('rb') as stream:
        revision = 'm3u:' + hashlib.file_digest(stream, 'sha256').hexdigest()
    with closing(catalog.connect(db)) as connection:
        if catalog.preference(connection, 'official_revision') == revision:
            return None
    with closing(bundled_rows(path)) as rows:
        return apply(db, rows, revision, bundled=True)


def apply(db, rows, revision, etag='', *, bundled=False):
    with closing(catalog.connect(db)) as connection, connection:
        connection.execute('''CREATE TEMP TABLE incoming (name TEXT, grp TEXT, kind TEXT, url TEXT PRIMARY KEY,
            logo TEXT, genre_hint TEXT, studio_hint TEXT, search_text TEXT, details TEXT, poster TEXT,
            agent TEXT, referrer TEXT)''')
        if bundled:
            connection.executemany('INSERT OR REPLACE INTO incoming VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', rows)
            count = connection.execute('SELECT count(*) FROM incoming').fetchone()[0]
            if not count:
                raise ValueError('A playlist integrada não contém transmissões HTTP ou HTTPS.')
        else:
            connection.executemany('INSERT INTO incoming VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                                   ((*row, '', '') for row in rows))
            count = len(rows)
        connection.execute('CREATE TEMP TABLE incoming_tags (url TEXT, facet TEXT, label TEXT)')
        films = connection.execute("SELECT * FROM incoming WHERE kind='Filmes'")
        connection.executemany('INSERT INTO incoming_tags VALUES (?,?,?)',
            ((row['url'], facet, label) for row in films
             for facet, label in movie_tags(row['name'], row['grp'], row['genre_hint'], row['studio_hint'])))
        connection.commit()
        connection.execute('BEGIN IMMEDIATE')
        connection.execute('''UPDATE media SET official=0, official_details='', official_poster='' WHERE official=1
            AND NOT EXISTS (SELECT 1 FROM incoming WHERE incoming.url=media.url)''')
        connection.execute('''INSERT INTO media (name,grp,kind,url,logo,genre_hint,studio_hint,search_text,agent,referrer,
            official_details,official_poster,added,personal,official)
            SELECT name,grp,kind,url,logo,genre_hint,studio_hint,search_text,agent,referrer,details,poster,?,0,1
            FROM incoming WHERE 1
            ON CONFLICT(url) DO UPDATE SET official=1,
            official_details=excluded.official_details,official_poster=excluded.official_poster,
            name=CASE WHEN media.personal=0 THEN excluded.name ELSE media.name END,
            grp=CASE WHEN media.personal=0 THEN excluded.grp ELSE media.grp END,
            kind=CASE WHEN media.personal=0 THEN excluded.kind ELSE media.kind END,
            logo=CASE WHEN media.personal=0 THEN excluded.logo ELSE media.logo END,
            agent=CASE WHEN media.personal=0 THEN excluded.agent ELSE media.agent END,
            referrer=CASE WHEN media.personal=0 THEN excluded.referrer ELSE media.referrer END,
            genre_hint=CASE WHEN media.personal=0 THEN excluded.genre_hint ELSE media.genre_hint END,
            studio_hint=CASE WHEN media.personal=0 THEN excluded.studio_hint ELSE media.studio_hint END,
            search_text=CASE WHEN media.personal=0 THEN excluded.search_text ELSE media.search_text END''',
            (time.time_ns() // 1_000_000,))
        connection.execute('''DELETE FROM media_tags WHERE media_id IN (SELECT id FROM media JOIN incoming USING(url)
            WHERE personal=0)''')
        connection.execute('''INSERT INTO media_tags SELECT id,facet,label FROM incoming_tags
            JOIN media USING(url) WHERE personal=0''')
        connection.executemany('INSERT OR REPLACE INTO preferences VALUES (?, ?)',
                               [('official_revision', revision), ('official_etag', etag)])
    return count


def sync(db, seed=None, origin=SOURCE, *, bundled=None, playback_allowed=None, headers=None, local_first=False):
    if bundled and bundled.is_file():
        return sync_bundled(db, bundled)
    with closing(catalog.connect(db)) as connection:
        revision = catalog.preference(connection, 'official_revision')
        etag = catalog.preference(connection, 'official_etag')
    seeded = None
    if not revision and seed and seed.is_file():
        try:
            with seed.open('rb') as stream:
                data = stream.read(MAX_COMPRESSED + 1)
            rows = decode(data, playback_allowed)
            revision = hashlib.sha256(data).hexdigest()
            apply(db, rows, revision)
            seeded = len(rows)
            if local_first and seeded:
                return seeded
        except (OSError, ValueError):
            revision = ''
    try:
        request_headers = {**(headers or {}), **({'If-None-Match': etag} if etag else {})}
        remote = (build_opener(tmdb.NoRedirects()).open(Request(origin, headers=request_headers), timeout=30)
                  if headers else catalog.web_open(origin, timeout=12, headers=request_headers))
        with remote as stream:
            data = stream.read(MAX_COMPRESSED + 1)
            remote_etag = stream.headers.get('ETag', '')[:300]
    except HTTPError as error:
        if error.code in (304, 404):
            return seeded
        raise
    except OSError:
        if seeded is not None:
            return seeded
        raise
    new_revision = hashlib.sha256(data).hexdigest()
    if revision == new_revision:
        if etag != remote_etag:
            with closing(catalog.connect(db)) as connection:
                catalog.set_preference(connection, 'official_etag', remote_etag)
        return seeded
    rows = decode(data, playback_allowed)
    apply(db, rows, new_revision, remote_etag)
    return len(rows)


def prepare(db, items, client, progress):
    result, details, local = [], {}, {}
    with closing(catalog.connect(db)) as connection:
        for checked, row in enumerate(items, 1):
            if client.stop.is_set():
                raise tmdb.Cancelled()
            row = dict(row)
            if row['kind'] != 'TV ao vivo':
                media, title, year, alternative = media_details.identity(row['name'], row['kind'])
                key = '\x1f'.join((media, words(alternative or title).strip(), year))
                if key not in local:
                    saved = connection.execute('SELECT details, checked FROM official_detail_cache WHERE title=?', (key,)).fetchone()
                    lifetime = 30 * 86400 if saved and saved['details'] else 3 * 86400
                    if saved and time.time() - saved['checked'] < lifetime:
                        local[key] = media_details.decode(saved['details'])
                    else:
                        value = media_details.fetch(client, row['name'], row['kind'])
                        with connection:
                            connection.execute('INSERT OR REPLACE INTO official_detail_cache VALUES (?,?,?)',
                                               (key, media_details.encode(value), int(time.time())))
                        local[key] = value
                if value := local[key]:
                    detail_key = f'{media}:{value.get("id", "")}'
                    if value.get('id'):
                        details[detail_key] = value
                        row['detail'] = detail_key
            result.append(row)
            progress(checked, len(items), len(details))
    return result, details


def locate_gh(root):
    local = root.parent / '.release-work' / 'bin' / 'gh.exe'
    configured = os.environ.get('PLUCKPLAY_GH')
    if configured and Path(configured).is_file():
        return configured
    return shutil.which('gh') or (str(local) if local.is_file() else '')


class GithubPublisher:
    def __init__(self, executable):
        self.executable = executable

    def api(self, path, method='GET', data=None, if_missing=False):
        command = [self.executable, 'api', '--hostname', 'github.com', '--method', method, path]
        if data is not None:
            command += ['--input', '-']
        result = subprocess.run(command, input=json.dumps(data) if data is not None else None, capture_output=True,
                                encoding='utf-8', errors='replace', timeout=150,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            if if_missing and 'HTTP 404' in result.stderr:
                return None
            raise ValueError('O GitHub recusou a operação. Confira o login e a permissão de administração.')
        return json.loads(result.stdout)

    def authorize(self):
        account = self.api('user')['login']
        repo = self.api(f'repos/{REPOSITORY}')
        permissions = repo.get('permissions', {})
        if not permissions.get('admin') and not permissions.get('push'):
            raise ValueError('A conta conectada não tem permissão para publicar o catálogo oficial.')
        if repo.get('private'):
            raise ValueError('O repositório do catálogo precisa estar público para os clientes baixarem a biblioteca.')
        return account, repo['default_branch']

    def publish(self, payload):
        import base64

        account, default_branch = self.authorize()
        root = f'repos/{REPOSITORY}'
        reference = self.api(f'{root}/git/ref/heads/{BRANCH}', if_missing=True)
        if not reference:
            base = self.api(f'{root}/git/ref/heads/{default_branch}')['object']['sha']
            self.api(f'{root}/git/refs', 'POST', {'ref': f'refs/heads/{BRANCH}', 'sha': base})
        tree = self.api(f'{root}/git/trees/{BRANCH}')['tree']
        existing = next((row.get('sha') for row in tree if row.get('path') == SNAPSHOT), None)
        data = {'message': 'Atualizar o catálogo oficial do PluckPlay', 'branch': BRANCH,
                'content': base64.b64encode(payload).decode('ascii')}
        if existing:
            data['sha'] = existing
        self.api(f'{root}/contents/{SNAPSHOT}', 'PUT', data)
        return account
