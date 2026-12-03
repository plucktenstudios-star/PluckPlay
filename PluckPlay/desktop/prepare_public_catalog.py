"""Build the public catalog and a separate, local playback map."""
import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import hmac
import json
from pathlib import Path
import secrets
import sqlite3
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog
from classification import words
import media_details
import official_catalog


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def playback_origin(value):
    value = value.rstrip('/')
    parsed = urlsplit(value)
    if (not official_catalog.public_address(value) or parsed.scheme != 'https' or parsed.path or parsed.query):
        raise ValueError('Informe a origem HTTPS do servidor de reprodução.')
    return value


def media_identity(name, kind):
    media, title, year, alternate = media_details.identity(name, kind)
    normalized = words(alternate or title).strip()
    cache_key = '\x1f'.join((media, normalized, year))
    return cache_key, (media, title, year, alternate)


def cached_artwork(filename):
    if filename is None:
        return {}
    db = sqlite3.connect(filename.resolve().as_uri() + '?mode=ro', uri=True)
    art = {}
    with closing(db):
        for name, kind, tmdb_info, official_info, poster in db.execute('''SELECT name, kind, tmdb_details,
            official_details, coalesce(nullif(tmdb_poster, ''), official_poster) FROM media
            WHERE tmdb_details <> '' OR official_details <> '' OR tmdb_poster <> '' OR official_poster <> '' '''):
            key, (media, _, _, _) = media_identity(name, kind)
            for raw in (tmdb_info, official_info):
                try:
                    details = media_details.decode(raw)
                except ValueError:
                    continue
                if details.get('media') == media:
                    art[key] = {**art.get(key, {}), **{field: value for field, value in details.items() if value}}
            if (image := media_details.image_reference(poster)) and not art.get(key, {}).get('poster'):
                art[key] = {**art.get(key, {'media': media}), 'poster': image}
    return art


def build(playlist, output, key, origin, artwork):
    source = playlist.resolve()
    output.mkdir(parents=True, exist_ok=False)
    delivery = output / 'delivery'
    delivery.mkdir()
    items, details, shards, counts = [], {}, {}, Counter()
    with closing(sqlite3.connect(output / 'playback.sqlite')) as db, db, source.open('rb') as stream:
        db.execute('CREATE TABLE streams (id TEXT PRIMARY KEY, url TEXT NOT NULL, agent TEXT, referrer TEXT) WITHOUT ROWID')
        for name, group, kind, url, logo, agent, referrer, genre, studio, _ in catalog.read_entries(stream, source, str(source)):
            if not catalog.valid_web(url):
                continue
            stream_id = hmac.digest(key, url.encode('utf-8'), 'sha256').hex()[:40]
            inserted = db.execute('INSERT OR IGNORE INTO streams VALUES (?,?,?,?)', (stream_id, url, agent, referrer))
            if not inserted.rowcount:
                continue
            if len(items) >= official_catalog.MAX_ITEMS:
                raise ValueError('O catálogo oficial aceita até 500 mil entradas.')
            row = {'name': name, 'group': group, 'kind': kind, 'url': f'{origin}/v/{stream_id}',
                   'logo': media_details.image_reference(logo), 'genre': genre.strip(), 'studio': studio.strip()}
            if kind != 'TV ao vivo':
                cache_key, identity = media_identity(name, kind)
                if identity[1] and words(identity[1]).strip():
                    detail_key = sha256(cache_key.encode('utf-8')).hexdigest()[:40]
                    shards.setdefault(stream_id[:2], {})[stream_id] = [detail_key, *identity]
                    if detail_key in details or (info := artwork.get(cache_key)):
                        if detail_key not in details:
                            details[detail_key] = info
                        row['detail'] = detail_key
            counts[kind] += 1
            items.append(row)
    if not items:
        raise ValueError('A playlist não contém transmissões HTTP ou HTTPS.')
    packed = official_catalog.encode(items, details)
    revision_hash = sha256(packed)
    (delivery / 'catalogo.json.gz').write_bytes(packed)
    index = delivery / 'index'
    index.mkdir()
    for prefix, entries in sorted(shards.items()):
        raw = encode(entries)
        (index / f'{prefix}.json').write_bytes(raw)
        revision_hash.update(raw)
    manifest = {'revision': revision_hash.hexdigest(), 'entries': len(items)}
    (delivery / 'current.json').write_bytes(encode(manifest))
    return {'entries': dict(counts), 'cached_titles': len(details), 'catalog_bytes': len(packed),
            'index_files': len(shards), 'revision': manifest['revision']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('playlist', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--identity-key', required=True, type=Path)
    parser.add_argument('--playback-origin', required=True, type=playback_origin)
    parser.add_argument('--metadata-db', type=Path)
    args = parser.parse_args()
    key_file = args.identity_key.resolve()
    if args.out.resolve() in key_file.parents:
        parser.error('Guarde a chave de identidade fora da pasta da publicação.')
    try:
        with key_file.open('xb') as stream:
            stream.write(secrets.token_bytes(32))
    except FileExistsError:
        pass
    key = key_file.read_bytes()
    if len(key) != 32:
        parser.error('A chave de identidade precisa ter 32 bytes. Use a chave da primeira publicação.')
    print(json.dumps(build(args.playlist, args.out, key, args.playback_origin, cached_artwork(args.metadata_db))))


if __name__ == '__main__':
    main()
