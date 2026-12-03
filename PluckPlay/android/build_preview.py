"""Build a signed offline Android test APK from the desktop demonstration."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw, ImageFont


ANDROID = Path(__file__).resolve().parent
PROJECT = ANDROID.parent


def run(*arguments):
    subprocess.run([str(argument) for argument in arguments], check=True)


def build(tools, work, output, catalog_key='', tmdb_proxy_key=''):
    version = json.loads((PROJECT / 'desktop/package.json').read_text(encoding='utf-8'))['version']
    preview = re.fullmatch(r'\d+\.\d+\.\d+-preview\.([1-9]\d{0,5})', version)
    semver = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', version)
    if preview:
        version_code = preview[1]
        expected_name = f'PluckPlay-Android-Preview-{preview[1]}.apk'
    elif semver:
        version_code = str(int(semver[1]) * 10_000 + int(semver[2]) * 100 + int(semver[3]))
        expected_name = f'PluckPlay-Android-{version}.apk'
    else:
        raise ValueError('Versão inválida no package.json.')
    if output.name != expected_name:
        raise ValueError(f'Use {expected_name} no nome do APK.')
    for key_value in (catalog_key, tmdb_proxy_key):
        if key_value and not re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]{15,100}', key_value):
            raise ValueError('A configuração do catálogo aceita somente a chave publicável.')
    tools = tools.resolve()
    jdk, = (tools / 'jdk').glob('jdk-*')
    java = jdk / 'bin/java.exe'
    bin_path = tools / 'build-tools/android-15'
    platform = tools / 'platform/android-35/android.jar'
    dist = PROJECT / 'desktop/dist'
    if not (dist / 'index.html').is_file():
        raise ValueError('Compile a interface em desktop antes de gerar o APK.')
    work.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    key = work / 'android-preview.keystore'
    if not key.is_file():
        run(jdk / 'bin/keytool.exe', '-genkeypair', '-alias', 'pluckplay-preview', '-keystore', key,
            '-storepass', 'android', '-keypass', 'android', '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
            '-dname', 'CN=PluckPlay Preview')
    with TemporaryDirectory(prefix='android-preview-', dir=work) as temporary:
        stage = Path(temporary)
        resources, assets = stage / 'res', stage / 'assets'
        shutil.copytree(ANDROID / 'res', resources)
        (resources / 'values/catalog_config.xml').write_text(
            '<resources><string name="pluckplay_catalog_key">' + catalog_key + '</string>'
            '<string name="pluckplay_tmdb_proxy_key">' + tmdb_proxy_key + '</string></resources>',
            encoding='utf-8')
        shutil.copytree(dist, assets / 'site', ignore=shutil.ignore_patterns('demo.mp4'))
        (assets / 'licenses').mkdir()
        shutil.copy2(PROJECT / 'desktop/node_modules/@fontsource-variable/manrope/LICENSE', assets / 'licenses/Manrope.txt')
        (resources / 'raw').mkdir()
        shutil.copy2(PROJECT / 'demo.mp4', resources / 'raw/demo.mp4')
        drawables = resources / 'drawable-nodpi'
        drawables.mkdir()
        with Image.open(PROJECT / 'assets/pluckplay.ico') as source:
            icon = source.convert('RGBA').resize((128, 128), Image.Resampling.LANCZOS)
        icon.save(drawables / 'icon.png')
        banner = Image.new('RGB', (320, 180), '#15101e')
        banner.paste(icon.resize((58, 58)), (33, 60), icon.resize((58, 58)))
        font = ImageFont.truetype(str(PROJECT / 'assets/fonts/source-sans-3/SourceSans3-Bold.ttf'), 32)
        ImageDraw.Draw(banner).text((106, 62), 'PluckPlay', font=font, fill='#f0e7ff')
        banner.save(drawables / 'banner.png')
        compiled = stage / 'resources.zip'
        run(bin_path / 'aapt2.exe', 'compile', '--dir', resources, '-o', compiled)
        generated, classes, dex = (stage / name for name in ('generated', 'classes', 'dex'))
        for folder in (generated, classes, dex):
            folder.mkdir()
        unsigned = stage / 'unsigned.apk'
        run(bin_path / 'aapt2.exe', 'link', '-I', platform, '--manifest', ANDROID / 'AndroidManifest.xml',
            '--min-sdk-version', '26', '--target-sdk-version', '35', '--version-code', version_code,
            '--version-name', version, '--java', generated, '-A', assets, '-o', unsigned, compiled)
        java_api = f'{platform};{bin_path / "core-lambda-stubs.jar"}'
        run(jdk / 'bin/javac.exe', '-encoding', 'UTF-8', '-source', '8', '-target', '8', '-bootclasspath', java_api,
            '-d', classes, *(ANDROID / 'src').rglob('*.java'), *generated.rglob('*.java'))
        run(java, '-cp', bin_path / 'lib/d8.jar', 'com.android.tools.r8.D8', '--min-api', '26',
            '--lib', platform, '--output', dex, *classes.rglob('*.class'))
        with ZipFile(unsigned, 'a', compression=ZIP_DEFLATED) as archive:
            for source in dex.glob('classes*.dex'):
                archive.write(source, source.name)
        aligned = stage / 'aligned.apk'
        run(bin_path / 'zipalign.exe', '-f', '4', unsigned, aligned)
        signer = bin_path / 'lib/apksigner.jar'
        run(java, '-jar', signer, 'sign', '--ks', key, '--ks-pass', 'pass:android', '--key-pass', 'pass:android',
            '--ks-key-alias', 'pluckplay-preview', '--out', output, aligned)
        run(java, '-jar', signer, 'verify', '--verbose', output)
        run(bin_path / 'zipalign.exe', '-c', '4', output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--catalog-key-file', type=Path)
    parser.add_argument('--tmdb-key-file', type=Path)
    args = parser.parse_args()
    public_key = args.catalog_key_file.read_text(encoding='ascii').strip() if args.catalog_key_file else ''
    tmdb_key = args.tmdb_key_file.read_text(encoding='ascii').strip() if args.tmdb_key_file else ''
    build(args.tools, args.work.resolve(), args.out.resolve(), public_key, tmdb_key)
