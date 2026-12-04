"""Build the self-contained PluckPlay ZIP for Windows x64."""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


DESKTOP = Path(__file__).resolve().parent
PROJECT = DESKTOP.parent
VLC_VERSION = '3.0.24'
VLC_ARCHIVE_SHA256 = 'fcf30850371ad10c9373cc4f0f4501e7dee49e3e9ae9f20c72fb2661a1ca6323'
PORTABLE_README = '''PluckPlay portátil para Windows x64

Extraia o ZIP inteiro para uma pasta e abra PluckPlay.exe nessa pasta.
O player VLC e o runtime usados pelo aplicativo já estão incluídos.

Na primeira abertura, escolha Explorar demonstração ou Importar uma playlist.
Use Configurações → Testar reprodução para conferir o player nativo com o vídeo incluído.
As playlists, os favoritos e o histórico são salvos no perfil do Windows deste computador.
'''


def sha256(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def build_backend(work):
    env = {**os.environ, 'PYINSTALLER_CONFIG_DIR': str(work / 'cache')}
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir', '--console',
                    '--name', 'PluckPlayBackend', '--paths', str(PROJECT),
                    '--workpath', str(work / 'build'), '--specpath', str(work), '--distpath', str(work / 'dist'),
                    '--add-data', f'{PROJECT / "assets"};assets', '--add-data', f'{PROJECT / "demo.mp4"};.',
                    str(DESKTOP / 'runtime.py')], cwd=DESKTOP, env=env, check=True)
    return work / 'dist' / 'PluckPlayBackend'


def write_notices(folder):
    folder.mkdir()
    shutil.copy2(PROJECT / 'assets/fonts/source-sans-3/LICENSE.md', folder / 'Source-Sans-3.txt')
    shutil.copy2(DESKTOP / 'node_modules/@fontsource-variable/manrope/LICENSE', folder / 'Manrope.txt')
    for target, source in (('Python.txt', Path(sys.base_prefix) / 'LICENSE.txt'),
                           ('Tcl-Tk.txt', Path(sys.base_prefix) / 'tcl/tk8.6/license.terms')):
        if source.is_file():
            shutil.copy2(source, folder / target)
    for name in ('Pillow', 'PyInstaller'):
        distribution = metadata.distribution(name)
        for file in distribution.files or ():
            if file.name.upper().startswith(('LICENSE', 'COPYING')) and 'dist-info' in str(file):
                shutil.copy2(distribution.locate_file(file), folder / f'{name}-{file.name}.txt')
    origin = f'https://download.videolan.org/pub/videolan/vlc/{VLC_VERSION}'
    (folder / 'VLC-fonte.txt').write_text(
        f'VLC {VLC_VERSION} é distribuído sem modificações. Veja a licença em resources/backend/VLC/COPYING.txt.\n'
        f'O código-fonte correspondente está disponível na VideoLAN em\n{origin}/vlc-{VLC_VERSION}.tar.xz\n', encoding='utf-8')


def find_iscc():
    candidates = [
        Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'Inno Setup 6' / 'ISCC.exe',
        Path(r'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'),
        Path(r'C:\Program Files\Inno Setup 6\ISCC.exe'),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which('ISCC.exe') or shutil.which('iscc')
    return Path(found) if found else None


def make_installer(bundle, output, version, public_tag):
    iscc = find_iscc()
    if not iscc:
        raise FileNotFoundError('Inno Setup 6 (ISCC.exe) não encontrado para gerar o instalador.')
    iss = DESKTOP / 'installer.iss'
    icon = PROJECT / 'assets' / 'pluckplay.ico'
    base_name = f'PluckPlay-{version}{public_tag}-Windows-x64-Setup'
    setup_path = output / f'{base_name}.exe'
    subprocess.run([
        str(iscc),
        f'/DAppVersion={version}',
        f'/DSourceDir={bundle}',
        f'/DOutputDir={output}',
        f'/DOutputBase={base_name}',
        f'/DIconFile={icon}',
        str(iss),
    ], check=True)
    setup_path.with_suffix('.sha256').write_text(f'{sha256(setup_path)}  {setup_path.name}\n', encoding='ascii')
    return setup_path


def prune_locales(bundle, vlc_dir):
    """Keep only pt-BR and en-US locales in Electron and VLC to shrink the Windows package."""
    electron_locales = bundle / 'locales'
    if electron_locales.is_dir():
        keep_paks = {'pt-br.pak', 'en-us.pak'}
        for item in electron_locales.iterdir():
            if item.is_file() and item.name.lower() not in keep_paks:
                item.unlink()
    vlc_locales = vlc_dir / 'locale'
    if vlc_locales.is_dir():
        keep_dirs = {'pt_br', 'en_us'}
        for item in vlc_locales.iterdir():
            if item.is_dir() and item.name.lower() not in keep_dirs:
                shutil.rmtree(item)


def make_portable(work, output, vlc_archive, public=None, public_seed=None, paged_key=None, tmdb_key=None, installer=False, skip_zip=False):
    package = json.loads((DESKTOP / 'package.json').read_text(encoding='utf-8'))
    version = package['version']
    electron = DESKTOP / 'node_modules/electron/dist'
    if not (electron / 'electron.exe').is_file():
        raise ValueError('Execute npm ci na pasta desktop para preparar o Electron.')
    if sha256(vlc_archive) != VLC_ARCHIVE_SHA256:
        raise ValueError(f'O SHA-256 do ZIP oficial do VLC {VLC_VERSION} x64 não confere.')
    subprocess.run([shutil.which('npm.cmd') or 'npm.cmd', 'run', 'build'], cwd=DESKTOP, check=True)
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    edition = '-Publico' if public or paged_key else ''
    archive = output / f'PluckPlay-{version}{edition}-Windows-x64.zip'
    with tempfile.TemporaryDirectory(dir=work, prefix='portable-') as temp:
        stage = Path(temp)
        backend = build_backend(stage)
        bundle = stage / 'PluckPlay'
        shutil.copytree(electron, bundle, ignore=shutil.ignore_patterns('default_app.asar'))
        (bundle / 'electron.exe').rename(bundle / 'PluckPlay.exe')
        reporter = bundle / 'electron_wer.dll'
        if reporter.is_file():
            reporter.rename(bundle / 'PluckPlay_wer.dll')
        resources = bundle / 'resources'
        app = resources / 'app'
        app.mkdir()
        shutil.copytree(DESKTOP / 'dist', app / 'dist')
        shutil.copytree(DESKTOP / 'electron', app / 'electron')
        shutil.copy2(PROJECT / 'assets/pluckplay.ico', app / 'pluckplay.ico')
        (app / 'package.json').write_text(json.dumps({
            'name': package['name'], 'productName': 'PluckPlay', 'version': version, 'main': package['main'],
        }, indent=2), encoding='utf-8')
        if public:
            (app / 'catalog-publico.json').write_text(json.dumps({
                'catalogUrl': public.catalog_url, 'metadataUrl': public.metadata_url,
                'playbackOrigin': public.playback_origin,
                **({'publishableKey': public.publishable_key} if public.publishable_key else {}),
            }), encoding='utf-8')
            if public_seed:
                shutil.copy2(public_seed, app / 'catalogo.json.gz')
        if paged_key:
            (app / 'catalog-paged.json').write_text(json.dumps({'publishableKey': paged_key}), encoding='utf-8')
        if tmdb_key:
            (app / 'tmdb-proxy.json').write_text(json.dumps({'publishableKey': tmdb_key}), encoding='utf-8')
        shutil.move(backend, resources / 'backend')
        with ZipFile(vlc_archive) as source:
            source.extractall(stage / 'vlc')
        vlc = stage / 'vlc' / f'vlc-{VLC_VERSION}'
        if not all((vlc / name).exists() for name in ('libvlc.dll', 'libvlccore.dll', 'plugins', 'COPYING.txt')):
            raise ValueError('O ZIP oficial do VLC não contém o runtime esperado.')
        shutil.move(vlc, resources / 'backend' / 'VLC')
        prune_locales(bundle, resources / 'backend' / 'VLC')
        write_notices(bundle / 'Licencas')
        instructions = PORTABLE_README if not public and not paged_key else (
            'PluckPlay portátil para Windows x64\n\nExtraia o ZIP inteiro e abra PluckPlay.exe. '
            'O catálogo oficial é sincronizado na abertura.\n')
        (bundle / 'LEIA-ME.txt').write_text(instructions, encoding='utf-8')
        if not skip_zip:
            with tempfile.NamedTemporaryFile(dir=output, suffix='.tmp', delete=False) as temporary:
                pending = Path(temporary.name)
            try:
                with ZipFile(pending, 'w', compression=ZIP_DEFLATED, compresslevel=4, strict_timestamps=False) as zipped:
                    for file in sorted(bundle.rglob('*')):
                        if file.is_file():
                            zipped.write(file, file.relative_to(stage))
                pending.replace(archive)
            finally:
                pending.unlink(missing_ok=True)
            archive.with_suffix('.sha256').write_text(f'{sha256(archive)}  {archive.name}\n', encoding='ascii')
        setup_path = None
        if installer:
            setup_path = make_installer(bundle, output, version, edition)
            if not skip_zip:
                print(setup_path, flush=True)
    return setup_path if skip_zip else archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vlc', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--public-config', type=Path)
    parser.add_argument('--public-seed', type=Path)
    parser.add_argument('--paged-key-file', type=Path)
    parser.add_argument('--tmdb-key-file', type=Path)
    parser.add_argument('--installer', action='store_true')
    parser.add_argument('--skip-zip', action='store_true')
    args = parser.parse_args()
    if args.skip_zip and not args.installer:
        parser.error('--skip-zip requer --installer.')
    if sys.platform != 'win32' or platform.machine() != 'AMD64' or sys.maxsize < 2**32:
        parser.error('Compile no Windows com Python x64.')
    public = None
    paged_key = args.paged_key_file.read_text(encoding='ascii').strip() if args.paged_key_file else None
    tmdb_key = args.tmdb_key_file.read_text(encoding='ascii').strip() if args.tmdb_key_file else None
    for key_value in (paged_key, tmdb_key):
        if key_value and not re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]{15,100}', key_value):
            parser.error('Informe somente a chave publicável.')
    if args.paged_key_file and args.public_config:
        parser.error('Informe somente a chave publicável do catálogo paginado.')
    if args.public_seed and not args.public_config:
        parser.error('--public-seed requer --public-config.')
    if args.public_config:
        sys.path.insert(0, str(PROJECT))
        from public_profile import PublicProfile
        public = PublicProfile(args.public_config)
        if args.public_seed:
            import official_catalog
            with args.public_seed.open('rb') as stream:
                seed = stream.read(official_catalog.MAX_COMPRESSED + 1)
            if not official_catalog.decode(seed, public.stream_id):
                parser.error('O catálogo inicial está vazio.')
    print(make_portable(args.work.resolve(), args.out.resolve(), args.vlc.resolve(), public, args.public_seed, paged_key, tmdb_key, installer=args.installer, skip_zip=args.skip_zip), flush=True)


if __name__ == '__main__':
    main()
