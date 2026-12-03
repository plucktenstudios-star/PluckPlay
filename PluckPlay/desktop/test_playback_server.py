from contextlib import closing
from http.server import ThreadingHTTPServer
import io
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import playback_server


class PlaybackTests(unittest.TestCase):
    def test_forwards_a_video_range_without_exposing_the_source(self):
        key = 'a' * 40
        upstream = 'https://provider.example/movie/user/password/1.mp4'
        with TemporaryDirectory() as temporary:
            database = Path(temporary) / 'playback.sqlite'
            with closing(sqlite3.connect(database)) as db, db:
                db.execute('CREATE TABLE streams (id TEXT PRIMARY KEY, url TEXT, agent TEXT, referrer TEXT)')
                db.execute('INSERT INTO streams VALUES (?, ?, ?, ?)', (key, upstream, '', ''))
            handler = playback_server.make_handler(database, {'provider.example'}, 2)
            remote = io.BytesIO(b'mp4!')
            remote.status = 206
            reply_headers = {'Content-Type': 'video/mp4', 'Content-Length': '4', 'Content-Range': 'bytes 0-3/100',
                             'Accept-Ranges': 'bytes', 'Location': upstream, 'Set-Cookie': 'provider=secret'}
            remote.getheader = lambda name, default='': reply_headers.get(name, default)
            with ThreadingHTTPServer(('127.0.0.1', 0), handler) as app, patch.object(
                    playback_server, 'fetch', return_value=(Mock(), remote)) as fetch:
                worker = Thread(target=app.serve_forever, daemon=True)
                worker.start()
                try:
                    base = f'http://127.0.0.1:{app.server_port}'
                    with urlopen(Request(f'{base}/v/{key}', headers={'Range': 'bytes=0-3'}), timeout=5) as response:
                        self.assertEqual(response.status, 206)
                        self.assertEqual(response.headers['Content-Range'], 'bytes 0-3/100')
                        self.assertIsNone(response.headers.get('Location'))
                        self.assertIsNone(response.headers.get('Set-Cookie'))
                        self.assertEqual(response.read(), b'mp4!')
                    with self.assertRaises(HTTPError) as error:
                        urlopen(f'{base}/v/{"b" * 40}', timeout=5)
                    with closing(error.exception) as missing:
                        self.assertEqual(missing.code, 404)
                    self.assertEqual(fetch.call_count, 1)
                    self.assertEqual(fetch.call_args.args[3]['Range'], 'bytes=0-3')
                finally:
                    app.shutdown()
                    worker.join()

    def test_blocks_nonpublic_provider_addresses(self):
        with patch.object(socket, 'getaddrinfo', return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 80))]):
            with self.assertRaises(OSError):
                playback_server.connect('http://provider.example/test.mp4', {'provider.example'})


if __name__ == '__main__':
    unittest.main()
