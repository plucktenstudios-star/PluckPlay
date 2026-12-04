"""Stream authorized media through opaque catalog IDs behind an HTTPS reverse proxy."""
import argparse
from contextlib import closing
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
from pathlib import Path
import re
import socket
import sqlite3
import ssl
from threading import BoundedSemaphore
from urllib.parse import urljoin, urlsplit


VIDEO = re.compile(r'/v/([a-f0-9]{40})')
RANGE = re.compile(r'bytes=(?:[0-9]{1,19}-[0-9]{0,19}|-[0-9]{1,19})')
TLS = ssl.create_default_context()
REDIRECTS = {301, 302, 303, 307, 308}


def connect(url, hosts):
    target = urlsplit(url)
    if (target.scheme not in ('https', 'http') or (target.hostname or '').lower() not in hosts or
            target.username is not None or target.password is not None or target.fragment):
        raise ValueError('Origem não autorizada')
    secure = target.scheme == 'https'
    port = target.port or (443 if secure else 80)
    addresses = socket.getaddrinfo(target.hostname, port, type=socket.SOCK_STREAM)
    for family, socktype, protocol, _, endpoint in addresses:
        address = ipaddress.ip_address(endpoint[0])
        if not (address.ipv4_mapped if address.version == 6 and address.ipv4_mapped else address).is_global:
            continue
        sock = socket.socket(family, socktype, protocol)
        try:
            sock.settimeout(18)
            sock.connect(endpoint)
            if secure:
                sock = TLS.wrap_socket(sock, server_hostname=target.hostname)
        except OSError:
            sock.close()
            continue
        connection = (http.client.HTTPSConnection if secure else http.client.HTTPConnection)(target.hostname, port, timeout=18)
        connection.sock = sock
        path = target.path or '/'
        if target.query:
            path += '?' + target.query
        return connection, path
    raise OSError('Origem de vídeo indisponível')


def fetch(url, hosts, method, headers):
    secure = urlsplit(url).scheme == 'https'
    for _ in range(4):
        if secure and urlsplit(url).scheme != 'https':
            raise ValueError('A origem redirecionou para HTTP')
        connection, path = connect(url, hosts)
        try:
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            if response.status not in REDIRECTS:
                return connection, response
            location = response.getheader('Location')
            if not location:
                raise ValueError('Redirecionamento inválido')
            destination = urljoin(url, location)
            if urlsplit(destination).netloc != urlsplit(url).netloc:
                headers = {key: value for key, value in headers.items() if key != 'Referer'}
            url = destination
            secure = secure or urlsplit(url).scheme == 'https'
        except Exception:
            connection.close()
            raise
        connection.close()
    raise ValueError('Limite de redirecionamentos atingido')


def make_handler(database, hosts, concurrency):
    database_uri = database.resolve().as_uri() + '?mode=ro'
    sessions = BoundedSemaphore(concurrency)

    class Playback(BaseHTTPRequestHandler):
        timeout = 30

        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            match = VIDEO.fullmatch(self.path)
            if not match:
                self.send_error(404)
                return
            span = self.headers.get('Range', '')
            if span and not RANGE.fullmatch(span):
                self.send_error(416)
                return
            if not sessions.acquire(blocking=False):
                self.send_error(503)
                return
            try:
                self.stream(match[1], span)
            finally:
                sessions.release()

        def stream(self, identifier, span):
            try:
                with closing(sqlite3.connect(database_uri, uri=True)) as db:
                    source = db.execute('SELECT url, agent, referrer FROM streams WHERE id=?', (identifier,)).fetchone()
                if source is None:
                    self.send_error(404)
                    return
                url, agent, referrer = source
                headers = {'User-Agent': agent or 'VLC/3.0', 'Accept-Encoding': 'identity'}
                if referrer:
                    headers['Referer'] = referrer
                if span:
                    headers['Range'] = span
                connection, remote = fetch(url, hosts, self.command, headers)
            except (OSError, ValueError, sqlite3.Error, http.client.HTTPException):
                self.send_error(502)
                return
            with closing(connection), closing(remote):
                mime = remote.getheader('Content-Type', '').partition(';')[0].strip().lower()
                if remote.status == 416:
                    self.send_error(416)
                    return
                if remote.status not in (200, 206) or (mime and not mime.startswith(('video/', 'audio/')) and
                        mime not in ('application/octet-stream', 'application/mp4', 'binary/octet-stream')):
                    self.send_error(502)
                    return
                self.send_response(remote.status)
                self.send_header('Content-Type', mime or 'application/octet-stream')
                self.send_header('Cache-Control', 'private, no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                for name in ('Content-Length', 'Content-Range', 'Accept-Ranges'):
                    value = remote.getheader(name)
                    if value and re.fullmatch(r'[A-Za-z0-9 */-]+', value):
                        self.send_header(name, value)
                self.end_headers()
                if self.command == 'GET':
                    try:
                        while chunk := remote.read(128 * 1024):
                            self.wfile.write(chunk)
                    except (OSError, http.client.HTTPException):
                        self.close_connection = True

    return Playback


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('--upstream', action='append', required=True, help='Approved provider hostname. Repeat as needed.')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--concurrency', type=int, default=8)
    args = parser.parse_args()
    if not args.database.is_file() or args.concurrency < 1 or not 1 <= args.port <= 65535:
        parser.error('Confira o mapa privado e as opções de porta e concorrência.')
    hosts = {host.strip().lower() for host in args.upstream}
    with ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(args.database, hosts, args.concurrency)) as server:
        server.daemon_threads = True
        print(f'PluckPlay playback em 127.0.0.1:{args.port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
