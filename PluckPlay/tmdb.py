import base64
import ctypes
import json
import re
import time
from contextlib import closing
from ctypes import wintypes
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import catalog
from classification import words


API_ROOT = 'https://api.themoviedb.org/3'
IMAGE_HOST = 'image.tmdb.org'
CREDENTIAL_PREF = 'tmdb_credential'
POSTER_PATH = re.compile(r'/[\w-]+\.(?:jpg|jpeg|png|webp)', re.ASCII | re.I)
TAGS = r'BR|PT-BR|PT|LAT|MULTI|DUB|LEG|HD|FHD|4K|UHD'
PREFIX = re.compile(r'^(?:(?:\[(?:' + TAGS + r')\]\s*|(?:' + TAGS + r')\s*[|:]\s*))+', re.I)
QUALITY = r"2160p|1080p|720p|480p|4K|UHD|FHD|HD|SD|HDR(?:10\+?)?|DV|DOLBY\s+VISION|HYBRID|DUAL(?:\s+ÁUDIO)?|MULTI|DUBLADO|LEGENDADO|LAN[CÇ]AMENTO|CAM|HDCAM|TS|HDTS|TC|NACIONAL|EXTENDED|UNRATED|DIRECTOR'?S?\s*CUT|IMAX|3D|WEB[ .-]?(?:DL|RIP)|BLU[ .-]?RAY|BDRIP|REMUX|x26[45]|HEVC|AVC|MKV|MP4|AVI"
SUFFIX = re.compile(r'(?i)(?:\s*[\[(](' + QUALITY + r'|L|LEG|DUB)[\])]\s*|[\s._|/-]+(' + QUALITY + r'))$')
EXTRA_BRACKET_TAG = re.compile(r'\s*\[(?!(?:18|19|20)\d{2}\])[^\[\]]{2,28}\]\s*$')
YEAR = re.compile(r'(?:\s*[\[(](18\d{2}|19\d{2}|20\d{2})[\])]\s*|[\s._-]+(18\d{2}|19\d{2}|20\d{2}))$')


class TmdbError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class ResponseTooLarge(TmdbError):
    pass


class Cancelled(Exception):
    pass


def parse_credential(value):
    value = value.strip()
    if value[:7].lower() == 'bearer ':
        value = value[7:].strip()
    if re.fullmatch(r'[a-f0-9]{32}', value, re.I):
        return value, False
    if len(value) <= 2048 and re.fullmatch(r'[\w-]+\.[\w-]+\.[\w-]+', value, re.ASCII):
        return value, True
    raise TmdbError('Cole a API Key ou o API Read Access Token do TMDB.')


class Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.c_void_p)]


def protect(data, encrypt):
    # DPAPI binds the stored credential to the current Windows user.
    raw = ctypes.create_string_buffer(data)
    source, result = Blob(len(data), ctypes.addressof(raw)), Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    function = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    function.argtypes = (ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob))
    function.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel.LocalFree.restype = ctypes.c_void_p
    try:
        if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(raw, 0, len(raw))
        if result.data:
            ctypes.memset(result.data, 0, result.size)
            kernel.LocalFree(result.data)


def saved_credential(connection):
    encoded = catalog.preference(connection, CREDENTIAL_PREF)
    if not encoded:
        return ''
    try:
        return protect(base64.b64decode(encoded, validate=True), False).decode('ascii')
    except (OSError, ValueError):
        raise TmdbError('A credencial salva não pode ser lida neste perfil do Windows. Cadastre-a novamente.') from None


def save_credential(connection, value):
    value, _ = parse_credential(value)
    try:
        encrypted = protect(value.encode('ascii'), True)
    except OSError:
        raise TmdbError('O Windows não conseguiu proteger a credencial. Tente novamente.') from None
    catalog.set_preference(connection, CREDENTIAL_PREF, base64.b64encode(encrypted).decode('ascii'))


def split_editions(raw):
    title = raw.strip()
    prefix = PREFIX.match(title)
    tags = re.findall(TAGS, prefix[0], re.I) if prefix else []
    if prefix:
        title = title[prefix.end():]
    for _ in range(8):
        match = SUFFIX.search(title)
        if match:
            tags.append(match[1] or match[2])
            title = title[:match.start()].rstrip(' ._-|')
            continue
        extra = EXTRA_BRACKET_TAG.search(title)
        if not extra:
            break
        title = title[:extra.start()].rstrip(' ._-|')
    return title, tuple(tag.upper() for tag in tags)


def movie_query(raw):
    title, _ = split_editions(raw)
    match = YEAR.search(title)
    year = (match[1] or match[2]) if match else ''
    fallback = ''
    if match:
        if match[2]:
            fallback = clean_title(title)
        title = title[:match.start()].rstrip(' ._-|')
    return clean_title(title), year, fallback


def clean_title(title):
    if '.' in title and not re.search(r'\.\s|\s\.', title):
        title = title.replace('.', ' ')
    return ' '.join(title.split())[:250]


def match_title(results, title, year, media='movie'):
    key = words(title)
    matching = {}
    names = ('title', 'original_title') if media == 'movie' else ('name', 'original_name')
    date = 'release_date' if media == 'movie' else 'first_air_date'
    for movie in results:
        if not isinstance(movie, dict) or not isinstance(movie.get('id'), int):
            continue
        if not any(isinstance(movie.get(field), str) and words(movie[field]) == key
                   for field in names):
            continue
        released = movie.get(date)
        if year and (not isinstance(released, str) or released[:4] != year):
            continue
        matching[movie['id']] = movie
    return next(iter(matching.values())) if len(matching) == 1 else None


def match_poster(results, title, year):
    match = match_title(results, title, year)
    path = match.get('poster_path') if match else None
    return path if isinstance(path, str) and POSTER_PATH.fullmatch(path) else ''


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, credential, stop):
        self.secret, self.bearer = parse_credential(credential)
        self.stop = stop
        self.opener = build_opener(NoRedirects())
        self.last_call = 0.0

    def request(self, path, *, max_bytes=2 * 1024 * 1024, **params):
        headers = {'Accept': 'application/json', 'User-Agent': 'PluckPlay/1.1'}
        if self.bearer:
            headers['Authorization'] = 'Bearer ' + self.secret
        else:
            params['api_key'] = self.secret
        address = API_ROOT + path
        if params:
            address += '?' + urlencode(params)
        for attempt in range(2):
            if self.stop.wait(max(0, self.last_call + .27 - time.monotonic())):
                raise Cancelled()
            self.last_call = time.monotonic()
            try:
                with self.opener.open(Request(address, headers=headers), timeout=10) as stream:
                    raw = stream.read(max_bytes + 1)
                if len(raw) > max_bytes:
                    raise ResponseTooLarge('O TMDB retornou dados demais para este título.')
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError()
                return data
            except HTTPError as error:
                retry = error.headers.get('Retry-After', '') if error.headers else ''
                if error.code == 429 and not attempt:
                    seconds = min(60, max(1, int(retry[:3]))) if retry.isascii() and retry.isdecimal() and len(retry) <= 3 else 3
                    if self.stop.wait(seconds):
                        raise Cancelled() from None
                    continue
                if error.code in (401, 403):
                    raise TmdbError('O TMDB recusou a credencial. Confira a chave ou o token nas configurações.', error.code) from None
                if error.code == 429:
                    raise TmdbError('O TMDB limitou as consultas. Tente novamente mais tarde.', error.code) from None
                raise TmdbError(f'O TMDB respondeu com HTTP {error.code}. Tente novamente.', error.code) from None
            except (URLError, OSError, HTTPException):
                raise TmdbError('Sem conexão com o TMDB. Confira sua internet e tente novamente.') from None
            except ValueError:
                raise TmdbError('O TMDB enviou uma resposta inesperada. Tente novamente.') from None

    def image_base(self):
        images = self.request('/configuration').get('images')
        if not isinstance(images, dict) or not isinstance(images.get('secure_base_url'), str):
            raise TmdbError('O TMDB retornou uma configuração de imagens inválida.')
        try:
            base = urlsplit(images['secure_base_url'])
        except ValueError:
            raise TmdbError('O TMDB retornou um endereço de imagens inesperado.') from None
        sizes = images.get('poster_sizes', [])
        if base.scheme != 'https' or base.netloc != IMAGE_HOST or base.path != '/t/p/' or base.query or base.fragment:
            raise TmdbError('O TMDB retornou um endereço de imagens inesperado.')
        if isinstance(sizes, list):
            for size in ('w342', 'w500', 'w185'):
                if size in sizes:
                    return base.geturl() + size
        raise TmdbError('O TMDB não informou um tamanho de capa compatível.')

    def search_results(self, title, year, media='movie'):
        params = {'query': title, 'language': 'pt-BR', 'include_adult': 'false'}
        if year:
            params['primary_release_year' if media == 'movie' else 'first_air_date_year'] = year
        endpoint = '/search/' + media
        data = self.request(endpoint, **params)
        results = data.get('results')
        pages = data.get('total_pages', 0)
        if not isinstance(results, list) or not isinstance(pages, int):
            raise TmdbError('O TMDB enviou uma resposta inesperada. Tente novamente.')
        if pages > 3:
            return []
        for page in range(2, pages + 1):
            extra = self.request(endpoint, page=page, **params).get('results')
            if not isinstance(extra, list):
                raise TmdbError('O TMDB enviou uma resposta inesperada. Tente novamente.')
            results += extra
        return results

    def search(self, title, year):
        return match_poster(self.search_results(title, year), title, year)


def enrich(db, client, progress):
    checked = found = 0
    try:
        with closing(catalog.connect(db)) as connection:
            total, max_id = catalog.missing_artwork_range(connection)
            if not total:
                return 0, 0, False
            image_base = client.image_base()
            for row in catalog.missing_artwork(connection, max_id):
                if client.stop.is_set():
                    raise Cancelled()
                title, year, fallback = movie_query(row['name'])
                key = words(fallback or title).strip()
                if key:
                    path = catalog.cached_poster(connection, key, year)
                    if path is None:
                        path = client.search(title, year)
                        if not path and fallback:
                            path = client.search(fallback, '')
                        catalog.cache_poster(connection, key, year, path)
                    if path and POSTER_PATH.fullmatch(path):
                        found += catalog.set_poster(connection, row['id'], row['name'], image_base + path)
                checked += 1
                progress(checked, total, found)
        return checked, found, False
    except Cancelled:
        return checked, found, True
