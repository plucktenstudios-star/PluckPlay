import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import catalog
import official_catalog


class BundledCatalogTests(unittest.TestCase):
    def test_installed_playlist_imports_offline_and_preserves_the_personal_library(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            db = folder / 'catalog.db'
            playlist = folder / official_catalog.BUNDLED_PLAYLIST
            film = 'https://provider.example.com/movie/fixture-user/fixture-pass/100.mp4'
            episode = 'https://provider.example.com/series/fixture-user/fixture-pass/200.mp4'
            extra = 'https://public.example.com/movie/demo.mp4'
            catalog.initialize(db)
            with closing(catalog.connect(db)) as conn, conn:
                conn.execute("INSERT INTO media (name, grp, kind, url, position) VALUES ('Pessoal', 'Ação', 'Filmes', ?, 35)", (film,))
                conn.execute("INSERT INTO media (name, grp, kind, url) VALUES ('Adicionado', 'Ação', 'Filmes', ?)", (extra,))
            playlist.write_text(
                '#EXTM3U\n#EXTINF:-1,Filme\n' + film + '\n#EXTINF:-1,Série\n'
                '#EXTVLCOPT:http-user-agent=fixture-agent\n' + episode + '\n', encoding='utf-8')
            with patch.object(catalog, 'web_open', side_effect=AssertionError('Offline catalog used the network')):
                self.assertEqual(official_catalog.sync(db, bundled=playlist), 2)
                self.assertIsNone(official_catalog.sync(db, bundled=playlist))
            with closing(catalog.connect(db)) as conn:
                personal = conn.execute('SELECT name, personal, official, position FROM media WHERE url=?', (film,)).fetchone()
                integrated = conn.execute('SELECT kind, personal, official, agent FROM media WHERE url=?', (episode,)).fetchone()
                self.assertEqual(tuple(personal), ('Pessoal', 1, 1, 35))
                self.assertEqual(tuple(integrated), ('Séries', 0, 1, 'fixture-agent'))
            self.assertEqual(official_catalog.read_playlist(playlist), ([], 2))

            playlist.write_text('#EXTM3U\n#EXTINF:-1,Filme\n' + film + '\n', encoding='utf-8')
            self.assertEqual(official_catalog.sync(db, bundled=playlist), 1)
            playlist.write_text('#EXTM3U\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                official_catalog.sync(db, bundled=playlist)
            with closing(catalog.connect(db)) as conn:
                self.assertEqual(catalog.counts(conn, 'official'), {'Filmes': 1})
                self.assertEqual(catalog.counts(conn, 'personal'), {'Filmes': 2})


if __name__ == '__main__':
    unittest.main()
