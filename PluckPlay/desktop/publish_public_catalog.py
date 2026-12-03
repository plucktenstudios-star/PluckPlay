"""Upload only the public artifacts to private Supabase Storage."""
import argparse
import getpass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def publish(folder, project, credential):
    manifest_file = folder / 'current.json'
    manifest = json.loads(manifest_file.read_bytes())
    revision = manifest.get('revision', '')
    if not re.fullmatch(r'[a-f0-9]{64}', revision):
        raise ValueError('Informe a pasta delivery gerada pelo exportador.')
    snapshot = folder / 'catalogo.json.gz'
    shards = sorted((folder / 'index').glob('*.json'))
    digest = sha256(snapshot.read_bytes())
    for shard in shards:
        if not re.fullmatch(r'[a-f0-9]{2}\.json', shard.name):
            raise ValueError('Nome inválido no índice do catálogo.')
        digest.update(shard.read_bytes())
    if digest.hexdigest() != revision:
        raise ValueError('O catálogo ou índice foi alterado após a exportação.')
    endpoint = f'https://{project}.supabase.co/storage/v1/object/pluckplay-library/'

    def upload(artifact):
        filename, path, content_type = artifact
        request = Request(endpoint + path, method='POST', data=filename.read_bytes(), headers={
            'apikey': credential, 'Content-Type': content_type, 'x-upsert': 'true',
        })
        for attempt in range(3):
            try:
                with build_opener(NoRedirects()).open(request, timeout=60):
                    return
            except HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise RuntimeError(f'O Storage retornou HTTP {error.code} para {filename.name}.') from None
            except (TimeoutError, URLError):
                if attempt == 2:
                    raise RuntimeError(f'Falha de conexão ao enviar {filename.name}.') from None
            time.sleep(2 ** attempt)

    upload((snapshot, f'{revision}/catalogo.json.gz', 'application/gzip'))
    with ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(upload, ((file, f'{revision}/index/{file.name}', 'application/json') for file in shards)))
    upload((manifest_file, 'current.json', 'application/json'))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('delivery', type=Path)
    parser.add_argument('--project', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9]{20}', args.project):
        parser.error('Informe a referência do projeto no Supabase.')
    secret = os.getenv('PLUCKPLAY_STORAGE_SECRET') or getpass.getpass('Chave secreta do Storage (campo oculto): ')
    if not re.fullmatch(r'sb_secret_[A-Za-z0-9_-]{15,100}', secret):
        parser.error('Use uma chave secreta do projeto Supabase.')
    try:
        print(json.dumps(publish(args.delivery, args.project, secret)))
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
