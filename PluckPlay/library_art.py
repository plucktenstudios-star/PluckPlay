import time
from collections import OrderedDict
from functools import partial

import artwork
import catalog
import tmdb


class LibraryArt:
    def __init__(self, app, resources):
        self.app = app
        self.cache = app.db.parent / 'capas'
        self.seed = resources / 'capas-iniciais'
        self.queue = artwork.WorkQueue(app.events)
        self.lookup = artwork.PosterLookup(app.db)
        self.memory = OrderedDict()
        self.failures = OrderedDict()
        self.bad_disk = OrderedDict()
        self.tiles = []
        self.callbacks = {'hero': {}, 'detail': {}}
        self.viewport_job = None

    @staticmethod
    def remember(cache, key, value, limit):
        cache[key] = value
        cache.move_to_end(key)
        if len(cache) > limit:
            cache.popitem(last=False)

    def reset_library(self):
        self.tiles.clear()
        self.hide('tiles', 'lookups', 'hero')

    def hide(self, *groups):
        for group in groups:
            self.queue.set_group(group, ())
            if group in self.callbacks:
                self.callbacks[group].clear()

    def add_tile(self, widget, row, size='card'):
        references = tuple(dict.fromkeys(ref for field in ('tmdb_poster', 'official_poster', 'logo')
                                         if (ref := row[field])))
        identity = None
        if not references and row['personal'] and row['kind'] in ('Filmes', 'Séries'):
            identity = artwork.poster_identity(row)
        if references or identity:
            self.tiles.append((widget, row, size, references, identity))

    def schedule(self):
        if self.viewport_job is None and not self.app.closing:
            self.viewport_job = self.app.root.after_idle(self.viewport)

    def image_job(self, key, priority):
        _, reference, size = key
        local = key not in self.bad_disk and artwork.has_local(self.cache, self.seed, reference, size)
        lane = 'disk' if local or not catalog.valid_web(reference) else 'network'
        return artwork.Job(key, lane, priority, partial(
            artwork.load_image, reference, self.cache, self.seed, size, allow_network=lane == 'network'))

    def viewport(self):
        self.viewport_job = None
        app = self.app
        if app.closing or app.current or app.detail or not app.scroll.winfo_ismapped():
            return
        height = app.scroll.winfo_height()
        top = app.scroll.winfo_rooty()
        now = time.monotonic()
        configured = bool(catalog.preference(app.conn, tmdb.CREDENTIAL_PREF))
        downloads, lookups = {}, {}
        for widget, row, size, references, identity in self.tiles:
            y = widget.winfo_rooty() - top
            if y >= height + 150 or y + widget.winfo_height() < -32 or not widget.winfo_ismapped():
                continue
            priority = max(y, 0) + (1000 if y >= height else 0)
            if identity and not references and not widget.logo and configured:
                key = ('poster', *identity)
                reference = self.memory.get(key)
                if reference:
                    references = (reference,)
                elif not self.failures.get(key, 0) > now:
                    best, rows = lookups.setdefault(key, (priority, []))
                    rows.append(row)
                    lookups[key] = (min(best, priority), rows)
            for reference in references:
                key = ('image', reference, size)
                image = self.memory.get(key)
                if image is not None:
                    self.memory.move_to_end(key)
                    if widget.logo is not image:
                        widget.set_logo(image)
                    break
                if self.failures.get(key, 0) > now:
                    continue
                if key not in downloads or priority < downloads[key].priority:
                    downloads[key] = self.image_job(key, priority)
                break
        self.queue.set_group('tiles', downloads.values())
        self.queue.set_group('lookups', (
            artwork.Job(key, 'lookup', priority, partial(self.lookup.resolve, key[1:], rows))
            for key, (priority, rows) in lookups.items()
        ))

    def request(self, group, reference, size, priority, callback):
        key = ('image', reference, size)
        if key in self.memory:
            self.memory.move_to_end(key)
            callback(self.memory[key])
        elif self.failures.get(key, 0) <= time.monotonic():
            self.callbacks[group].setdefault(key, []).append((priority, callback))
            self.queue.add(group, self.image_job(key, min(p for p, _ in self.callbacks[group][key])))

    def complete(self, key, lane, result):
        self.queue.finish(key)
        if key[0] == 'image' and result is None and lane == 'disk' and catalog.valid_web(key[1]):
            # A corrupt saved thumbnail can be replaced by downloading it again.
            self.remember(self.bad_disk, key, True, 256)
            for group, pending in self.callbacks.items():
                if key in pending:
                    self.queue.add(group, self.image_job(key, min(p for p, _ in pending[key])))
        else:
            if result:
                self.remember(self.memory, key, result, 144)
            else:
                self.remember(self.failures, key, time.monotonic() + (600 if result == '' else 30), 512)
            for pending in self.callbacks.values():
                for _, callback in pending.pop(key, ()):
                    callback(result)
        self.schedule()

    def credential_changed(self):
        self.failures = OrderedDict((key, value) for key, value in self.failures.items() if key[0] != 'poster')
        with self.lookup.lock:
            self.lookup.paused_until = 0
        self.schedule()

    def close(self):
        self.lookup.stop.set()
        self.queue.close()
