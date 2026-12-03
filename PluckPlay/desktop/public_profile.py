"""Public delivery endpoints. The portable package contains only these URLs."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

import media_details
import official_catalog
import tmdb


PLAYBACK_PATH = re.compile(r'/v/([A-Za-z0-9_-]{22,96})')
SUPABASE_KEY = re.compile(r'sb_publishable_[A-Za-z0-9_-]{15,100}')


class PublicProfile:
    def __init__(self, filename):
        path = Path(filename)
        values = json.loads(path.read_text(encoding='utf-8-sig'))
        self.seed = path.with_name(official_catalog.SNAPSHOT)
        required = {'catalogUrl', 'metadataUrl', 'playbackOrigin'}
        if not isinstance(values, dict) or not required <= values.keys() <= (required | {'publishableKey'}) or not all(
                isinstance(value, str) for value in values.values()):
            raise ValueError('Configuração pública do catálogo inválida.')
        self.catalog_url = values['catalogUrl']
        self.metadata_url = values['metadataUrl'].rstrip('/')
        self.playback_origin = values['playbackOrigin'].rstrip('/')
        self.publishable_key = values.get('publishableKey', '')
        for url in (self.catalog_url, self.metadata_url, self.playback_origin):
            if not url.startswith('https://') or not official_catalog.public_address(url) or urlsplit(url).query:
                raise ValueError('Use endereços públicos HTTPS para o catálogo.')
        origin = urlsplit(self.playback_origin)
        if origin.path:
            raise ValueError('Informe somente a origem HTTPS do servidor de reprodução.')
        if self.publishable_key and (not SUPABASE_KEY.fullmatch(self.publishable_key) or
                not urlsplit(self.catalog_url).hostname.endswith('.supabase.co') or
                urlsplit(self.catalog_url).netloc != urlsplit(self.metadata_url).netloc):
            raise ValueError('Use somente a chave publicável do mesmo projeto Supabase do catálogo.')

    @property
    def headers(self):
        return {'apikey': self.publishable_key} if self.publishable_key else {}

    def stream_id(self, url):
        if not url.startswith(self.playback_origin + '/'):
            return None
        path = url[len(self.playback_origin):]
        match = PLAYBACK_PATH.fullmatch(path)
        return match[1] if match else None

    def metadata(self, url, full):
        key = self.stream_id(url)
        if not key:
            return {}
        request = Request(f'{self.metadata_url}/{key}?detail={int(full)}', headers={'Accept': 'application/json', **self.headers})
        with build_opener(tmdb.NoRedirects()).open(request, timeout=8) as response:
            data = response.read(media_details.MAX_DETAIL_BYTES + 1)
        if len(data) > media_details.MAX_DETAIL_BYTES:
            raise ValueError('A ficha ultrapassa o tamanho permitido.')
        return media_details.decode(data)
