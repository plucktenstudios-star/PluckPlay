"""Build the self-contained PluckPlay ZIP for Windows x64."""
import argparse
import hashlib
import json
import os
import platform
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


def write_notices(folder, version):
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
    release = f'https://github.com/plucktenstudios-star/PluckPlay/releases/download/v{version}'
    (folder / 'VLC-fonte.txt').write_text(
        f'VLC {VLC_VERSION} é distribuído sem modificações. Veja a licença em resources/backend/VLC/COPYING.txt.\n'
        f'O código-fonte correspondente está disponível em\n{release}/vlc-{VLC_VERSION}.tar.xz\n'
        f'e na VideoLAN em\n{origin}/vlc-{VLC_VERSION}.tar.xz\n', encoding='utf-8')


def make_portable(work, output, vlc_archive):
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
    archive = output / f'PluckPlay-{version}-Windows-x64.zip'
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
        shutil.move(backend, resources / 'backend')
        with ZipFile(vlc_archive) as source:
            source.extractall(stage / 'vlc')
        vlc = stage / 'vlc' / f'vlc-{VLC_VERSION}'
        if not all((vlc / name).exists() for name in ('libvlc.dll', 'libvlccore.dll', 'plugins', 'COPYING.txt')):
            raise ValueError('O ZIP oficial do VLC não contém o runtime esperado.')
        shutil.move(vlc, resources / 'backend' / 'VLC')
        write_notices(bundle / 'Licencas', version)
        (bundle / 'LEIA-ME.txt').write_text(PORTABLE_README, encoding='utf-8')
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
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vlc', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != 'win32' or platform.machine() != 'AMD64' or sys.maxsize < 2**32:
        parser.error('Compile no Windows com Python x64.')
    print(make_portable(args.work.resolve(), args.out.resolve(), args.vlc.resolve()), flush=True)


if __name__ == '__main__':
    main()
