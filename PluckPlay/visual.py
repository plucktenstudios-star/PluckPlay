import ctypes
import sys
import time
import tkinter as tk
from functools import lru_cache
from hashlib import blake2s
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageTk

from catalog import KINDS


BG = '#101013'
SIDE = '#141417'
PANEL = '#1a1a1f'
RAISED = '#232328'
BORDER = '#303036'
TEXT = '#f0efed'
MUTED = '#b6b5b9'
SUBTLE = '#9a999f'
ACCENT = '#e09287'
ERROR = '#ed9c9d'
KIND_ACCENTS = {'TV ao vivo': '#b78680', 'Filmes': '#b4a38d', 'Séries': '#a09daf'}
KIND_ICONS = {'TV ao vivo': 'live', 'Filmes': 'film', 'Séries': 'layers'}
ART_DIR = Path(__file__).resolve().parent / 'assets'
FONT_DIR = ART_DIR / 'fonts' / 'source-sans-3'


@lru_cache(maxsize=1)
def bundled_fonts():
    if sys.platform != 'win32':
        return False
    paths = [FONT_DIR / f'SourceSans3-{weight}.ttf' for weight in ('Regular', 'Semibold', 'Bold')]
    if not all(path.is_file() for path in paths):
        return False
    private_font = 0x10
    register = ctypes.windll.gdi32.AddFontResourceExW
    register.argtypes = (ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_void_p)
    register.restype = ctypes.c_int
    return all(register(str(path), private_font, None) > 0 for path in paths)


def font(size, bold=False):
    if bundled_fonts():
        return ('Source Sans 3 Semibold' if bold else 'Source Sans 3', size)
    return ('Segoe UI Semibold' if bold else 'Segoe UI', size)


def display_font(size):
    return (*font(size), 'bold')


def text_width(widget, text, size, bold=False):
    return int(widget.tk.call('font', 'measure', font(size, bold), text))


def rounded(canvas, x, y, right, bottom, radius, **options):
    path = (x + radius, y, x + radius, y, right - radius, y, right, y, right, y + radius,
            right, y + radius, right, bottom - radius, right, bottom, right - radius, bottom,
            right - radius, bottom, x + radius, bottom, x, bottom, x, bottom - radius,
            x, bottom - radius, x, y + radius, x, y)
    return canvas.create_polygon(path, smooth=True, splinesteps=16, **options)


def draw_icon(canvas, name, x, y, size, color, tag='icon'):
    def line(*points):
        coords = [value * size / 24 + (x if i % 2 == 0 else y) for i, value in enumerate(points)]
        canvas.create_line(*coords, fill=color, width=max(1.3, size / 12), capstyle='round', joinstyle='round', tags=tag)

    def oval(left, top, right, bottom, filled=False):
        canvas.create_oval(x + left * size/24, y + top * size/24, x + right * size/24,
                           y + bottom * size/24, outline=color, fill=color if filled else '', width=1.5, tags=tag)

    if name == 'play':
        canvas.create_polygon(x + size*.31, y + size*.13, x + size*.31, y + size*.87, x + size*.85,
                              y + size*.50, fill=color, tags=tag)
    elif name == 'pause':
        line(8, 4, 8, 20)
        line(16, 4, 16, 20)
    elif name == 'search':
        oval(3, 3, 16, 16)
        line(15, 15, 21, 21)
    elif name == 'brand':
        line(3, 4, 3, 20)
        line(7, 4, 20, 12, 7, 20, 7, 4)
    elif name == 'home':
        line(3, 11, 12, 3, 21, 11, 19, 11, 19, 21, 14, 21, 14, 15, 10, 15, 10, 21, 5, 21, 5, 11)
    elif name == 'film':
        line(3, 5, 21, 5, 21, 20, 3, 20, 3, 5, 3, 10, 21, 10)
        line(9, 5, 6, 10)
        line(16, 5, 13, 10)
    elif name == 'layers':
        line(3, 8, 12, 3, 21, 8, 12, 13, 3, 8)
        line(3, 12, 12, 17, 21, 12)
        line(3, 16, 12, 21, 21, 16)
    elif name == 'live':
        line(3, 6, 21, 6, 21, 18, 3, 18, 3, 6)
        line(8, 22, 16, 22)
        oval(10, 10, 14, 14, True)
    elif name == 'star':
        line(12, 2, 15, 9, 22, 9, 16.5, 14, 19, 21, 12, 17, 5, 21, 7.5, 14, 2, 9, 9, 9, 12, 2)
    elif name == 'history':
        oval(3, 3, 21, 21)
        line(12, 6, 12, 12, 16, 14)
    elif name == 'plus':
        line(5, 12, 19, 12)
        line(12, 5, 12, 19)
    elif name == 'right':
        line(9, 5, 16, 12, 9, 19)
    elif name == 'back':
        line(19, 12, 5, 12, 10, 7)
        line(5, 12, 10, 17)
    elif name == 'link':
        line(11, 7, 14, 4, 18, 4, 21, 7, 21, 10, 17, 14)
        line(7, 10, 3, 14, 3, 17, 6, 20, 10, 20, 13, 17)
        line(8, 16, 16, 8)
    elif name == 'settings':
        for first, last, center in ((4, 14, 8), (10, 20, 16)):
            line(first, 7 if center == 8 else 17, last, 7 if center == 8 else 17)
            y0 = 7 if center == 8 else 17
            line(center, y0-4, center, y0+4)
    elif name == 'expand':
        line(3, 8, 3, 3, 8, 3)
        line(16, 3, 21, 3, 21, 8)
        line(3, 16, 3, 21, 8, 21)
        line(16, 21, 21, 21, 21, 16)
    elif name == 'volume':
        line(3, 9, 7, 9, 12, 5, 12, 19, 7, 15, 3, 15, 3, 9)
        line(16, 8, 18, 12, 16, 16)
        line(19, 5, 22, 12, 19, 19)
    elif name == 'close':
        line(6, 6, 18, 18)
        line(18, 6, 6, 18)


def mix(first, second, amount):
    a = bytes.fromhex(first[1:])
    b = bytes.fromhex(second[1:])
    return '#' + bytes(round(x + (y - x) * amount) for x, y in zip(a, b)).hex()


class Startup(tk.Canvas):
    def __init__(self, parent):
        super().__init__(parent, bg=BG, bd=0, highlightthickness=0)
        self.started = time.monotonic()
        self.job = None
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.animate()

    def animate(self):
        self.delete('all')
        elapsed = time.monotonic() - self.started
        visible = min(1, elapsed / .34)
        ease = 1 - (1-visible)**3
        x, center = self.winfo_width()/2, self.winfo_height()/2
        y = center - 36 + (1-ease)*19
        for radius, color in ((74, '#222226'), (59, '#453435')):
            edge = radius * (.87 + ease*.13)
            self.create_oval(x-edge, y-edge, x+edge, y+edge, outline=mix(BG, color, ease))
        rounded(self, x-35, y-35, x+35, y+35, 20, fill=mix(BG, RAISED, ease), outline=BORDER)
        draw_icon(self, 'brand', x-18, y-19, 38, mix(BG, ACCENT, ease))
        self.create_text(x, center+58, text='PluckPlay', fill=mix(BG, TEXT, ease), font=display_font(31))
        self.create_text(x, center+98, text='Abrindo biblioteca', fill=mix(BG, MUTED, ease), font=font(11))
        rounded(self, x-72, center+128, x+72, center+131, 1, fill=BORDER)
        length = min(144, 54+elapsed*94)
        offset = (144-length)*min(1, elapsed/.95)
        rounded(self, x-72+offset, center+128, x-72+offset+length, center+131, 1, fill=ACCENT)
        self.job = self.after(17 if elapsed < .6 else 65, self.animate)

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job)
        super().destroy()


class Scrollbar(tk.Canvas):
    def __init__(self, parent, command):
        super().__init__(parent, bg=BG, width=10, bd=0, highlightthickness=0)
        self.command, self.first, self.last = command, 0.0, 1.0
        self.drag_offset = 0.0
        self.bind('<Configure>', self.paint)
        self.bind('<Button-1>', self.click)
        self.bind('<B1-Motion>', self.drag)

    def update_position(self, first, last):
        self.first, self.last = float(first), float(last)
        self.paint()

    def thumb(self):
        height = max(1, self.winfo_height()-4)
        size = min(height, max(23, round(height*(self.last-self.first))))
        top = min(round(height*self.first), height-size) + 2
        return top, top+size

    def paint(self, _=None):
        self.delete('all')
        if self.last-self.first < 1:
            top, bottom = self.thumb()
            rounded(self, 2, top, 8, bottom, 3, fill='#48474c')

    def click(self, event):
        top, bottom = self.thumb()
        self.drag_offset = event.y-top if top <= event.y <= bottom else (bottom-top)/2
        self.drag(event)

    def drag(self, event):
        if self.last-self.first < 1:
            self.command((event.y-self.drag_offset-2) / max(1, self.winfo_height()-4))


class Action(tk.Canvas):
    FOCUS_COLOR = ACCENT
    PALETTES = {
        'primary': ('#eceae7', '#ffffff', '#17171a'),
        'glass': ('#303035', '#3b3b41', TEXT),
        'secondary': (RAISED, '#303036', TEXT),
        'quiet': (None, RAISED, MUTED),
        'text': (None, RAISED, MUTED),
        'brand': (None, RAISED, TEXT),
        'selected': (RAISED, '#2c2c31', TEXT),
        'tab': (None, PANEL, MUTED),
        'tab-selected': (None, PANEL, TEXT),
    }

    def __init__(self, parent, text, command, *, icon='', variant='secondary', surface=None,
                 width=None, height=42, align='center'):
        super().__init__(parent, bg=surface or parent['bg'], highlightthickness=0, bd=0,
                         width=width or 1, height=height, cursor='hand2', takefocus=True)
        self.text, self.command, self.icon = text, command, icon
        self.variant, self.align = variant, align
        self.selected = False
        self.amount, self.target, self.animation = 0, 0, None
        self.configure(width=width or self.content_width() + 26)
        self.bind('<Configure>', self.paint)
        self.bind('<Enter>', lambda _: self.hover(True))
        self.bind('<Leave>', lambda _: self.hover(False))
        self.bind('<FocusIn>', self.paint)
        self.bind('<FocusOut>', self.paint)
        self.bind('<Button-1>', self.invoke)
        self.bind('<Return>', self.invoke)
        self.bind('<space>', self.invoke)

    def invoke(self, _=None):
        self.command()
        return 'break'

    def content_width(self):
        gap = 24 if self.icon and self.text else 18 if self.icon else 0
        return text_width(self, self.text, self.label_size, self.strong_text()) + gap

    @property
    def label_size(self):
        return 16 if self.variant == 'brand' else 11

    def strong_text(self):
        return self.variant in ('primary', 'glass', 'secondary', 'brand')

    def select(self, selected):
        self.selected = selected
        self.paint()

    def hover(self, on):
        self.target = float(on)
        if self.animation is None:
            self.animate()

    def animate(self):
        self.animation = None
        delta = self.target - self.amount
        self.amount += delta * 0.40 if abs(delta) > .025 else delta
        self.paint()
        if self.amount != self.target:
            self.animation = self.after(15, self.animate)

    def destroy(self):
        if self.animation is not None:
            self.after_cancel(self.animation)
        super().destroy()

    def paint(self, _=None):
        self.delete('all')
        width, height = self.winfo_width(), self.winfo_height()
        variant = ('tab-selected' if self.variant == 'tab' else 'selected') if self.selected else self.variant
        base, hover, color = self.PALETTES[variant]
        focus = self.focus_get() == self
        if base or self.amount > .025 or focus:
            radius = min(getattr(self, 'RADIUS', 7), max(2, (height - 2) // 2))
            rounded(self, 1, 1, width-1, height-1, radius, fill=mix(base or self['bg'], hover, self.amount),
                    outline=self.FOCUS_COLOR if focus else '')
        if variant == 'tab-selected':
            self.create_line(12, height-2, width-12, height-2, fill=self.FOCUS_COLOR, width=2, capstyle='round')
        elif variant == 'selected':
            self.create_line(2, 11, 2, height-11, fill=self.FOCUS_COLOR, width=2, capstyle='round')
        x = 12 if self.align == 'left' else max(8, (width-self.content_width()) / 2)
        if self.icon:
            icon_size = 20 if self.variant == 'brand' else 17
            draw_icon(self, self.icon, x, (height-icon_size)/2, icon_size, ACCENT if self.variant == 'brand' else color)
            x += 24
        if self.text:
            self.create_text(x, height/2, text=self.text, anchor='w', fill=color,
                             font=font(self.label_size, self.strong_text()))


@lru_cache(maxsize=4)
def art(name):
    if name == 'hero':
        with Image.open(ART_DIR / 'hero-urbano.png') as image:
            return image.convert('RGB')
    with Image.open(ART_DIR / 'categorias.png') as image:
        i = KINDS.index(name)
        return image.crop((i*image.width//3, 0, (i+1)*image.width//3, image.height)).convert('RGB')


def photo(source, width, height, surface, *, radius=13, shade='bottom', centering=(.5, .5)):
    width, height = max(1, width), max(1, height)
    image = ImageOps.fit(source.convert('RGB'), (width, height), method=Image.Resampling.BILINEAR, centering=centering)
    gradient = None
    if shade in ('side', 'hero'):
        gradient = Image.new('L', (width, 1))
        gradient.putdata([round(249 * (1 - x / width) ** 1.62) for x in range(width)])
        gradient = gradient.resize((width, height))
    if shade in ('bottom', 'hero'):
        bottom = Image.new('L', (1, height))
        strength, power = (190, 3.4) if shade == 'hero' else (220, 1.7)
        bottom.putdata([round(strength * (y / height) ** power) for y in range(height)])
        bottom = bottom.resize((width, height))
        gradient = ImageChops.screen(gradient, bottom) if gradient else bottom
    if shade == 'hero':
        image = Image.blend(image, ImageOps.grayscale(image).convert('RGB'), .12)
    if gradient:
        image = Image.composite(Image.new('RGB', (width, height), surface), image, gradient)
    mask = Image.new('L', (width, height))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width-1, height-1), radius, fill=255)
    return ImageTk.PhotoImage(Image.composite(image, Image.new('RGB', (width, height), surface), mask))


class Tile(tk.Canvas):
    metadata_height = 48
    title_size = 11
    subtitle_size = 10

    def __init__(self, parent, title, subtitle, kind, command, *, category=False, favorite=False,
                 toggle=None, progress=0, badge='', portrait=False, quick_play=None, wide=False):
        super().__init__(parent, bg=parent['bg'], height=139 if category else (290 if portrait else 187 if wide else 174),
                         width=100, highlightthickness=0, bd=0, cursor='hand2', takefocus=True)
        self.title, self.subtitle, self.kind, self.command = title, subtitle, kind, command
        self.category, self.favorite, self.toggle, self.progress = category, favorite, toggle, progress
        self.portrait = portrait
        self.quick_play = quick_play
        if badge and badge.casefold() != subtitle.casefold():
            self.subtitle = ' · '.join(filter(None, (badge, subtitle)))
        names = [word for word in title.split() if word[0].isalnum()]
        self.initials = ''.join(word[0].upper() for word in names[:2])[:3]
        self.variation = blake2s(title.encode(), digest_size=2).digest()
        self.hovering, self.zoom, self.job = False, 0.0, None
        self.logo, self.rendered, self.image_key = None, None, None
        self.bind('<Configure>', self.paint)
        self.bind('<Enter>', lambda _: self.hover(True))
        self.bind('<Leave>', lambda _: self.hover(False))
        self.bind('<FocusIn>', self.paint)
        self.bind('<FocusOut>', self.paint)
        self.bind('<Button-1>', self.click)
        self.bind('<Return>', lambda _: self.command())
        self.bind('<space>', lambda _: self.command())
        self.bind('<F>', self.toggle_key)
        self.bind('<f>', self.toggle_key)

    def toggle_key(self, _=None):
        if self.toggle:
            self.toggle()
        return 'break'

    def click(self, event):
        if self.toggle and event.x > self.winfo_width()-45 and event.y < 44:
            self.toggle()
        elif (self.quick_play and self.zoom > .03 and abs(event.x - self.winfo_width()/2) < 24
              and abs(event.y - (self.winfo_height()-self.metadata_height)/2) < 24):
            self.quick_play()
        else:
            self.command()

    def set_logo(self, image):
        self.logo = image
        self.paint()

    def hover(self, on):
        self.hovering = on
        if not self.job:
            self.animate()

    def animate(self):
        self.job = None
        target = float(self.hovering)
        delta = target-self.zoom
        self.zoom += delta * .36 if abs(delta) > .025 else delta
        self.paint()
        if self.zoom != target:
            self.job = self.after(15, self.animate)

    def destroy(self):
        if self.job:
            self.after_cancel(self.job)
        self.toggle = None
        self.quick_play = None
        super().destroy()

    def paint(self, _=None):
        self.delete('all')
        width, height = self.winfo_width(), self.winfo_height()
        if width < 20:
            return
        accent, icon = KIND_ACCENTS.get(self.kind, ACCENT), KIND_ICONS.get(self.kind, 'film')
        art_height = height if self.category else height-self.metadata_height
        key = (width, art_height, id(self.logo))
        if self.image_key != key:
            source = art(self.kind if self.kind in KINDS else 'Filmes')
            if self.logo:
                if self.kind == 'TV ao vivo' or self.logo.getchannel('A').getextrema()[0] < 245:
                    background = Image.new('RGBA', (width, art_height), RAISED)
                    logo = ImageOps.contain(self.logo, (max(1, int(width*.72)), max(1, int(art_height*.77))))
                    background.alpha_composite(logo, ((width-logo.width)//2, (art_height-logo.height)//2))
                    source = background.convert('RGB')
                else:
                    original = self.logo.convert('RGB')
                    source = ImageOps.fit(original, (width, art_height), centering=(.5, .33))
                    if not self.portrait and original.width < original.height:
                        source = Image.blend(source.filter(ImageFilter.GaussianBlur(18)),
                                             Image.new('RGB', source.size, BG), .46)
                        poster = ImageOps.contain(original, (width, art_height))
                        source.paste(poster, ((width-poster.width)//2, (art_height-poster.height)//2))
            elif not self.category:
                colors = ('#343039', '#242d39', '#3c3034', '#3c382d', '#243537', '#352d38')
                source = Image.blend(source, Image.new('RGB', source.size, colors[self.variation[0] % len(colors)]), .77)
            self.rendered = photo(source, width, art_height, self['bg'], radius=8,
                                  shade='bottom' if self.category else '',
                                  centering=(.5, .60 if self.category else .27+self.variation[1]/550))
            self.image_key = key
        self.create_image(0, 0, image=self.rendered, anchor='nw')
        focused = self.focus_get() == self
        if focused or self.zoom > .03:
            outline = ACCENT if focused else mix(BORDER, '#b9b5b7', self.zoom*.72)
            rounded(self, 1, 1, width-2, art_height-1, 8, fill='', outline=outline)
        if self.category:
            rounded(self, 13, 13, 48, 48, 8, fill=PANEL)
            draw_icon(self, icon, 21, 21, 19, accent)
            shift = self.zoom*4
            self.create_text(15, height-45-shift, text=self.title, anchor='w', font=font(15, True), fill=TEXT)
            self.create_text(16, height-22-shift, text=self.subtitle, anchor='w', font=font(9), fill=MUTED)
            draw_icon(self, 'right', width-34+self.zoom*4, height-32, 16, TEXT)
            return
        if self.zoom > .03 or focused:
            center_x, center_y = width/2, art_height/2
            radius = 15 + 6*self.zoom
            self.create_oval(center_x-radius, center_y-radius, center_x+radius, center_y+radius,
                             fill=mix('#403f42', '#e9e7e4', self.zoom), outline='')
            draw_icon(self, 'play', center_x-10, center_y-10, 20, BG)
        elif not self.logo:
            self.create_text(width/2, art_height/2, text=self.initials, font=font(24, True), fill='#c3bfc1')
        if self.toggle and (self.favorite or focused or self.zoom > .03):
            rounded(self, width-37, 7, width-7, 37, 15, fill=PANEL)
            draw_icon(self, 'star', width-30, 14, 16, ACCENT if self.favorite else TEXT)
        if self.progress:
            end = 6 + (width-12) * self.progress
            self.create_line(6, art_height-6, width-6, art_height-6, fill=BORDER, width=3, capstyle='round')
            self.create_line(6, art_height-6, end, art_height-6, fill=ACCENT, width=3, capstyle='round')
        self.create_text(2, height-31, text=self.fit(self.title, width-4, self.title_size, True),
                         anchor='w', font=font(self.title_size, True), fill=TEXT)
        self.create_text(2, height-12, text=self.fit(self.subtitle, width-4, self.subtitle_size),
                         anchor='w', font=font(self.subtitle_size), fill=MUTED)

    def fit(self, text, limit, size, bold=False):
        def measure(value):
            return text_width(self, value, size, bold)
        if measure(text) <= limit:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            middle = (lo+hi+1)//2
            if measure(text[:middle] + '…') <= limit:
                lo = middle
            else:
                hi = middle-1
        return text[:lo].rstrip() + '…'
