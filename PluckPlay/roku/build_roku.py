"""Empacota o canal PluckPlay para Roku OS (Modo Desenvolvedor / .zip)."""
import argparse
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw, ImageFont


ROKU = Path(__file__).resolve().parent
PROJECT = ROKU.parent


def make_images(images_dir: Path):
    images_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(PROJECT / 'assets/pluckplay.ico') as src:
        base_icon = src.convert('RGBA')

    for name, size in (('icon_hd.png', (290, 218)), ('icon_sd.png', (214, 144))):
        canvas = Image.new('RGB', size, '#13111c')
        icon_size = int(min(size) * 0.55)
        icon = base_icon.resize((icon_size, icon_size), Image.Resampling.LANCZOS)
        canvas.paste(icon, ((size[0] - icon_size) // 2, (size[1] - icon_size) // 2), icon)
        canvas.save(images_dir / name, 'PNG')

    font_path = PROJECT / 'assets/fonts/source-sans-3/SourceSans3-Bold.ttf'
    for name, size in (('splash_fhd.png', (1920, 1080)), ('splash_hd.png', (1280, 720))):
        canvas = Image.new('RGB', size, '#09090b')
        icon_size = size[1] // 6
        icon = base_icon.resize((icon_size, icon_size), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(canvas)
        font = ImageFont.truetype(str(font_path), size[1] // 14)
        cx, cy = size[0] // 2, size[1] // 2 - icon_size // 2
        canvas.paste(icon, (cx - icon_size // 2, cy - icon_size // 2), icon)
        draw.text((cx, cy + icon_size // 2 + size[1] // 18), 'PluckPlay', font=font, fill='#f5f2fa', anchor='mt')
        canvas.save(images_dir / name, 'PNG')


def build(out_path: Path, key_file: Path | None = None):
    version = json.loads((PROJECT / 'desktop/package.json').read_text(encoding='utf-8'))['version']
    match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', version)
    if not match:
        raise ValueError(f'Versão inválida no package.json: {version}')
    key = key_file.read_text(encoding='ascii').strip() if key_file else ''
    if key and not re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]{15,100}', key):
        raise ValueError('Chave publicável inválida.')

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='pluckplay-roku-') as tmp:
        stage = Path(tmp)
        shutil.copy2(ROKU / 'manifest', stage / 'manifest')
        manifest_text = (stage / 'manifest').read_text(encoding='utf-8')
        manifest_text = re.sub(r'^major_version=.*$', f'major_version={match[1]}', manifest_text, flags=re.M)
        manifest_text = re.sub(r'^minor_version=.*$', f'minor_version={match[2]}', manifest_text, flags=re.M)
        manifest_text = re.sub(r'^build_version=.*$', f'build_version={match[3]}', manifest_text, flags=re.M)
        (stage / 'manifest').write_text(manifest_text, encoding='utf-8')

        shutil.copytree(ROKU / 'source', stage / 'source')
        shutil.copytree(ROKU / 'components', stage / 'components')
        cfg = stage / 'source/config.brs'
        cfg.write_text(cfg.read_text(encoding='utf-8').replace('__PLUCKPLAY_SUPABASE_KEY__', key), encoding='utf-8')
        make_images(stage / 'images')

        with ZipFile(out_path, 'w', compression=ZIP_DEFLATED) as zf:
            for file in sorted(stage.rglob('*')):
                if file.is_file():
                    zf.write(file, file.relative_to(stage).as_posix())
    return out_path


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--key-file', type=Path)
    args = parser.parse_args()
    print(build(args.out.resolve(), args.key_file), flush=True)
