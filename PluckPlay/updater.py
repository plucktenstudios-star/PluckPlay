import base64
import ctypes
import json
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


DEFAULT_VERSION = '1.5.0'
VERSION_PATTERN = re.compile(r'(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})\.(?:0|[1-9][0-9]{0,4})')
SHUTDOWN = ctypes.CFUNCTYPE(None)
CAN_SHUTDOWN = ctypes.CFUNCTYPE(ctypes.c_int)


@dataclass(frozen=True)
class ReleaseInfo:
    version: str = DEFAULT_VERSION
    feed: str = ''
    public_key: str = ''
    test_channel: bool = False

    @classmethod
    def load(cls, root: Path):
        path = root / 'release-info.json'
        if not path.is_file():
            return cls()
        info = cls(**json.loads(path.read_text(encoding='utf-8')))
        if not VERSION_PATTERN.fullmatch(info.version) or len(base64.b64decode(info.public_key, validate=True)) != 32:
            raise ValueError('Dados da versão ou chave pública inválidos.')
        url = urlsplit(info.feed)
        local_test = info.test_channel and url.scheme == 'http' and url.hostname == '127.0.0.1'
        if (url.scheme != 'https' and not local_test) or not url.hostname or url.username or url.password or url.fragment:
            raise ValueError('Endereço do serviço de atualizações inválido.')
        return info


class Updater:
    def __init__(self, root, release, can_shutdown, shutdown):
        self.dll = ctypes.CDLL(str(root / 'WinSparkle.dll'))
        self._can_shutdown = CAN_SHUTDOWN(lambda: int(can_shutdown()))
        self._shutdown = SHUTDOWN(shutdown)
        self.function('set_app_details', None, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p)(
            'PluckPlay', 'PluckPlay', release.version)
        self.function('set_appcast_url', None, ctypes.c_char_p)(release.feed.encode('ascii'))
        if not self.function('set_eddsa_public_key', ctypes.c_int, ctypes.c_char_p)(release.public_key.encode('ascii')):
            raise ValueError('O WinSparkle rejeitou a chave pública.')
        self.function('set_registry_path', None, ctypes.c_char_p)(
            b'Software\\PluckPlay\\UpdateTest' if release.test_channel else b'Software\\PluckPlay\\Updates')
        self.function('set_can_shutdown_callback', None, CAN_SHUTDOWN)(self._can_shutdown)
        self.function('set_shutdown_request_callback', None, SHUTDOWN)(self._shutdown)
        self.function('init', None)()

    def function(self, name, result, *args):
        function = getattr(self.dll, 'win_sparkle_' + name)
        function.restype = result
        function.argtypes = args
        return function

    def check(self):
        self.function('check_update_with_ui', None)()

    def close(self):
        self.function('cleanup', None)()
