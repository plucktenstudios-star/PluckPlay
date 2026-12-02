import ctypes as ct
import os
import queue
import sys
import threading
import time
from pathlib import Path

from catalog import valid_web


class PlaybackError(Exception):
    pass


class TrackDescription(ct.Structure):
    pass


TrackDescription._fields_ = [('id', ct.c_int), ('name', ct.c_char_p), ('next', ct.POINTER(TrackDescription))]


def locate_vlc(configured=''):
    directories = [Path(configured)] if configured else []
    directories.append(Path(sys.executable).resolve().parent / 'VLC')
    for variable in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)'):
        if root := os.environ.get(variable):
            directories.append(Path(root) / 'VideoLAN' / 'VLC')
    if sys.platform == 'win32':
        import winreg
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\VideoLAN\VLC',
                                    access=winreg.KEY_READ | view) as key:
                    directories.append(Path(winreg.QueryValueEx(key, 'InstallDir')[0]))
            except OSError:
                pass
    for directory in directories:
        if (directory / 'libvlc.dll').is_file() and (directory / 'plugins').is_dir():
            try:
                with (directory / 'libvlc.dll').open('rb') as dll:
                    dll.seek(0x3c)
                    header = int.from_bytes(dll.read(4), 'little')
                    dll.seek(header + 4)
                    machine = int.from_bytes(dll.read(2), 'little')
                if machine == {4: 0x14c, 8: 0x8664}.get(ct.sizeof(ct.c_void_p)):
                    return directory
            except OSError:
                pass
    return None


class LibVlc:
    def __init__(self, directory):
        if directory is None:
            raise PlaybackError('Instale o VLC de 64 bits ou selecione sua pasta nas configurações.')
        self.dll_dir = os.add_dll_directory(str(directory))
        try:
            self.dll = ct.CDLL(str(directory / 'libvlc.dll'))
            self.bind()
            options = (b'--ignore-config', b'--no-video-title-show', b'--no-snapshot-preview',
                       b'--no-media-library', b'--no-stats', b'--network-caching=1800', b'--quiet')
            args = (ct.c_char_p * len(options))(*options)
            self.instance = self.fn('new')(len(options), args)
            if not self.instance:
                raise PlaybackError('O VLC não conseguiu iniciar o player integrado.')
        except BaseException:
            self.dll_dir.close()
            raise

    def bind(self):
        pointer, number, timestamp, string = ct.c_void_p, ct.c_int, ct.c_int64, ct.c_char_p
        signatures = {
            'get_version': (string,), 'new': (pointer, number, ct.POINTER(string)), 'release': (None, pointer),
            'media_new_path': (pointer, pointer, string), 'media_new_location': (pointer, pointer, string),
            'media_add_option': (None, pointer, string), 'media_release': (None, pointer),
            'media_player_new_from_media': (pointer, pointer), 'media_player_release': (None, pointer),
            'media_player_set_hwnd': (None, pointer, pointer), 'media_player_play': (number, pointer),
            'media_player_stop': (None, pointer), 'media_player_set_pause': (None, pointer, number),
            'media_player_get_state': (number, pointer), 'media_player_get_time': (timestamp, pointer),
            'media_player_get_length': (timestamp, pointer), 'media_player_set_time': (None, pointer, timestamp),
            'media_player_is_seekable': (number, pointer), 'media_player_can_pause': (number, pointer),
            'video_set_key_input': (None, pointer, ct.c_uint), 'video_set_mouse_input': (None, pointer, ct.c_uint),
            'audio_set_volume': (number, pointer, number),
            'audio_get_track_description': (ct.POINTER(TrackDescription), pointer),
            'video_get_spu_description': (ct.POINTER(TrackDescription), pointer),
            'track_description_list_release': (None, ct.POINTER(TrackDescription)),
            'audio_get_track': (number, pointer), 'audio_set_track': (number, pointer, number),
            'video_get_spu': (number, pointer), 'video_set_spu': (number, pointer, number),
        }
        version = self.fn('get_version')
        version.restype = string
        if not version().startswith(b'3.'):
            raise PlaybackError('O player integrado requer o VLC da série 3.')
        for name, (returns, *args) in signatures.items():
            function = self.fn(name)
            function.restype = returns
            function.argtypes = args

    def fn(self, name):
        return getattr(self.dll, 'libvlc_' + name)

    def open(self, item, handle):
        address = item['url']
        if valid_web(address):
            factory = self.fn('media_new_location')
        elif Path(address).is_file():
            factory = self.fn('media_new_path')
        else:
            raise PlaybackError('O arquivo de vídeo foi movido ou não está acessível.')
        media = factory(self.instance, address.encode('utf-8'))
        if not media:
            raise PlaybackError('O VLC não conseguiu abrir esta mídia.')
        try:
            for field, option in (('agent', ':http-user-agent='), ('referrer', ':http-referrer=')):
                if item.get(field):
                    self.fn('media_add_option')(media, (option + item[field]).encode('utf-8'))
            player = self.fn('media_player_new_from_media')(media)
        finally:
            self.fn('media_release')(media)
        if not player:
            raise PlaybackError('O VLC não conseguiu criar o player.')
        self.fn('media_player_set_hwnd')(player, handle)
        self.fn('video_set_key_input')(player, 0)
        self.fn('video_set_mouse_input')(player, 0)
        if self.fn('media_player_play')(player) != 0:
            self.stop(player)
            raise PlaybackError('O VLC não conseguiu iniciar a reprodução.')
        return player

    def stop(self, player):
        self.fn('media_player_stop')(player)
        self.fn('media_player_release')(player)

    def tracks(self, player, category):
        action = 'audio_get_track' if category == 'audio' else 'video_get_spu'
        entries = self.fn(action + '_description')(player)
        cursor, result = entries, []
        try:
            while cursor and len(result) < 100:
                track = cursor.contents
                result.append((track.id, (track.name or b'').decode('utf-8', 'replace')))
                cursor = track.next
        finally:
            if entries:
                self.fn('track_description_list_release')(entries)
        return self.fn(action)(player), tuple(result)

    def close(self):
        self.fn('release')(self.instance)
        self.dll_dir.close()


class Playback:
    def __init__(self, events, volume):
        self.commands = queue.Queue()
        self.events = events
        self.volume = volume
        self.tracks = {}
        self.thread = threading.Thread(target=self.run, name='PluckPlay VLC', daemon=True)
        self.thread.start()

    def send(self, command, *args):
        self.commands.put((command, args))

    def run(self):
        engine = player = current_directory = None
        token = 0
        deadline = last_poll = last_tracks = 0.0
        volume_pending = False
        resume = 0
        try:
            while True:
                try:
                    command, args = self.commands.get(timeout=0.2)
                except queue.Empty:
                    command, args = None, ()
                try:
                    if command in ('play', 'stop', 'close') and player:
                        engine.stop(player)
                        player = None
                    if command == 'close':
                        return
                    if command == 'play':
                        token, directory, item, handle, resume = args
                        self.tracks, last_tracks = {}, 0.0
                        if engine and current_directory != directory:
                            engine.close()
                            engine = None
                        if not engine:
                            engine = LibVlc(directory)
                            current_directory = directory
                        player = engine.open(item, handle)
                        deadline = time.monotonic() + 30
                        volume_pending = True
                    if command == 'volume':
                        self.volume = args[0]
                        volume_pending = True
                    if not player:
                        continue
                    fn = engine.fn
                    if command == 'pause' and fn('media_player_can_pause')(player):
                        fn('media_player_set_pause')(player, fn('media_player_get_state')(player) != 4)
                    if command == 'seek' and fn('media_player_is_seekable')(player):
                        fn('media_player_set_time')(player, args[0])
                    if command == 'track' and args[0] in ('audio', 'subtitle'):
                        action = 'audio_set_track' if args[0] == 'audio' else 'video_set_spu'
                        fn(action)(player, args[1])
                        last_tracks = 0.0
                    now = time.monotonic()
                    if now - last_poll < 0.2:
                        continue
                    last_poll = now
                    state = fn('media_player_get_state')(player)
                    position = max(0, fn('media_player_get_time')(player))
                    duration = max(0, fn('media_player_get_length')(player))
                    seekable = bool(fn('media_player_is_seekable')(player)) and duration > 0
                    if state in (3, 4):
                        deadline = 0
                        if now - last_tracks >= 2:
                            self.tracks = {category: engine.tracks(player, category) for category in ('audio', 'subtitle')}
                            last_tracks = now
                        if volume_pending:
                            volume_pending = fn('audio_set_volume')(player, self.volume) != 0
                        if resume and seekable:
                            if resume < duration:
                                fn('media_player_set_time')(player, resume)
                                position = resume
                            resume = 0
                    if state == 6:
                        self.events.put(('playback', token, state, position, duration, seekable, False))
                        engine.stop(player)
                        player = None
                        continue
                    if state == 7:
                        raise PlaybackError('Falha na reprodução. Confira o endereço ou tente outra transmissão.')
                    if deadline and now >= deadline:
                        raise PlaybackError('A transmissão demorou para responder. Tente novamente.')
                    pausable = bool(fn('media_player_can_pause')(player))
                    self.events.put(('playback', token, state, position, duration, seekable, pausable))
                except (PlaybackError, OSError, AttributeError) as error:
                    if player:
                        engine.stop(player)
                        player = None
                    message = str(error) if isinstance(error, PlaybackError) else 'Não foi possível carregar o VLC. Confira a instalação de 64 bits.'
                    self.events.put(('playback_error', token, message))
        finally:
            if engine:
                engine.close()
            self.events.put(('player_closed',))
