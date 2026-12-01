import io
import sqlite3
import tempfile
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from hashlib import blake2s
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from PIL import Image, ImageOps

import catalog
import media_details
import tmdb
from classification import words


SIZES = {'card': (450, 440), 'wide': (750, 440), 'banner': (1250, 750), 'small': (200, 220)}
TMDB_WIDTH = {'card': 'w342', 'wide': 'w780', 'banner': 'w1280', 'small': 'w185'}
IMAGE_LIMIT = 3 * 1024 * 1024


def cache_file(cache, reference, size=''):
    key = blake2s(reference.encode(), digest_size=20).hexdigest()
    return cache / (f'{key}-{size}.image' if size else f'{key}.image')


def candidates(cache, seed, reference, size):
    if cache:
        yield cache_file(cache, reference, size)
        yield cache_file(cache, reference)
    if seed:
        yield cache_file(seed, reference, size)


def has_local(cache, seed, reference, size):
    return not catalog.valid_web(reference) or any(location.is_file() for location in candidates(cache, seed, reference, size))


def download_reference(reference, size):
    url = urlsplit(reference)
    if url.scheme == 'https' and url.netloc == tmdb.IMAGE_HOST and url.path.startswith('/t/p/'):
        remote_size, _, path = url.path.removeprefix('/t/p/').partition('/')
        target = TMDB_WIDTH[size]
        oversized = remote_size.startswith('w') and remote_size[1:].isdecimal() and int(remote_size[1:]) > int(target[1:])
        if path and (remote_size == 'original' or oversized):
            return urlunsplit(url._replace(path=f'/t/p/{target}/{path}'))
    return reference


def decode_image(data, size):
    if len(data) > IMAGE_LIMIT:
        return None
    with Image.open(io.BytesIO(data)) as source:
        if source.width * source.height > 16_000_000:
            return None
        image = ImageOps.exif_transpose(source)
        image.thumbnail(SIZES[size], Image.Resampling.LANCZOS)
        return image.convert('RGBA')


def save_cache(image, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.tmp', delete=False) as staging:
        temporary = Path(staging.name)
        try:
            # Opaque artwork is much smaller as JPEG. Keep the alpha on logos.
            if image.getchannel('A').getextrema() == (255, 255):
                image.convert('RGB').save(staging, 'JPEG', quality=85)
            else:
                image.save(staging, 'PNG')
        except BaseException:
            staging.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def save_if_possible(image, target):
    if image is not None and target is not None:
        try:
            save_cache(image, target)
        except OSError:
            pass


def load_image(reference, cache=None, seed=None, size='card', *, allow_network=True):
    remote = catalog.valid_web(reference)
    target = cache_file(cache, reference, size) if remote and cache else None
    if not remote:
        with Path(reference).open('rb') as stream:
            return decode_image(stream.read(IMAGE_LIMIT + 1), size)
    for location in candidates(cache, seed, reference, size):
        try:
            with location.open('rb') as stream:
                image = decode_image(stream.read(IMAGE_LIMIT + 1), size)
            if image is not None:
                if location != target:
                    save_if_possible(image, target)
                return image
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    if not allow_network:
        return None
    address = download_reference(reference, size)
    with catalog.web_open(address, timeout=4.0) as stream:
        if stream.headers.get('Content-Type', '').split(';')[0] in ('text/html', 'application/json'):
            return None
        image = decode_image(stream.read(IMAGE_LIMIT + 1), size)
    save_if_possible(image, target)
    return image


@dataclass(frozen=True)
class Job:
    key: tuple
    lane: str
    priority: int
    run: object


class WorkQueue:
    def __init__(self, events, lanes=None):
        self.events = events
        self.condition = threading.Condition()
        self.groups = {}
        self.running = set()
        self.closed = False
        for lane, count in (lanes or {'disk': 2, 'network': 8, 'lookup': 3}).items():
            for _ in range(count):
                threading.Thread(target=self.worker, args=(lane,), daemon=True, name=f'PluckPlay {lane}').start()

    def set_group(self, group, jobs):
        with self.condition:
            self.groups[group] = {job.key: job for job in jobs}
            self.condition.notify_all()

    def add(self, group, job):
        with self.condition:
            self.groups.setdefault(group, {})[job.key] = job
            self.condition.notify_all()

    def finish(self, key):
        with self.condition:
            self.running.discard(key)
            for group in self.groups.values():
                group.pop(key, None)
            self.condition.notify_all()

    def next_job(self, lanes):
        for lane in lanes:
            candidates = (job for group in self.groups.values() for job in group.values()
                          if job.lane == lane and job.key not in self.running)
            if job := min(candidates, key=lambda item: item.priority, default=None):
                return job
        return None

    def worker(self, lane):
        while True:
            with self.condition:
                job = self.next_job((lane,))
                while job is None and not self.closed:
                    self.condition.wait()
                    job = self.next_job((lane,))
                if self.closed:
                    return
                self.running.add(job.key)
            try:
                result = job.run()
            except (OSError, ValueError, Image.DecompressionBombError, sqlite3.Error):
                result = None
            self.events.put(('artwork', job.key, job.lane, result))

    def close(self):
        with self.condition:
            self.closed = True
            self.groups.clear()
            self.condition.notify_all()


def poster_identity(item):
    media, title, year, alternate = media_details.identity(item['name'], item['kind'])
    normalized = words(alternate or title).strip()
    if normalized:
        return media, normalized, year
    return None


class PosterLookup:
    def __init__(self, db):
        self.db = db
        self.worker = threading.local()
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.paused_until = 0.0

    def resolve(self, identity, items):
        media, normalized, year = identity
        name, kind = items[0]['name'], items[0]['kind']
        key = f'{media}:{normalized}'
        with closing(catalog.connect(self.db)) as db:
            path = catalog.cached_poster(db, key, year)
            if path is None and media == 'movie':
                path = catalog.cached_poster(db, normalized, year)
            if path is None:
                with self.lock:
                    if time.monotonic() < self.paused_until:
                        return None
                saved = catalog.preference(db, tmdb.CREDENTIAL_PREF)
                if not saved:
                    return None
                try:
                    if saved != getattr(self.worker, 'saved', None):
                        self.worker.client = tmdb.Client(tmdb.saved_credential(db), self.stop)
                        self.worker.saved = saved
                    path = self.search(self.worker.client, name, kind, media, year)
                except tmdb.TmdbError as error:
                    with self.lock:
                        self.paused_until = time.monotonic() + (60 if error.status in (401, 403, 429) else 15)
                    return None
                catalog.cache_poster(db, key, year, path)
            reference = media_details.image_url(path, 'w342')
            if reference:
                with db:
                    db.executemany('''UPDATE media SET tmdb_poster=? WHERE id=? AND name=? AND kind=?
                                      AND personal=1 AND tmdb_poster='' AND official_poster='' ''',
                                   [(reference, item['id'], item['name'], item['kind']) for item in items])
            return reference

    @staticmethod
    def search(client, name, kind, media, year):
        _, title, _, alternate = media_details.identity(name, kind)
        rows = client.search_results(title, year, media)
        match = tmdb.match_title(rows, title, year, media)
        if not match and alternate:
            match = tmdb.match_title(client.search_results(alternate, '', media), alternate, '', media)
        path = (match or {}).get('poster_path')
        return path if media_details.image_url(path) else ''
