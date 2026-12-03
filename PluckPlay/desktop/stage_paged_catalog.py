"""Load the sanitized catalog into a private, write-only import schema."""
import argparse
import base64
from contextlib import closing
import hashlib
import hmac
from pathlib import Path
import re
import secrets
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import media_details
from classification import normalize, words
from tmdb import split_editions


EPISODE = re.compile(r'\bS(\d{1,3})[\s._-]*E(\d{1,4})\b', re.I)
SAFE_ID = re.compile(r'/v/([a-f0-9]{40})$')
SAFE_TEXT = re.compile(r'https?://\S+', re.I)
KINDS = {'Filmes': 'film', 'Séries': 'series', 'TV ao vivo': 'live'}


def clean(value, maximum=300):
    return SAFE_TEXT.sub('', media_details.clean(value, maximum)).strip()


def prepare(filename):
    groups, episodes = {}, []
    uri = filename.resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as source:
        for name, label, kind, address, payload, cover in source.execute('''SELECT name,grp,kind,url,
            official_details,official_poster FROM media WHERE official=1 ORDER BY id'''):
            item = SAFE_ID.search(address)
            if not item or not address.startswith('https://'):
                raise ValueError('O arquivo de origem precisa ser o catálogo sanitizado.')
            stable = item[1]
            kind = KINDS[kind]
            media, title, year, alternate = media_details.identity(name, 'Séries' if kind == 'series' else 'Filmes')
            episode = EPISODE.search(name) if kind == 'series' else None
            label_name = name[:episode.start()].rstrip(' -:._|') if episode else split_editions(name)[0]
            title_key = (kind, normalize(label_name)) if kind != 'live' else (kind, stable)
            details = media_details.decode(payload)
            card = {'title': clean(details.get('title') or label_name) or 'Sem título', 'kind': kind,
                    'genres': [clean(genre, 70) for genre in details.get('genres', []) if clean(genre, 70)],
                    'group': clean(label, 140) or 'Sem categoria'}
            if (poster := media_details.image_reference(details.get('poster') or cover)):
                card['poster'] = poster
            if (backdrop := media_details.image_reference(details.get('backdrop'))):
                card['backdrop'] = backdrop
            if (date := clean(details.get('release'), 10)[:4] or year):
                card['year'] = date
            if (overview := clean(details.get('overview'), 3000)):
                card['overview'] = overview
            if (certificate := clean(details.get('certificate'), 16)):
                card['certification'] = certificate
            runtime = int(details.get('runtime', 0))
            if runtime:
                hours, minutes = divmod(runtime, 60)
                card['runtime'] = f'{hours}h {minutes:02}min' if hours else f'{minutes} min'
            score = details.get('rating', 0)
            if score and details.get('votes') and 0 < score <= 10:
                card['rating'] = score
            priority = (10 if 'poster' in card else 0) + (5 if 'backdrop' in card else 0) + (3 if 'overview' in card else 0)
            query_key = hashlib.sha256('\x1f'.join((media, words(alternate or title).strip(), year)).encode()).hexdigest()[:40]
            query = [query_key, media, clean(title), year, clean(alternate)] if kind != 'live' else None
            previous = groups.get(title_key)
            identifier = previous[0] if previous else stable
            if not previous or priority > previous[4]:
                card['id'] = identifier
                category = card['genres'][0] if card['genres'] else card['group']
                groups[title_key] = (identifier, kind, category, normalize(card['title'] + ' ' + label_name), priority, card, query)
            if episode:
                number, season = int(episode[2]), int(episode[1])
                subtitle = clean(name[episode.end():].strip(' -:._|·'), 160)
                episodes.append((identifier, season, number, stable, f'{number}. {subtitle or f"Episódio {number}"}'))
    if not groups:
        raise ValueError('O catálogo sanitizado está vazio.')
    return groups.values(), episodes


def issue(path):
    password = secrets.token_urlsafe(32)
    salt = secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 4096)
    client = hashlib.sha256(hmac.digest(salted, b'Client Key', 'sha256')).digest()
    server = hmac.digest(salted, b'Server Key', 'sha256')
    encode = lambda value: base64.b64encode(value).decode('ascii')
    with path.open('x', encoding='ascii') as file:
        file.write(password)
    print('SCRAM-SHA-256$4096:' + encode(salt) + '$' + encode(client) + ':' + encode(server))


def load(args):
    import certifi
    import psycopg
    from psycopg.types.json import Jsonb

    password = args.credential.read_text(encoding='ascii').strip()
    params = {'host': args.host, 'dbname': 'postgres', 'user': args.user, 'password': password,
              'sslmode': 'verify-full', 'sslrootcert': str(args.ca) if args.ca else certifi.where(), 'connect_timeout': 12}
    if args.probe:
        with psycopg.connect(**params) as db, db.cursor() as cursor:
            cursor.execute('select 1')
            print('Conexão temporária de importação confirmada.')
        return
    titles, episodes = prepare(args.database)
    with psycopg.connect(**params) as db, db.cursor() as cursor:
        with cursor.copy('copy pluckplay_import.titles from stdin') as destination:
            for identifier, kind, group, search, priority, card, identity in titles:
                destination.write_row((identifier, kind, group, search, priority, Jsonb(card), Jsonb(identity) if identity else None))
        with cursor.copy('copy pluckplay_import.episodes from stdin') as destination:
            for row in episodes:
                destination.write_row(row)
    print(f'Importados {len(titles)} títulos e {len(episodes)} episódios na área privada.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--credential', required=True, type=Path)
    parser.add_argument('--issue', action='store_true')
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--ca', type=Path)
    parser.add_argument('--host')
    parser.add_argument('--user')
    parser.add_argument('--database', type=Path)
    arguments = parser.parse_args()
    if arguments.issue:
        issue(arguments.credential)
    else:
        load(arguments)
