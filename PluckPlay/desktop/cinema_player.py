"""Presentation for the VLC window opened from the desktop catalog."""
import ctypes as ct
import re
import sys
import time
import tkinter as tk
from functools import partial
from tkinter import ttk

from classification import normalize
from film_versions import FilmIndex, version_labels
from pluckplay import App, time_label
from service import metadata, series_name
from tmdb import split_editions
from visual import Action, draw_icon, font, photo, rounded


BLACK = '#07070b'
GLASS = '#0e0d14'
ACTIVE = '#b897ff'
ACCENT_FILL = '#8851f0'
INK = '#f5f2fa'
MUTED = '#a69fb5'
EDGE = '#2a2438'


class Control(Action):
    RADIUS = 18
    FOCUS_COLOR = '#b897ff'
    PALETTES = {**Action.PALETTES, 'primary': ('#8851f0', '#9d6dff', '#ffffff'),
                'glass': ('#1c1828', '#2a243b', INK), 'secondary': ('#191524', '#282238', INK),
                'quiet': (None, '#242030', '#d8d2e6'), 'selected': ('#332652', '#473670', INK),
                'tab': (None, '#242030', MUTED), 'tab-selected': ('#332652', '#473670', INK)}

    def __init__(self, parent, text, command, *, icon='', variant='secondary', surface=None,
                 width=None, height=34, align='center'):
        super().__init__(parent, text, command, icon=icon, variant=variant, surface=surface,
                         width=width, height=height, align=align)

    @property
    def label_size(self):
        return 10

    def strong_text(self):
        return self.variant == 'primary'


class Scrubber(tk.Canvas):
    def __init__(self, parent, changed):
        super().__init__(parent, bg=parent['bg'], height=22, bd=0, highlightthickness=0, takefocus=True)
        self.level, self.enabled, self.changed = 0, False, changed
        self.bind('<Configure>', self.paint)
        self.bind('<Button-1>', self.point)
        self.bind('<B1-Motion>', self.point)
        self.bind('<ButtonRelease-1>', self.commit)
        self.bind('<Left>', lambda _: self.step(-15))
        self.bind('<Right>', lambda _: self.step(15))
        self.bind('<FocusIn>', self.paint)
        self.bind('<FocusOut>', self.paint)

    def configure(self, **options):
        if 'state' in options:
            self.enabled = options.pop('state') == 'normal'
        super().configure(**options)

    def set(self, value):
        self.level = min(1000, max(0, value))
        self.paint()

    def get(self):
        return self.level

    def paint(self, _=None):
        self.delete('all')
        width = max(16, self.winfo_width())
        x = 7 + (width - 14) * self.level / 1000
        self.create_line(7, 11, width - 7, 11, fill='#4b405b', width=4, capstyle='round')
        if self.level:
            self.create_line(7, 11, x, 11, fill=ACTIVE, width=4, capstyle='round')
        if self.enabled:
            self.create_oval(x - 5, 6, x + 5, 16, fill=INK, outline=ACTIVE if self.focus_get() == self else '')

    def point(self, event):
        if self.enabled:
            self.set(round(1000 * (event.x - 7) / max(1, self.winfo_width() - 14)))

    def commit(self, event):
        self.point(event)
        if self.enabled:
            self.changed()

    def step(self, delta):
        if self.enabled:
            self.set(self.level + delta)
            self.changed()
        return 'break'


def text(parent, value='', size=12, *, strong=False, muted=False):
    return tk.Label(parent, text=value, bg=parent['bg'], fg=MUTED if muted else INK,
                    font=font(size, strong), anchor='w', justify='left')


def style_surface(widget, opacity):
    if sys.platform != 'win32':
        return
    user = ct.windll.user32
    graphics = ct.windll.gdi32
    create = graphics.CreateRoundRectRgn
    create.restype = ct.c_void_p
    get_style, set_style = user.GetWindowLongPtrW, user.SetWindowLongPtrW
    get_style.restype = set_style.restype = ct.c_ssize_t
    layered = False

    def resize(event):
        nonlocal layered
        if event.width < 20 or event.height < 20:
            return
        window = ct.c_void_p(widget.winfo_id())
        region = create(0, 0, event.width + 1, event.height + 1, 32, 32)
        if region and not user.SetWindowRgn(window, ct.c_void_p(region), 1):
            graphics.DeleteObject(ct.c_void_p(region))
        if not layered:
            old_style = get_style(window, -20)
            set_style(window, -20, ct.c_ssize_t(old_style | 0x80000))
            if not user.SetLayeredWindowAttributes(window, 0, opacity, 2):
                set_style(window, -20, ct.c_ssize_t(old_style))
            layered = True

    widget.bind('<Configure>', resize, add='+')


class CinemaPlayer(App):
    def build_player(self):
        self.player_view = tk.Frame(self.root, bg=BLACK)
        self.video = tk.Frame(self.player_view, bg='#000000')
        self.video.place(relwidth=1, relheight=1)
        self.header = tk.Frame(self.player_view, bg=GLASS, padx=14, pady=9)
        Control(self.header, 'Voltar', self.leave_player, icon='back', variant='glass', width=92).pack(side='left')
        headline = tk.Frame(self.header, bg=GLASS)
        headline.pack(side='left', fill='x', expand=True, padx=(16, 8))
        self.play_title = text(headline, size=13, strong=False)
        self.play_title.pack(fill='x')
        self.context = text(headline, size=9, muted=True)
        self.context.pack(fill='x')
        Control(self.header, 'Configurações', self.settings, icon='settings', variant='quiet').pack(side='right', padx=(6, 0))
        Control(self.header, 'Informações', self.toggle_panel, icon='layers', variant='glass').pack(side='right')

        self.footer = tk.Frame(self.player_view, bg=GLASS, padx=14, pady=8)
        seekrow = tk.Frame(self.footer, bg=GLASS)
        seekrow.pack(fill='x')
        self.timeline = Scrubber(seekrow, lambda: self.drag_end(None))
        self.timeline.bind('<Button-1>', self.drag_start, add='+')
        self.timeline.pack(side='left', fill='x', expand=True)
        self.timeline_text = text(seekrow, '00:00', 9, muted=True)
        self.timeline_text.pack(side='right', padx=(10, 3))
        controls = tk.Frame(self.footer, bg=GLASS)
        controls.pack(fill='x', pady=(5, 0))
        self.pause_button = Control(controls, 'Pausar', self.pause, icon='pause', variant='primary', width=114)
        self.pause_button.pack(side='left', padx=(0, 6))
        for label, offset in (('−10 s', -10_000), ('+10 s', 10_000)):
            Control(controls, label, partial(self.skip, offset), variant='glass', width=54).pack(side='left', padx=(0, 4))
        self.play_status = text(controls, size=9, muted=True)
        self.play_status.pack(side='left', padx=(10, 0))
        Control(controls, '', self.toggle_fullscreen, icon='expand', variant='glass', width=36).pack(side='right', padx=(6, 0))
        for label, action in (('Qualidade', self.quality), ('Legendas', partial(self.track_menu, 'subtitle')),
                              ('Áudio', partial(self.track_menu, 'audio'))):
            button = Control(controls, label, lambda: None, variant='quiet')
            button.command = partial(action, button)
            button.pack(side='right')
        self.volume_slider = tk.Scale(controls, from_=0, to=100, length=82, command=self.adjust_volume,
                                     orient='horizontal', showvalue=False, sliderlength=11, width=6,
                                     highlightthickness=0, bd=0, bg=ACTIVE, activebackground=INK, troughcolor=EDGE)
        self.volume_slider.set(self.volume)
        self.volume_slider.pack(side='right', padx=(0, 5))
        Control(controls, '', self.mute, icon='volume', variant='quiet', width=33).pack(side='right')
        self.last_volume = self.volume or 70

        self.video_hint = tk.Frame(self.player_view, bg=GLASS, padx=22, pady=16)
        self.video_message = text(self.video_hint, size=10, muted=True)
        self.video_message.pack(fill='x')
        self.pause_title = text(self.video_hint, size=16, strong=False)
        self.pause_title.configure(wraplength=360)
        self.pause_title.pack(fill='x', pady=(4, 10))
        self.pause_action = Control(self.video_hint, 'Continuar', self.pause, icon='play', variant='primary', width=132)

        self.panel = tk.Frame(self.player_view, bg=GLASS)
        self.panel_tabs = tk.Frame(self.panel, bg=GLASS)
        self.panel_tabs.pack(fill='x', padx=11, pady=(10, 4))
        view = tk.Canvas(self.panel, bg=GLASS, highlightthickness=0)
        style = ttk.Style(self.root)
        style.configure('Cinema.Vertical.TScrollbar', background='#433454', troughcolor=GLASS,
                        bordercolor=GLASS, darkcolor=GLASS, lightcolor=GLASS, arrowsize=9, arrowcolor=MUTED)
        scroll = ttk.Scrollbar(self.panel, command=view.yview, style='Cinema.Vertical.TScrollbar')
        scroll.pack(side='right', fill='y')
        view.pack(fill='both', expand=True, padx=(11, 0), pady=(0, 11))
        view.configure(yscrollcommand=scroll.set)
        self.panel_body = tk.Frame(view, bg=GLASS)
        body = view.create_window(0, 0, anchor='nw', window=self.panel_body)
        view.bind('<Configure>', lambda event: view.itemconfigure(body, width=event.width))
        self.panel_body.bind('<Configure>', lambda _: view.configure(scrollregion=view.bbox('all')))
        self.panel_view = view
        for surface, opacity in ((self.header, 224), (self.footer, 228), (self.panel, 236), (self.video_hint, 232)):
            style_surface(surface, opacity)
        self.tab = None
        self.chrome = False
        self.show_at = 0.0
        self.pointer = None
        self.film_index = FilmIndex(self.conn)
        self.root.after(120, self.pointer_tick)
        self.root.bind('<KeyPress>', lambda _: self.show_chrome() if self.current else None, add='+')
        self.root.bind('<Double-Button-1>', lambda event: self.toggle_fullscreen() if event.widget is self.video else None)

    def start_item(self, item, resume=True):
        super().start_item(item, resume)
        title, season, episode = series_name(item['name'])
        if item.get('kind') == 'Filmes':
            title = metadata(item).get('title') if 'tmdb_details' in item else ''
            title = title or split_editions(item['name'])[0]
        context = f'Temporada {season} · Episódio {episode}' if season else ' · '.join(version_labels(item['name']))
        self.play_title.configure(text=title[:100])
        self.pause_title.configure(text=title[:85])
        self.context.configure(text=context or item.get('kind', ''))
        self.show_chrome()
        if self.tab:
            self.show_panel(self.tab)

    def set_play_status(self, message, show_hint=False):
        self.play_status.configure(text=message if self.state in (1, 2, 7) else '')
        if not (show_hint or self.state == 4):
            self.video_hint.place_forget()
            return
        self.video_message.configure(text=message)
        if self.state in (4, 6, 7):
            self.pause_action.text = {4: 'Continuar', 6: 'Reproduzir', 7: 'Tentar novamente'}[self.state]
            self.pause_action.configure(width=self.pause_action.content_width() + 24)
            self.pause_action.pack(anchor='w')
        else:
            self.pause_action.pack_forget()
        self.video_hint.place(relx=.41 if self.tab else .5, rely=.49, anchor='center')
        self.video_hint.lift()

    def show_chrome(self):
        self.show_at = time.monotonic()
        if not self.chrome:
            self.header.place(x=19, y=17, relwidth=1, width=-38)
            self.footer.place(x=19, rely=1, y=-17, relwidth=1, width=-38, anchor='sw')
            self.header.lift()
            self.footer.lift()
            self.video.configure(cursor='')
            self.chrome = True

    def pointer_tick(self):
        if self.closing:
            return
        point = self.player_view.winfo_pointerxy()
        if self.current:
            if point != self.pointer or self.state != 3 or self.tab or self.dragging:
                self.show_chrome()
            elif self.chrome and time.monotonic() - self.show_at > 3.2:
                self.header.place_forget()
                self.footer.place_forget()
                self.video.configure(cursor='none')
                self.chrome = False
        self.pointer = point
        self.root.after(120, self.pointer_tick)

    def mute(self):
        if self.volume:
            self.last_volume = self.volume
            self.volume_slider.set(0)
        else:
            self.volume_slider.set(self.last_volume)

    def popup(self, button, entries, current=None):
        previous = getattr(self, '_popup_menu', None)
        if previous is not None:
            try:
                previous.destroy()
            except tk.TclError:
                pass
        menu = tk.Menu(self.root, tearoff=False, bg=GLASS, fg=INK, activebackground=EDGE, activeforeground=INK,
                       bd=0, font=font(11))
        self._popup_menu = menu
        for key, label, action in entries:
            menu.add_command(label=('✓  ' if key == current else '     ') + label, command=action,
                             state='normal' if action else 'disabled')
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() - (100 if button.master is not self.header else -41))
        finally:
            menu.grab_release()

    def settings(self):
        self.popup(self.header, [(None, 'Tela cheia', self.toggle_fullscreen), (None, 'Informações', self.toggle_panel)], False)

    def track_menu(self, category, button):
        selected, tracks = self.player.tracks.get(category, (None, ()))
        tracks = [(key, name) for key, name in tracks if key >= 0 or category == 'subtitle']
        entries = [(key, ('Desativadas' if key < 0 else name or f'Faixa {key}'), partial(self.player.send, 'track', category, key))
                   for key, name in tracks]
        self.popup(button, entries or [(None, 'Nenhuma faixa disponível', None)], selected)

    def quality(self, button):
        item = self.current or {}
        variants = []
        if item.get('id') and item['kind'] == 'Filmes' and (group := self.film_index.group(item['id'])):
            variants = self.film_index.editions(group['id'])
        entries = [(row['id'], ' · '.join(version_labels(row['name'])) or 'Padrão', partial(self.switch, row))
                   for row in variants]
        self.popup(button, entries or [(None, 'Qualidade original', None)], item.get('id'))

    def switch(self, row):
        if not self.current or row['id'] != self.current.get('id'):
            self.start_item(dict(row, position=self.position))

    def toggle_panel(self):
        if self.tab:
            self.tab = None
            self.panel.place_forget()
            self.images.hide('detail')
            if self.state == 4:
                self.set_play_status('Em pausa')
        elif self.current:
            self.show_panel('Episódios' if self.current.get('kind') == 'Séries' else 'Detalhes')

    def show_panel(self, tab):
        item = self.current
        if not item:
            return
        self.tab = tab
        self.images.hide('detail')
        for widget in (*self.panel_tabs.winfo_children(), *self.panel_body.winfo_children()):
            widget.destroy()
        tabs = ['Episódios', 'Detalhes', 'Relacionados'] if item.get('kind') == 'Séries' else ['Detalhes', 'Relacionados']
        for title in tabs:
            button = Control(self.panel_tabs, title, partial(self.show_panel, title), variant='tab', height=35)
            button.select(tab == title)
            button.pack(side='left', padx=(0, 2))
        self.panel.place(relx=1, x=-19, y=93, width=318, relheight=1, height=-208, anchor='ne')
        self.panel.lift()
        if self.state == 4:
            self.set_play_status('Em pausa')
        self.panel_view.yview_moveto(0)
        if tab == 'Detalhes':
            data = metadata(item) if 'tmdb_details' in item else {}
            heading = text(self.panel_body, self.play_title['text'], 16, strong=True)
            heading.configure(wraplength=274)
            heading.pack(fill='x', pady=(8, 7))
            body = text(self.panel_body, data.get('overview') or item.get('grp', ''), 12, muted=True)
            body.configure(wraplength=274)
            body.pack(fill='x', pady=8)
            return
        rows = self.episode_rows(item) if tab == 'Episódios' else list(self.conn.execute('''SELECT * FROM media
            WHERE id<>? AND kind=? AND grp=? AND (personal=1 OR official=1) ORDER BY added DESC,id DESC LIMIT 15''',
            (item.get('id', 0), item['kind'], item.get('grp', ''))))
        for index, row in enumerate(rows):
            self.panel_row(row, row['id'] == item.get('id'), tab == 'Episódios', index)
        if not rows:
            text(self.panel_body, 'Nenhum título disponível.', 11, muted=True).pack(anchor='w', pady=11)

    def episode_rows(self, item):
        title, season, _ = series_name(item['name'])
        candidates = self.conn.execute('''SELECT * FROM media WHERE kind='Séries' AND
            substr(name,1,length(?))=? COLLATE NOCASE AND (personal=1 OR official=1) ORDER BY id''', (title, title))
        rows = []
        for row in candidates:
            other, number, episode = series_name(row['name'])
            if number == season and normalize(other) == normalize(title):
                rows.append((episode, row))
        return [row for _, row in sorted(rows, key=lambda entry: entry[0])]

    def panel_row(self, row, current, episode, index):
        shell = tk.Frame(self.panel_body, bg='#2e2143' if current else '#211a2a', padx=6, pady=6)
        shell.pack(fill='x', pady=3)
        marker = tk.Canvas(shell, bg=shell['bg'], width=56, height=37, highlightthickness=0)
        rounded(marker, 1, 1, 55, 36, 6, fill='#3c2a58', outline='')
        draw_icon(marker, 'play' if current else 'film', 21, 10, 16, '#d7baff')
        marker.pack(side='left', padx=(0, 9))
        if index < 12 and (source := metadata(row).get('backdrop') or row['tmdb_poster'] or row['official_poster'] or row['logo']):
            def thumbnail(image):
                if image and marker.winfo_exists():
                    marker.thumbnail = photo(image, 56, 37, shell['bg'], radius=6, shade=None)
                    marker.create_image(0, 0, image=marker.thumbnail, anchor='nw')
            self.images.request('detail', source, 'small', index, thumbnail)
        copy = tk.Frame(shell, bg=shell['bg'])
        copy.pack(fill='x', expand=True)
        _, _, number = series_name(row['name'])
        suffix = re.split(r'E\d{1,4}\b', row['name'], maxsplit=1, flags=re.I)[-1].strip(' -|:·') if episode else ''
        title = f'Episódio {number}' + (f' · {suffix}' if suffix else '') if episode and number else row['name']
        action = partial(self.start_item, dict(row)) if not current else self.pause
        button = Control(copy, title[:29], action, variant='quiet', align='left', width=205, height=27)
        button.pack(fill='x')
        status = ['Reproduzindo'] if current else []
        if row['duration']:
            status.append(time_label(row['duration']))
        if status:
            text(copy, ' · '.join(status), 9, muted=True).pack(anchor='w', padx=12)
        if row['duration'] and 0 < row['position'] < row['duration']:
            bar = tk.Frame(copy, bg=EDGE, height=3)
            bar.pack(fill='x', padx=12, pady=(4, 1))
            tk.Frame(bar, bg=ACTIVE).place(relwidth=row['position'] / row['duration'], relheight=1)
        marker.bind('<Button-1>', lambda _: action())
