"""Empacota a interface web do PluckPlay em um aplicativo Tizen (.wgt) para TVs Samsung."""
import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

TIZEN_DIR = Path(__file__).resolve().parent
PROJECT = TIZEN_DIR.parent
DESKTOP = PROJECT / 'desktop'


def build_wgt(output: Path, key_file: Path | None = None):
    package = json.loads((DESKTOP / 'package.json').read_text(encoding='utf-8'))
    version = package['version']
    env = os.environ.copy()
    if key_file:
        key = key_file.read_text(encoding='ascii').strip()
        if not re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]{15,100}', key):
            raise ValueError('Informe somente a chave publicável.')
        env['VITE_PLUCKPLAY_KEY'] = key

    subprocess.run([shutil.which('npm.cmd') or 'npm.cmd', 'run', 'build'], cwd=DESKTOP, env=env, check=True)
    output.mkdir(parents=True, exist_ok=True)
    wgt_path = output / f'PluckPlay-Tizen-{version}.wgt'

    with tempfile.TemporaryDirectory(prefix='pluckplay-tizen-') as tmp:
        stage = Path(tmp)
        shutil.copytree(DESKTOP / 'dist', stage, dirs_exist_ok=True)
        index_html = stage / 'index.html'
        html = index_html.read_text(encoding='utf-8')
        if '$WEBAPIS/webapis/webapis.js' not in html:
            html = html.replace('</head>', '<script type="text/javascript" src="$WEBAPIS/webapis/webapis.js"></script></head>', 1)
            index_html.write_text(html, encoding='utf-8')

        cfg = (TIZEN_DIR / 'config.xml').read_text(encoding='utf-8')
        cfg = re.sub(r'version="[^"]+"', f'version="{version}"', cfg, count=1)
        (stage / 'config.xml').write_text(cfg, encoding='utf-8')

        with Image.open(PROJECT / 'assets' / 'pluckplay.ico') as ico:
            ico.convert('RGBA').resize((256, 256), Image.Resampling.LANCZOS).save(stage / 'icon.png')

        tizen_cli = shutil.which('tizen.bat') or shutil.which('tizen')
        if tizen_cli:
            subprocess.run([tizen_cli, 'package', '-t', 'wgt', '-o', str(output), '--', str(stage)], check=True)
            built = output / 'PluckPlay.wgt'
            if built.is_file():
                built.replace(wgt_path)
                return wgt_path

        with ZipFile(wgt_path, 'w', compression=ZIP_DEFLATED, compresslevel=6) as zf:
            for file in sorted(stage.rglob('*')):
                if file.is_file():
                    zf.write(file, file.relative_to(stage))
    return wgt_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--tmdb-key-file', type=Path)
    args = parser.parse_args()
    print(build_wgt(args.out.resolve(), args.tmdb_key_file.resolve() if args.tmdb_key_file else None), flush=True)


if __name__ == '__main__':
    main()
