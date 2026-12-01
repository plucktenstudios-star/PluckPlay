import io
import unittest
from pathlib import Path

from catalog import read_entries


class PlaylistHeaderTests(unittest.TestCase):
    def parse(self, body):
        path = Path('playlist.m3u')
        return list(read_entries(io.BytesIO(body.encode()), path, str(path)))

    def test_provider_session_metadata_does_not_turn_catalogue_into_hls(self):
        rows = self.parse('#EXTM3U\n#EXT-X-SESSION-DATA:DATA-ID="com.example.catalog"\n'
                          '#EXTINF:-1 group-title="Filmes",Primeiro filme\nhttps://example.com/primeiro.mp4\n'
                          '#EXTINF:-1 group-title="Filmes",Segundo filme\nhttps://example.com/segundo.mp4\n')
        self.assertEqual([row[0] for row in rows], ['Primeiro filme', 'Segundo filme'])

    def test_hls_media_playlist_keeps_the_playlist_as_one_playable_item(self):
        rows = self.parse('#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:4\n'
                          '#EXTINF:4.0,\nhttps://example.com/segmento.ts\n#EXT-X-ENDLIST\n')
        self.assertEqual([row[3] for row in rows], ['playlist.m3u'])


if __name__ == '__main__':
    unittest.main()
