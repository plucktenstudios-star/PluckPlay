import ctypes
import logging
import os
import queue
import sqlite3
import sys
import threading
import time
import tkinter as tk
import webbrowser
from contextlib import closing
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import ImageTk, Image

import catalog
import media_details
import official_catalog
import tmdb
from detail_view import DetailView
from library_art import LibraryArt
from player import Playback, locate_vlc
from updater import ReleaseInfo, Updater
from visual import (ACCENT, BG, BORDER, ERROR, MUTED, PANEL, RAISED, SIDE, SUBTLE, TEXT,
                    Action, Scrollbar, Startup, Tile, art, bundled_fonts, display_font, draw_icon, font, photo, rounded)


ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'PluckPlay'
NAVIGATION = {'Início': 'home', 'TV ao vivo': 'live', 'Filmes': 'film', 'Séries': 'layers',
              'Favoritos': 'star', 'Histórico': 'history'}


def native_appearance(window):
    if sys.platform != 'win32':
        return
    try:
        window.update_idletasks()
        get_parent = ctypes.windll.user32.GetParent
        get_parent.argtypes = (ctypes.c_void_p,)
        get_parent.restype = ctypes.c_void_p
        parent = get_parent(window.winfo_id())
        enabled = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(parent), 20, ctypes.byref(enabled), 4)
    except (OSError, AttributeError):
        pass


def time_label(milliseconds):
    seconds = max(0, milliseconds // 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f'{hours}:{minutes:02}:{seconds:02}' if hours else f'{minutes:02}:{seconds:02}'


def count_label(count, singular='item', plural='itens'):
    return f'{count:,}'.replace(',', '.') + ' ' + (singular if count == 1 else plural)


def label(parent, text, size=10, bold=False, color=TEXT, **options):
    return tk.Label(parent, text=text, font=font(size, bold), fg=color, bg=parent['bg'],
                    anchor='w', justify='left', **options)


def configure_window(root):
    root.title('PluckPlay')
    root.configure(bg=BG)
    width = max(960, min(1280, root.winfo_screenwidth() - 90))
    height = max(640, min(830, root.winfo_screenheight() - 100))
    root.geometry(f'{width}x{height}+{max(0, (root.winfo_screenwidth()-width)//2)}'
                  f'+{max(0, (root.winfo_screenheight()-height)//2-18)}')
    root.minsize(960, 620)
    with Image.open(ROOT / 'assets' / 'pluckplay.ico') as icon:
        root.window_icon = ImageTk.PhotoImage(icon)
    root.iconphoto(True, root.window_icon)
    native_appearance(root)


class App:
    def __init__(self, root, db=None, *, initialized=False):
        self.root = root
        self.db = db or DATA / 'catalog.db'
        if not initialized:
            configure_window(root)
            catalog.initialize(self.db)
        self.conn = catalog.connect(self.db)
        self.events = queue.Queue()
        self.volume = self.get_volume()
        self.vlc_path = catalog.preference(self.conn, 'vlc')
        self.player = Playback(self.events, self.volume)
        self.images = LibraryArt(self, ROOT)
        self.section, self.group, self.genre, self.studio = 'Início', '', '', ''
        self.scope = 'all'
        self.detail = None
        self.detail_pending = set()
        self.syncing_official = False
        self.bundled_catalog = ROOT / official_catalog.BUNDLED_PLAYLIST
        self.allow_admin = '--admin' in sys.argv
        self.page = 0
        self.search_job = self.resize_job = None
        self.columns = 3
        self.grids = []
        self.home_rail = None
        self.importing = self.closing = self.fullscreen = False
        self.tmdb_stop = None
        self.updater = None
        try:
            self.release = ReleaseInfo.load(ROOT)
        except (OSError, TypeError, ValueError):
            logging.exception('Configuração de atualização inválida')
            self.release = ReleaseInfo()
        self.modal = None
        self.token, self.current = 0, None
        self.state, self.position, self.duration = 0, 0, 0
        self.pausable = self.seekable = self.dragging = self.watched = False
        self.progress_position, self.progress_duration, self.saved_at = 0, 0, 0.0
        self.configure_styles()
        self.build_library()
        self.build_player()
        self.refresh()
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind('<Control-f>', self.focus_search)
        root.bind('<Control-o>', lambda _: self.choose_file())
        root.bind('<Escape>', self.escape)
        root.bind('<F11>', lambda _: self.toggle_fullscreen() if self.current else None)
        root.bind('<Key-space>', self.keyboard_pause)
        root.bind('<Left>', lambda event: self.keyboard_skip(event, -10_000))
        root.bind('<Right>', lambda event: self.keyboard_skip(event, 10_000))
        root.bind('<MouseWheel>', self.wheel)
        root.after(70, self.poll)
        root.after(500, self.check_catalog_periodically)
        if self.release.feed:
            root.after(350, self.start_updater)
        if self.allow_admin:
            root.after(750, self.admin_catalog)

    def start_updater(self):
        if self.closing or self.updater:
            return
        try:
            self.updater = Updater(ROOT, self.release,
                                   lambda: not self.importing and not self.closing,
                                   lambda: self.events.put(('update_shutdown',)))
        except (OSError, AttributeError, ValueError):
            logging.exception('Falha ao iniciar o atualizador')

    def check_for_updates(self):
        if self.updater is None and self.release.feed:
            self.start_updater()
        if self.updater:
            self.updater.check()
        elif self.release.feed:
            messagebox.showerror('Atualizações', 'Não foi possível iniciar o atualizador.', parent=self.root)
        else:
            messagebox.showinfo('Atualizações', 'Use o instalador do PluckPlay para receber atualizações no app.',
                                parent=self.root)

    def configure_styles(self):
        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure('TCombobox', fieldbackground=PANEL, background=RAISED,
                        foreground=TEXT, selectbackground=PANEL, selectforeground=TEXT,
                        bordercolor=BORDER, arrowcolor=MUTED, darkcolor=PANEL, lightcolor=PANEL,
                        padding=(8, 6), font=font(9))
        style.map('TCombobox', fieldbackground=[('readonly', PANEL)],
                  foreground=[('readonly', TEXT)], background=[('active', RAISED)],
                  selectbackground=[('readonly', PANEL)], selectforeground=[('readonly', TEXT)])
        for option, value in (('background', PANEL), ('foreground', TEXT),
                              ('selectBackground', ACCENT), ('selectForeground', TEXT)):
            self.root.option_add(f'*TCombobox*Listbox.{option}', value)

    def get_volume(self):
        try:
            return max(0, min(100, int(catalog.preference(self.conn, 'volume', '75'))))
        except ValueError:
            return 75

    def build_library(self):
        self.library = tk.Frame(self.root, bg=BG)
        self.library.pack(fill='both', expand=True)
        side = tk.Frame(self.library, bg=SIDE, width=181)
        side.pack(side='left', fill='y')
        side.pack_propagate(False)
        brand = Action(side, 'PluckPlay', partial(self.navigate, 'Início'), variant='brand',
                       icon='brand', width=153, height=40, align='left')
        brand.pack(anchor='w', padx=13, pady=(15, 27))
        self.nav = {}
        for name, icon in NAVIGATION.items():
            if name == 'Favoritos':
                tk.Frame(side, bg=BORDER, height=1).pack(fill='x', padx=22, pady=(16, 13))
            action = Action(side, name, partial(self.navigate, name), icon=icon, variant='quiet', height=40, align='left')
            action.pack(fill='x', padx=11, pady=(0, 3))
            self.nav[name] = action
        Action(side, 'Configurações', self.settings, icon='settings', variant='quiet',
               align='left').pack(side='bottom', fill='x', padx=11, pady=(4, 16))
        Action(side, 'Abrir transmissão', self.stream_dialog, icon='link', variant='quiet',
               align='left').pack(side='bottom', fill='x', padx=11, pady=(2, 0))
        tk.Frame(side, bg=BORDER, height=1).pack(side='bottom', fill='x', padx=17, pady=(0, 11))
        main = tk.Frame(self.library, bg=BG)
        main.pack(side='left', fill='both', expand=True)
        top = tk.Frame(main, bg=BG, height=65)
        top.pack(fill='x', padx=(27, 29))
        top.pack_propagate(False)
        self.heading = label(top, 'Início', 19, True)
        self.heading.pack(side='left')
        self.heading_count = label(top, '', 9, color=MUTED)
        self.heading_count.pack(side='left', padx=(13, 0), pady=(4, 0))
        Action(top, 'Adicionar playlist', self.import_dialog, icon='plus',
               variant='secondary', height=37).pack(side='right', pady=12)
        search_shell = tk.Canvas(top, width=231, height=37, bg=BG, bd=0, highlightthickness=0)
        search_shell.pack(side='right', padx=10, pady=12)
        search_edge = rounded(search_shell, 1, 1, 230, 36, 7, fill=PANEL, outline=BORDER)
        draw_icon(search_shell, 'search', 11, 11, 15, MUTED)
        self.search_term = tk.StringVar()
        self.search = tk.Entry(search_shell, textvariable=self.search_term, bg=PANEL,
                               insertbackground=TEXT, fg=TEXT, bd=0, font=font(11), width=22)
        search_shell.create_window(36, 18, window=self.search, width=184, anchor='w')
        self.placeholder = True
        self.search.insert(0, 'Buscar no catálogo')
        self.search.configure(fg=SUBTLE)
        self.search.bind('<FocusIn>', self.search_enter)
        self.search.bind('<FocusOut>', self.search_leave)
        self.search.bind('<FocusIn>', lambda _: search_shell.itemconfigure(search_edge, outline=SUBTLE), add='+')
        self.search.bind('<FocusOut>', lambda _: search_shell.itemconfigure(search_edge, outline=BORDER), add='+')
        self.search_term.trace_add('write', self.search_changed)
        search_shell.bind('<Button-1>', lambda _: self.search.focus_set())
        sources = tk.Frame(main, bg=BG)
        sources.pack(fill='x', padx=(27, 29), pady=(0, 8))
        self.sources = {}
        for key, name in (('all', 'Tudo'), ('official', 'Catálogo oficial'), ('personal', 'Minhas playlists')):
            button = Action(sources, name, partial(self.select_scope, key), variant='tab', height=32)
            button.pack(side='left', padx=(0, 4))
            self.sources[key] = button
        Action(sources, 'Sincronizar catálogo', partial(self.sync_official, True), icon='history',
               variant='text', height=32).pack(side='right')
        self.status = label(main, '', 9, color=MUTED)
        content = tk.Frame(main, bg=BG)
        content.pack(fill='both', expand=True)
        self.scroll = tk.Canvas(content, bg=BG, highlightthickness=0, bd=0)
        scrollbar = Scrollbar(content, self.scroll.yview_moveto)
        scrollbar.pack(side='right', fill='y', padx=(0, 4))
        self.scroll.pack(side='left', fill='both', expand=True)
        def scrolled(first, last):
            scrollbar.update_position(first, last)
            self.images.schedule()

        self.scroll.configure(yscrollcommand=scrolled)
        self.body = tk.Frame(self.scroll, bg=BG)
        self.body_window = self.scroll.create_window(27, 0, window=self.body, anchor='nw')
        self.body.bind('<Configure>', lambda _: self.scroll.configure(scrollregion=self.scroll.bbox('all')))
        self.scroll.bind('<Configure>', self.resize)

    def set_status(self, message):
        self.status.configure(text=message)
        self.status.pack(side='bottom', fill='x', padx=(27, 31), pady=(4, 8), before=self.scroll.master)

    def resize(self, event):
        self.scroll.itemconfigure(self.body_window, width=max(1, event.width-43))
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
        self.resize_job = self.root.after(55, self.layout_grids)

    def layout_grids(self):
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
            self.resize_job = None
        width = self.body.winfo_width()
        if self.home_rail:
            if width >= 820:
                self.home_rail.grid()
            else:
                self.home_rail.grid_remove()
        self.columns = 4 if width >= 1020 else 3
        for frame, tiles, featured in self.grids:
            columns = {'shelf': 3, 'poster': max(4, min(6, width // 192))}.get(featured, self.columns)
            for index in range(6):
                frame.grid_columnconfigure(index, weight=int(index < columns), uniform='tiles' if index < columns else '')
            for index, tile in enumerate(tiles):
                tile.grid(row=index//columns, column=index%columns, sticky='ew',
                          padx=(0, 13 if index%columns < columns-1 else 0), pady=(0, 13))
        self.images.schedule()

    def wheel(self, event):
        if not self.current and not self.modal:
            surface = self.detail.scroll if self.detail else self.scroll
            if surface.yview() != (0.0, 1.0):
                surface.yview_scroll(-int(event.delta/120)*3, 'units')

    def term(self):
        return '' if self.placeholder else self.search_term.get().strip()

    def search_enter(self, _):
        self.search.configure(fg=TEXT)
        if self.placeholder:
            self.search.delete(0, 'end')
            self.placeholder = False

    def search_leave(self, _):
        if not self.search_term.get():
            self.placeholder = True
            self.search.insert(0, 'Buscar no catálogo')
            self.search.configure(fg=SUBTLE)

    def focus_search(self, _=None):
        if not self.current and not self.modal and not self.detail:
            self.search.focus_set()
        return 'break'

    def search_changed(self, *_):
        if self.placeholder:
            return
        if self.search_job:
            self.root.after_cancel(self.search_job)
        self.search_job = self.root.after(170, self.apply_search)

    def apply_search(self):
        self.search_job = None
        self.page = 0
        self.group = ''
        self.refresh()

    def navigate(self, section):
        self.section, self.page = section, 0
        self.group = self.genre = self.studio = ''
        if not self.placeholder:
            self.search_term.set('')
            if self.search_job:
                self.root.after_cancel(self.search_job)
                self.search_job = None
        self.root.focus_set()
        self.refresh()

    def select_scope(self, scope):
        self.scope, self.page, self.group, self.genre, self.studio = scope, 0, '', '', ''
        self.refresh()

    def check_catalog_periodically(self):
        if not self.closing:
            self.sync_official()
            self.root.after(30 * 60 * 1000, self.check_catalog_periodically)

    def sync_official(self, manual=False):
        if self.closing or self.syncing_official:
            return
        self.syncing_official = True
        bundled = self.bundled_catalog.is_file()
        initial_import = bundled and not catalog.preference(self.conn, 'official_revision').startswith('m3u:')
        if bundled and (manual or initial_import):
            self.set_status('Preparando a playlist integrada…')
        elif manual:
            self.set_status('Verificando o catálogo oficial…')

        def worker():
            try:
                if bundled:
                    total = official_catalog.sync(self.db, bundled=self.bundled_catalog)
                else:
                    total = official_catalog.sync(self.db, ROOT / official_catalog.SNAPSHOT)
                self.events.put(('official_done', total, manual))
            except (OSError, ValueError, sqlite3.Error, EOFError):
                self.events.put(('official_error', manual or bundled))

        threading.Thread(target=worker, daemon=True, name='PluckPlay catálogo').start()

    def refresh(self, keep_scroll=False):
        if self.current or self.detail:
            return
        fraction = self.scroll.yview()[0] if keep_scroll else 0
        self.images.reset_library()
        for child in self.body.winfo_children():
            child.destroy()
        self.home_rail = None
        self.grids.clear()
        for name, button in self.nav.items():
            button.select(name == self.section)
        for key, button in self.sources.items():
            button.select(key == self.scope)
        term = self.term()
        self.heading.configure(text='Resultados da busca' if self.section == 'Início' and term else self.section)
        self.heading_count.configure(text='')
        if self.section == 'Início' and not term:
            self.home()
        else:
            self.browse(term)
        self.layout_grids()
        self.root.update_idletasks()
        self.scroll.yview_moveto(fraction)
        self.images.schedule()

    def home(self):
        categories = catalog.counts(self.conn, self.scope)
        featured = None
        if self.scope != 'personal':
            featured = self.conn.execute("""SELECT * FROM media WHERE official=1 AND kind IN ('Filmes','Séries')
                    AND official_details<>'' ORDER BY id LIMIT 1""").fetchone()
        total = sum(categories.values())
        self.hero(self.body, total, dict(featured) if featured else None)

        watched = catalog.recent(self.conn, watched=True, limit=3, scope=self.scope)
        films = catalog.recent(self.conn, limit=3, scope=self.scope, kind='Filmes', covered=True)
        if len(films) < 3:
            recent = catalog.recent(self.conn, limit=3, scope=self.scope, kind='Filmes')
            films = list({row['id']: row for row in [*films, *recent]}.values())[:3]
        series = {}
        for row in catalog.recent(self.conn, limit=240, scope=self.scope, kind='Séries'):
            name = media_details.identity(row['name'], row['kind'])[1].casefold()
            series.setdefault(name, row)
            if len(series) == 3:
                break

        columns = tk.Frame(self.body, bg=BG)
        columns.pack(fill='x')
        columns.columnconfigure(0, weight=1, minsize=430)
        main = tk.Frame(columns, bg=BG)
        main.grid(row=0, column=0, sticky='nsew')
        for title, section, rows in (('Continue assistindo', 'Histórico', watched),
                                     ('Filmes em destaque', 'Filmes', films),
                                     ('Séries adicionadas', 'Séries', list(series.values())),
                                     ('Canais ao vivo', 'TV ao vivo',
                                      catalog.recent(self.conn, limit=3, scope=self.scope, kind='TV ao vivo'))):
            if rows:
                self.section_header(title, parent=main, section=section)
                self.grid(rows, parent=main, shelf=True)
        favorites = catalog.shortlist(self.conn, self.scope, limit=3)
        if favorites:
            self.home_rail = tk.Frame(columns, bg=BG)
            self.home_rail.columnconfigure(0, minsize=210)
            self.home_rail.grid(row=0, column=1, sticky='new', padx=(23, 0))
            self.build_home_rail(self.home_rail, favorites)
        if not total and self.scope != 'official' and (self.scope == 'personal' or not self.bundled_catalog.is_file()):
            Action(main, 'Importar por URL', self.url_import, icon='link').pack(anchor='w', pady=(14, 18))

    def build_home_rail(self, parent, favorites):
        parent.grid_columnconfigure(0, weight=1)
        content = tk.Frame(parent, bg=BG)
        content.grid(row=0, column=0, sticky='ew')
        self.section_header('Favoritos', parent=content, section='Favoritos')
        for item in favorites:
            row = dict(item)
            is_channel = row['kind'] == 'TV ao vivo'
            command = self.start_item if is_channel else self.open_detail
            tile = Tile(content, row['name'], row['kind'], row['kind'], partial(command, row), wide=True,
                        quick_play=partial(self.start_item, row) if not is_channel else None)
            tile.pack(fill='x', pady=(0, 8))
            self.images.add_tile(tile, row)

    def hero(self, parent, count, featured=None):
        canvas = tk.Canvas(parent, bg=BG, height=326, highlightthickness=0, bd=0)
        canvas.pack(fill='x', pady=(2, 2))
        try:
            info = media_details.decode(featured['official_details']) if featured else {}
        except ValueError:
            info = {}
        featured = featured if info.get('backdrop') else None
        title = (info.get('title') or featured['name'])[:72] if featured else 'O que vamos\nassistir hoje?'
        description = (f'{count_label(count)} na sua biblioteca.' if count else
                       'Adicione uma playlist M3U para começar a assistir.')
        eyebrow = 'Em destaque' if featured else 'Sua biblioteca'
        primary_name, primary_action, icon = ('Explorar filmes', partial(self.navigate, 'Filmes'), 'film') if count else (
            'Importar arquivo', self.choose_file, 'plus')
        secondary_name, secondary_action = ('Explorar séries', partial(self.navigate, 'Séries')) if count else (
            'Ver demonstração', self.demo)
        if featured:
            primary_name, primary_action, icon = 'Reproduzir', partial(self.start_item, featured), 'play'
            secondary_name, secondary_action = 'Ver detalhes', partial(self.open_detail, featured)
            description = info.get('overview') or featured['grp']
            if len(description) > 122:
                description = description[:122].rsplit(' ', 1)[0] + '…'
        elif not count and self.scope != 'personal' and self.bundled_catalog.is_file():
            title = 'Playlist integrada'
            description = 'Os filmes e as séries aparecem assim que o preparo inicial terminar.'
            primary_name, primary_action, icon = 'Ver demonstração', self.demo, 'play'
            secondary_name, secondary_action = 'Adicionar playlist', self.import_dialog
        elif self.scope == 'official' and not count:
            title, description = 'Catálogo oficial', 'Os títulos aparecem aqui quando o administrador publicar a biblioteca.'
            primary_name, primary_action, icon = 'Sincronizar', partial(self.sync_official, True), 'history'
            eyebrow = ''
        primary = Action(canvas, primary_name, primary_action, icon=icon, variant='primary', surface=BG)
        secondary = Action(canvas, secondary_name, secondary_action, icon='right', variant='glass', surface=BG)
        canvas.create_window(35, 277, window=primary, anchor='w')
        canvas.create_window(45 + primary.winfo_reqwidth(), 277, window=secondary, anchor='w')
        background = canvas.create_image(0, 0, anchor='nw')
        canvas.tag_lower(background)
        canvas.create_text(36, 44, text=eyebrow, fill=MUTED, anchor='w', font=font(11))
        headline = canvas.create_text(32, 62, text=title, fill=TEXT, font=display_font(33 if featured else 39),
                                      width=464, anchor='nw')
        subtitle = canvas.create_text(36, 185, text=description, width=424, fill=MUTED, font=font(12), anchor='nw')

        def paint(_=None):
            width = canvas.winfo_width()
            if width < 100:
                return
            canvas.hero_image = photo(getattr(canvas, 'backdrop', None) or art('hero'), width,
                                      canvas.winfo_height(), BG, radius=11, shade='hero', centering=(.82, .51))
            canvas.itemconfigure(background, image=canvas.hero_image)
            canvas.itemconfigure(headline, text=title, width=min(530, width - 102))
            words = title.split()
            while featured and canvas.bbox(headline)[3] > 185 and len(words) > 1:
                words.pop()
                canvas.itemconfigure(headline, text=' '.join(words) + '…')
            canvas.coords(subtitle, 36, canvas.bbox(headline)[3] + 10)

        canvas.bind('<Configure>', paint)
        if featured:
            def set_background(image):
                if canvas.winfo_exists() and image:
                    canvas.backdrop = image.convert('RGB')
                    paint()

            self.load_detail_art(None, info['backdrop'], set_background, 'banner')

    def section_header(self, title, info='', *, parent=None, section=None):
        row = tk.Frame(parent or self.body, bg=BG)
        row.pack(fill='x', pady=(14, 7))
        label(row, title, 17, True).pack(side='left')
        if section:
            Action(row, 'Ver todos', partial(self.navigate, section),
                   variant='text', height=31).pack(side='right')
        elif info:
            label(row, info, 9, color=MUTED).pack(side='right', pady=(4, 0))

    def browse(self, term):
        rows, total, self.page, groups = catalog.query(
            self.conn, self.section, term, self.group, self.page, self.genre, self.studio, self.scope)
        self.heading_count.configure(text=count_label(total))
        if groups or self.section == 'Filmes':
            filters = tk.Frame(self.body, bg=BG)
            filters.pack(fill='x', pady=(4, 16))
            if groups:
                self.filter_box(filters, 'Categoria da playlist', 'group', 'Todas as categorias', groups)
            if self.section == 'Filmes':
                options = catalog.film_filters(self.conn, self.scope)
                self.filter_box(filters, 'Gênero', 'genre', 'Todos os gêneros', options['genre'])
                self.filter_box(filters, 'Coleção ou estúdio', 'studio', 'Todas as coleções', options['studio'])
                searching = self.tmdb_stop is not None
                if self.scope != 'official':
                    Action(filters, 'Cancelar busca' if searching else 'Buscar capas', self.find_covers,
                           icon='close' if searching else 'search').pack(side='right', anchor='s')
        if rows:
            self.grid(rows)
            if total > catalog.PAGE_SIZE:
                bar = tk.Frame(self.body, bg=BG)
                bar.pack(fill='x', pady=(1, 15))
                if self.page > 0:
                    Action(bar, 'Anterior', partial(self.change_page, -1), icon='back').pack(side='left')
                if (self.page+1)*catalog.PAGE_SIZE < total:
                    Action(bar, 'Próxima', partial(self.change_page, 1), icon='right').pack(side='right')
                pages = (total + catalog.PAGE_SIZE - 1) // catalog.PAGE_SIZE
                label(bar, f'Página {self.page+1} de {pages}', color=MUTED).pack(pady=10)
            return
        panel = tk.Frame(self.body, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        panel.pack(fill='x', pady=(1, 16))
        filtered = term or self.group or self.genre or self.studio
        if filtered:
            text, detail = 'Nenhum resultado', 'Experimente outro termo ou limpe os filtros.'
            action, command = 'Limpar filtros', partial(self.navigate, self.section)
        elif self.section == 'Favoritos':
            text, detail = 'Sua lista de favoritos está vazia', 'Use a estrela em qualquer capa para guardar um título.'
            action, command = 'Voltar para Início', partial(self.navigate, 'Início')
        elif self.section == 'Histórico':
            text, detail = 'Seu histórico está vazio', 'Os títulos aparecem aqui depois que a reprodução começa.'
            action, command = 'Ver demonstração', self.demo
        elif self.scope == 'official':
            text, detail = 'Nenhum título oficial aqui', 'O administrador pode publicar novos títulos para esta seção.'
            action, command = 'Sincronizar catálogo', partial(self.sync_official, True)
        else:
            text, detail = 'Nenhum conteúdo nesta categoria', 'Adicione uma playlist com títulos para esta seção.'
            action, command = 'Adicionar playlist', self.import_dialog
        label(panel, text, 16, True).pack(anchor='w', padx=24, pady=(23, 4))
        label(panel, detail, 10, color=MUTED).pack(anchor='w', padx=24)
        Action(panel, action, command, variant='primary').pack(anchor='w', padx=24, pady=(17, 23))

    def filter_box(self, parent, title, attribute, empty, values):
        frame = tk.Frame(parent, bg=BG)
        frame.pack(side='left', padx=(0, 12))
        label(frame, title, 8, True, MUTED).pack(fill='x', pady=(0, 4))
        selected = getattr(self, attribute)
        box = ttk.Combobox(frame, state='readonly', width=19)
        box.pack(fill='x')
        options = [empty, *values]
        if selected and selected not in values:
            options.append(selected)
        box.configure(values=options)
        box.current(options.index(selected) if selected else 0)

        def changed(_):
            setattr(self, attribute, box.get() if box.current() > 0 else '')
            self.page = 0
            self.root.focus_set()
            self.refresh()

        box.bind('<<ComboboxSelected>>', changed)

    def grid(self, rows, *, parent=None, shelf=False):
        frame = tk.Frame(parent or self.body, bg=BG)
        frame.pack(fill='x')
        tiles = []
        portrait = not shelf and self.section in ('Filmes', 'Séries')
        tags = catalog.tags_by_media(self.conn, [row['id'] for row in rows if row['kind'] == 'Filmes'])
        for record in rows:
            row = dict(record)
            progress = min(1, row['position']/row['duration']) if row['duration'] else 0
            facets = tags.get(row['id'], {})
            studios = facets.get('studio', [])
            genres = facets.get('genre', [])
            badge = next((name for name in (self.studio, 'Marvel', 'DC', 'Pixar') if name in studios), '')
            badge = badge or next(iter(studios or genres), '')
            is_title = row['kind'] in ('Filmes', 'Séries')
            action = partial(self.open_detail if is_title else self.start_item, row)
            tile = Tile(frame, row['name'], row['grp'], row['kind'], action,
                        favorite=bool(row['favorite']), progress=progress, badge=badge, portrait=portrait, wide=shelf,
                        quick_play=partial(self.start_item, row) if is_title else None)
            tile.toggle = partial(self.toggle_favorite, row['id'], tile)
            tiles.append(tile)
            self.images.add_tile(tile, row)
        self.grids.append((frame, tiles, 'shelf' if shelf else ('poster' if portrait else 'standard')))

    def change_page(self, delta):
        self.page += delta
        self.refresh()

    def toggle_favorite(self, item_id, tile):
        tile.favorite = catalog.favorite(self.conn, item_id)
        self.set_status('Adicionado aos favoritos.' if tile.favorite else 'Removido dos favoritos.')
        if self.section == 'Favoritos' or (self.section == 'Início' and not self.term()):
            self.refresh(keep_scroll=True)
        else:
            tile.paint()

    def open_detail(self, item):
        if self.current or self.detail:
            return
        item = self.conn.execute('SELECT * FROM media WHERE id=?', (item['id'],)).fetchone()
        if item is None:
            return
        item = dict(item)
        try:
            info = media_details.decode(item['official_details'] or item['tmdb_details'])
        except ValueError:
            info = {}
        self.images.hide('tiles', 'lookups', 'hero')
        self.library.pack_forget()
        self.detail = DetailView(self, item, info)
        self.detail.pack(fill='both', expand=True)
        if not info and item['personal'] and not item['official']:
            self.fetch_details(self.detail)

    def fetch_details(self, view, explicit=False):
        item = view.item
        item_id = item['id']
        if item_id in self.detail_pending:
            return
        try:
            credential = tmdb.saved_credential(self.conn)
        except tmdb.TmdbError as error:
            view.render(notice=str(error))
            return
        if not credential:
            if explicit:
                self.tmdb_settings()
            return
        self.detail_pending.add(item_id)
        view.render(notice='Buscando detalhes no TMDB…')

        def worker():
            data, message = {}, ''
            try:
                data = media_details.fetch(tmdb.Client(credential, threading.Event()), item['name'], item['kind'])
                if data:
                    with closing(catalog.connect(self.db)) as connection:
                        catalog.set_details(connection, item_id, item['name'], media_details.encode(data), data.get('poster', ''))
                else:
                    message = 'Nenhuma correspondência segura encontrada no TMDB.'
            except tmdb.TmdbError as error:
                message = str(error)
            except (sqlite3.Error, OSError, ValueError):
                message = 'Não foi possível guardar os dados. Tente novamente.'
            self.events.put(('detail_finished', item_id, data, message))

        threading.Thread(target=worker, daemon=True, name='PluckPlay detalhes').start()

    def load_detail_art(self, view, reference, callback, size='small'):
        self.images.request('hero' if view is None else 'detail', reference, size,
                            -100 if size == 'banner' else (100 if size == 'small' else 200), callback)

    def favorite_detail(self, item_id):
        return catalog.favorite(self.conn, item_id)

    def close_detail(self):
        if self.detail is None:
            return
        self.images.hide('detail')
        self.detail.destroy()
        self.detail = None
        self.library.pack(fill='both', expand=True)
        self.refresh(keep_scroll=True)
        self.root.focus_set()

    def dialog(self, title, description):
        if self.modal:
            self.modal.lift()
            return None
        window = tk.Toplevel(self.root)
        window.withdraw()
        window.title(title)
        window.transient(self.root)
        window.resizable(False, False)
        window.configure(bg=PANEL)
        self.modal = window

        def dismiss():
            self.modal = None
            window.destroy()

        window.protocol('WM_DELETE_WINDOW', dismiss)
        window.bind('<Escape>', lambda _: dismiss())
        panel = tk.Frame(window, bg=PANEL)
        panel.pack(fill='both', expand=True, padx=24, pady=20)
        label(panel, title, 18, True).pack(fill='x')
        label(panel, description, 10, color=MUTED, wraplength=397).pack(fill='x', pady=(5, 16))

        def show(height):
            self.root.update_idletasks()
            x = self.root.winfo_rootx() + (self.root.winfo_width()-455)//2
            y = self.root.winfo_rooty() + (self.root.winfo_height()-height)//2
            window.geometry(f'455x{height}+{max(0, x)}+{max(0, y)}')
            window.deiconify()
            native_appearance(window)
            window.grab_set()

        return window, panel, dismiss, show

    def import_dialog(self):
        if self.importing:
            self.set_status('Uma playlist já está sendo importada.')
            return
        dialog = self.dialog('Adicionar playlist', 'Adicione uma lista M3U ou M3U8 de um arquivo ou endereço web.')
        if not dialog:
            return
        window, panel, dismiss, show = dialog

        def then(action):
            dismiss()
            action()

        Action(panel, 'Escolher arquivo M3U', partial(then, self.choose_file),
               variant='primary', icon='plus', align='left').pack(fill='x', pady=(0, 9))
        Action(panel, 'Importar por URL', partial(then, self.url_import),
               icon='link', align='left').pack(fill='x')
        show(239)
        window.focus_set()

    def choose_file(self):
        if self.importing or self.modal or self.current:
            return
        path = filedialog.askopenfilename(parent=self.root, title='Escolher playlist',
                                         filetypes=[('Playlists M3U', '*.m3u *.m3u8'), ('Todos os arquivos', '*.*')])
        if path:
            self.begin_import('file', path)

    def url_import(self):
        self.address_dialog('Importar playlist por URL', 'Cole o endereço HTTP ou HTTPS da sua playlist.', 'Importar',
                            partial(self.begin_import, 'url'))

    def stream_dialog(self):
        self.address_dialog('Abrir transmissão', 'Cole um link HTTP ou HTTPS de vídeo, canal ou transmissão HLS.',
                            'Reproduzir', self.open_stream)

    def address_dialog(self, title, description, action_name, command):
        dialog = self.dialog(title, description)
        if not dialog:
            return
        window, panel, dismiss, show = dialog
        value = tk.Entry(panel, bg=BG, fg=TEXT, insertbackground=TEXT, bd=0,
                         highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT, font=font(11))
        value.pack(fill='x', ipady=9)
        invalid = label(panel, '', 9, color=ERROR)
        invalid.pack(fill='x', pady=(3, 2))

        def accept(_=None):
            address = value.get().strip()
            if not catalog.valid_web(address):
                invalid.configure(text='Informe um endereço HTTP ou HTTPS válido.')
                return
            dismiss()
            command(address)

        Action(panel, action_name, accept, icon='right', variant='primary').pack(side='right')
        value.bind('<Return>', accept)
        show(235)
        value.focus_set()

    def begin_import(self, mode, value):
        if self.importing:
            return
        self.importing = True
        self.set_status('Importando playlist…')
        threading.Thread(target=self.import_worker, args=(mode, value), daemon=True).start()

    def import_worker(self, mode, value):
        try:
            count = catalog.import_playlist(self.db, mode, value,
                                            lambda n: self.events.put(('import_progress', n)))
            self.events.put(('import_done', count))
        except ValueError as error:
            self.events.put(('import_error', str(error)))
        except (OSError, sqlite3.Error):
            self.events.put(('import_error', 'Não foi possível ler a playlist ou gravar o catálogo. Tente novamente.'))

    def settings(self):
        dialog = self.dialog('Configurações', 'Ajuste o player e a busca de capas da biblioteca.')
        if not dialog:
            return
        _, panel, dismiss, show = dialog
        label(panel, 'Reprodução integrada', 10, True).pack(fill='x')
        engine = label(panel, '', 9, color=MUTED, wraplength=400)
        engine.pack(fill='x', pady=(2, 10))

        def update_engine():
            found = locate_vlc(self.vlc_path)
            engine.configure(text=f'VLC detectado em {found}' if found else 'VLC de 64 bits ainda não detectado.')

        def choose():
            path = filedialog.askopenfilename(parent=self.modal, title='Selecionar vlc.exe',
                                             filetypes=[('VLC', 'vlc.exe')])
            if path:
                directory = Path(path).parent
                if locate_vlc(str(directory)) != directory:
                    messagebox.showerror('VLC incompatível', 'Selecione uma instalação completa do VLC de 64 bits.',
                                         parent=self.modal)
                    return
                self.vlc_path = str(directory)
                catalog.set_preference(self.conn, 'vlc', self.vlc_path)
                update_engine()

        Action(panel, 'Selecionar vlc.exe', choose, icon='settings').pack(anchor='w')
        bar = tk.Frame(panel, bg=PANEL)
        bar.pack(fill='x', pady=(23, 0))

        def open_dialog(action):
            dismiss()
            action()

        Action(bar, 'Capas do TMDB', partial(open_dialog, self.tmdb_settings), icon='search').pack(side='left')
        Action(bar, 'Sobre e créditos', partial(open_dialog, self.credits)).pack(side='right')
        Action(panel, 'Verificar atualizações', partial(open_dialog, self.check_for_updates),
               icon='history').pack(anchor='w', pady=(9, 0))
        if self.allow_admin:
            Action(panel, 'Administrar catálogo oficial', partial(open_dialog, self.admin_catalog),
                   icon='settings').pack(anchor='w', pady=(9, 0))
        update_engine()
        show(407 if self.allow_admin else 355)

    def admin_catalog(self):
        from admin_panel import AdminPanel
        AdminPanel(self, official_catalog.locate_gh(ROOT))

    def credits(self):
        dialog = self.dialog('Sobre o PluckPlay', f'Versão {self.release.version} · Windows x64')
        if not dialog:
            return
        window, panel, dismiss, show = dialog
        with Image.open(ROOT / 'assets' / 'tmdb.png') as image:
            window.tmdb_mark = ImageTk.PhotoImage(image)
        logo = tk.Label(panel, image=window.tmdb_mark, bg=PANEL, bd=0, anchor='w', cursor='hand2')
        logo.pack(fill='x', pady=(6, 8))
        logo.bind('<Button-1>', lambda _: webbrowser.open('https://www.themoviedb.org'))
        label(panel, 'This product uses the TMDB API but is not endorsed or certified by TMDB.',
              10, color=MUTED, wraplength=396).pack(fill='x', pady=(4, 16))
        Action(panel, 'Concluir', dismiss, variant='primary').pack(side='right')
        show(278)

    def tmdb_settings(self, start_after=False):
        configured = bool(catalog.preference(self.conn, tmdb.CREDENTIAL_PREF))
        description = ('Uma credencial já está salva neste perfil do Windows. Cole outra para substituir.'
                       if configured else 'Cole a API Key ou o API Read Access Token da sua conta TMDB.')
        dialog = self.dialog('Capas do TMDB', description)
        if not dialog:
            return
        window, panel, dismiss, show = dialog
        value = tk.Entry(panel, bg=BG, fg=TEXT, insertbackground=TEXT, show='•', bd=0,
                         highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT, font=font(11))
        value.pack(fill='x', ipady=9)
        notice = label(panel, '', 9, color=MUTED, wraplength=394)
        notice.pack(fill='x', pady=(6, 11))
        testing = False

        def complete(secret, error):
            nonlocal testing
            testing = False
            if not window.winfo_exists():
                return
            try:
                if error:
                    raise tmdb.TmdbError(error)
                tmdb.save_credential(self.conn, secret)
            except (tmdb.TmdbError, sqlite3.Error) as exc:
                text = str(exc) if isinstance(exc, tmdb.TmdbError) else 'Falha ao salvar. Tente novamente.'
                notice.configure(text=text, fg=ERROR)
                return
            dismiss()
            self.set_status('TMDB conectado. A credencial foi salva neste perfil do Windows.')
            self.images.credential_changed()
            if start_after:
                self.find_covers()

        def accept(_=None):
            nonlocal testing
            if testing:
                return
            try:
                secret, _ = tmdb.parse_credential(value.get() or tmdb.saved_credential(self.conn))
            except tmdb.TmdbError as error:
                notice.configure(text=str(error), fg=ERROR)
                return
            testing = True
            notice.configure(text='Testando a conexão com o TMDB…', fg=MUTED)

            def worker():
                error = ''
                try:
                    tmdb.Client(secret, threading.Event()).image_base()
                except tmdb.TmdbError as exc:
                    error = str(exc)
                self.events.put(('tmdb_connection', partial(complete, secret, error)))

            threading.Thread(target=worker, name='PluckPlay TMDB conexão', daemon=True).start()

        def remove():
            if self.tmdb_stop:
                self.tmdb_stop.set()
            catalog.set_preference(self.conn, tmdb.CREDENTIAL_PREF, '')
            self.images.credential_changed()
            dismiss()
            self.set_status('Credencial do TMDB removida.')

        if configured:
            Action(panel, 'Remover credencial', remove, icon='close').pack(side='left', anchor='n')
        Action(panel, 'Testar e salvar', accept, variant='primary').pack(side='right', anchor='n')
        value.bind('<Return>', accept)
        show(253)
        value.focus_set()

    def find_covers(self):
        if self.tmdb_stop:
            self.tmdb_stop.set()
            self.set_status('Cancelando busca de capas…')
            return
        total, _ = catalog.missing_artwork_range(self.conn)
        if not total:
            self.set_status('Seus filmes já têm capas cadastradas.' if catalog.counts(self.conn, 'personal').get('Filmes')
                            else 'Adicione uma playlist com filmes para buscar capas.')
            return
        try:
            credential = tmdb.saved_credential(self.conn)
        except tmdb.TmdbError as error:
            self.set_status(str(error))
            credential = ''
        if not credential:
            self.tmdb_settings(start_after=True)
            return
        stop = self.tmdb_stop = threading.Event()
        self.set_status('Conectando ao TMDB para buscar capas de filmes…')
        self.refresh(keep_scroll=True)
        threading.Thread(target=self.cover_worker, args=(credential, stop), name='PluckPlay TMDB capas', daemon=True).start()

    def cover_worker(self, credential, stop):
        last_update = 0.0

        def progress(checked, total, found):
            nonlocal last_update
            if time.monotonic() - last_update >= .45:
                self.events.put(('tmdb_progress', checked, total, found))
                last_update = time.monotonic()

        try:
            result = tmdb.enrich(self.db, tmdb.Client(credential, stop), progress)
            self.events.put(('tmdb_done', *result))
        except tmdb.TmdbError as error:
            self.events.put(('tmdb_error', str(error)))
        except sqlite3.Error:
            self.events.put(('tmdb_error', 'Falha ao gravar as capas. Tente novamente.'))

    def build_player(self):
        self.player_view = tk.Frame(self.root, bg=BG)
        top = tk.Frame(self.player_view, bg=BG)
        top.pack(fill='x', padx=22, pady=(13, 10))
        Action(top, 'Biblioteca', self.leave_player, icon='back').pack(side='left')
        self.play_title = label(top, '', 13, True)
        self.play_title.pack(side='left', padx=14, fill='x', expand=True)
        Action(top, '', self.toggle_fullscreen, icon='expand', width=46).pack(side='right')
        self.video = tk.Frame(self.player_view, bg='black')
        self.video.pack(fill='both', expand=True)
        self.video_hint = tk.Frame(self.video, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        self.video_message = label(self.video_hint, '', 12, True, wraplength=385)
        self.video_message.pack(fill='x', padx=20, pady=15)
        lower = tk.Frame(self.player_view, bg=BG)
        lower.pack(fill='x', padx=23, pady=(7, 12))
        seekrow = tk.Frame(lower, bg=BG)
        seekrow.pack(fill='x')
        self.timeline_text = label(seekrow, '00:00 / 00:00', 9, color=MUTED)
        self.timeline_text.pack(side='right', padx=(12, 0))
        self.timeline = self.scale(seekrow, 1000, 440)
        self.timeline.pack(side='left', fill='x', expand=True)
        self.timeline.bind('<ButtonPress-1>', self.drag_start)
        self.timeline.bind('<ButtonRelease-1>', self.drag_end)
        self.timeline.bind('<KeyRelease>', self.drag_end)
        buttons = tk.Frame(lower, bg=BG)
        buttons.pack(fill='x', pady=(5, 0))
        self.pause_button = Action(buttons, 'Pausar', self.pause, icon='pause', variant='primary', width=131)
        self.pause_button.pack(side='left')
        Action(buttons, '−10 s', partial(self.skip, -10000)).pack(side='left', padx=(10, 5))
        Action(buttons, '+10 s', partial(self.skip, 10000)).pack(side='left')
        self.play_status = label(buttons, '', 9, color=MUTED)
        self.play_status.pack(side='left', fill='x', expand=True, padx=13)
        self.volume_slider = self.scale(buttons, 100, 112, self.adjust_volume)
        self.volume_slider.set(self.volume)
        self.volume_slider.pack(side='right')
        volume_icon = tk.Canvas(buttons, bg=BG, width=24, height=24, highlightthickness=0)
        draw_icon(volume_icon, 'volume', 3, 3, 18, MUTED)
        volume_icon.pack(side='right', padx=(0, 3))

    def scale(self, parent, maximum, length, command=None):
        return tk.Scale(parent, from_=0, to=maximum, length=length, command=command, orient='horizontal',
                        showvalue=False, sliderlength=15, width=9, highlightthickness=0, bd=0,
                        bg=ACCENT, activebackground=TEXT, troughcolor=RAISED, cursor='hand2')

    def demo(self):
        self.start_item({'name': 'Demonstração PluckPlay', 'kind': 'Filmes', 'url': str(ROOT / 'demo.mp4')})

    def open_stream(self, address):
        self.start_item({'name': 'Transmissão direta', 'kind': 'TV ao vivo', 'url': address})

    def start_item(self, item, resume=True):
        if self.closing:
            return
        if self.current:
            self.persist()
        else:
            self.images.hide('tiles', 'lookups', 'hero', 'detail')
            self.library.pack_forget()
            if self.detail:
                self.detail.pack_forget()
            self.player_view.pack(fill='both', expand=True)
        self.root.focus_set()
        self.current = item
        self.token += 1
        self.state, self.position, self.duration = 1, 0, 0
        self.seekable = self.pausable = self.watched = self.dragging = False
        resume_at = item.get('position', 0) if resume else 0
        self.progress_position = self.progress_duration = 0
        self.saved_at = time.monotonic()
        self.play_title.configure(text=item['name'][:100])
        self.set_play_status('Carregando mídia…', True)
        self.update_controls()
        self.root.update_idletasks()
        self.player.send('play', self.token, locate_vlc(self.vlc_path), item,
                         self.video.winfo_id(), resume_at)

    def set_play_status(self, message, show_hint=False):
        self.play_status.configure(text=message)
        if show_hint:
            self.video_message.configure(text=message)
            self.video_hint.place(relx=.5, rely=.5, anchor='center')
            self.video_hint.lift()
        else:
            self.video_hint.place_forget()

    def update_controls(self):
        label_text = {4: 'Continuar', 6: 'Reproduzir', 7: 'Tentar de novo'}.get(self.state, 'Pausar')
        self.pause_button.text = label_text
        self.pause_button.icon = 'play' if self.state in (4, 6, 7) else 'pause'
        self.pause_button.paint()
        self.timeline.configure(state='normal' if self.seekable else 'disabled')
        if self.seekable and not self.dragging:
            self.timeline.set(round(self.position*1000/max(1, self.duration)))
        self.timeline_text.configure(text=(f'{time_label(self.position)} / {time_label(self.duration)}'
                                           if self.duration else 'Ao vivo' if self.state in (3, 4) else '00:00'))

    def playback_event(self, token, state, position, duration, seekable, pausable):
        if self.current is None or token != self.token:
            return
        self.state, self.position, self.duration = state, position, duration
        self.seekable, self.pausable = seekable and state in (3, 4), pausable
        if state in (3, 4):
            if self.seekable:
                self.progress_position, self.progress_duration = position, duration
            if not self.watched:
                self.watched = True
                self.persist(mark_played=True)
            elif time.monotonic() - self.saved_at >= 5:
                self.persist()
        elif state == 6 and self.watched:
            self.progress_position = 0
            self.persist()
        notices = {1: 'Abrindo mídia…', 2: 'Carregando…', 3: '', 4: 'Em pausa',
                   6: 'Reprodução concluída.'}
        show_hint = state == 6 or (state in (0, 1, 2) and not self.watched)
        self.set_play_status(notices.get(state, 'Carregando…'), show_hint)
        self.update_controls()

    def persist(self, mark_played=False):
        if not self.current or not self.current.get('id') or not self.watched:
            return
        position, duration = self.progress_position, self.progress_duration
        if position < 1000 or duration-position < 750:
            position = 0
        try:
            catalog.save_progress(self.conn, self.current['id'], position, duration, mark_played)
            self.current['position'] = position
        except sqlite3.Error:
            logging.exception('Falha ao gravar progresso')
        self.saved_at = time.monotonic()

    def pause(self):
        if self.state in (6, 7):
            self.start_item(self.current, resume=self.state == 7)
        elif self.pausable:
            self.player.send('pause')

    def keyboard_pause(self, event):
        if self.current and not isinstance(event.widget, (Action, tk.Scale, tk.Entry)):
            self.pause()
            return 'break'
        return None

    def keyboard_skip(self, event, delta):
        if self.current and not isinstance(event.widget, tk.Scale):
            self.skip(delta)
            return 'break'
        return None

    def skip(self, delta):
        if self.seekable:
            self.player.send('seek', min(self.duration-100, max(0, self.position+delta)))

    def drag_start(self, _):
        self.dragging = self.seekable

    def drag_end(self, _):
        if self.seekable:
            self.player.send('seek', min(self.duration-100, int(self.timeline.get()*self.duration/1000)))
        self.dragging = False

    def adjust_volume(self, volume):
        self.volume = int(float(volume))
        self.player.send('volume', self.volume)

    def toggle_fullscreen(self):
        if self.current:
            self.fullscreen = not self.fullscreen
            self.root.attributes('-fullscreen', self.fullscreen)

    def escape(self, _=None):
        if self.fullscreen:
            self.toggle_fullscreen()
        elif self.current and not self.modal:
            self.leave_player()
        elif self.detail and not self.modal:
            self.close_detail()

    def leave_player(self):
        if not self.current:
            return
        self.persist()
        if self.fullscreen:
            self.toggle_fullscreen()
        catalog.set_preference(self.conn, 'volume', self.volume)
        self.token += 1
        self.current = None
        self.player.send('stop')
        self.player_view.pack_forget()
        if self.detail:
            updated = self.conn.execute('SELECT * FROM media WHERE id=?', (self.detail.item['id'],)).fetchone()
            if updated:
                self.detail.item.update(dict(updated))
            self.detail.render()
            self.detail.pack(fill='both', expand=True)
        else:
            self.library.pack(fill='both', expand=True)
            self.refresh(keep_scroll=True)
        self.root.focus_set()

    def poll(self):
        try:
            while True:
                kind, *data = self.events.get_nowait()
                if kind == 'player_closed' and self.closing:
                    self.root.destroy()
                    return
                if self.closing:
                    continue
                if kind == 'update_shutdown':
                    self.close()
                elif kind == 'artwork':
                    self.images.complete(*data)
                elif kind == 'detail_finished':
                    item_id, info, notice = data
                    self.detail_pending.discard(item_id)
                    if self.detail and self.detail.item['id'] == item_id:
                        self.detail.render(info, notice)
                elif kind == 'admin_event':
                    data[0]()
                elif kind in ('official_done', 'official_error'):
                    self.syncing_official = False
                    if kind == 'official_done':
                        total, manual = data
                        if total is not None:
                            name = 'Playlist integrada' if self.bundled_catalog.is_file() else 'Catálogo oficial atualizado'
                            self.set_status(name + ' · ' + count_label(total) + '.')
                            self.refresh(keep_scroll=True)
                        elif manual:
                            state = 'Catálogo oficial já está atualizado.' if catalog.preference(self.conn, 'official_revision') else 'Nenhum catálogo oficial foi publicado ainda.'
                            self.set_status(state)
                    elif data[0]:
                        self.set_status('Falha na sincronização do catálogo oficial. Tente novamente.')
                elif kind == 'import_progress':
                    self.set_status('Importando playlist · ' + count_label(data[0]) + ' lidos.')
                elif kind == 'import_done':
                    self.importing = False
                    self.set_status('Playlist importada · ' + count_label(data[0]) + '.')
                    self.navigate('Início')
                elif kind == 'import_error':
                    self.importing = False
                    self.set_status(data[0])
                    messagebox.showerror('Falha na importação', data[0], parent=self.root)
                elif kind == 'tmdb_connection':
                    data[0]()
                elif kind == 'tmdb_progress' and self.tmdb_stop and not self.tmdb_stop.is_set():
                    checked, total, found = data
                    self.set_status(f'Buscando capas · {checked}/{total} filmes · {found} encontradas')
                elif kind in ('tmdb_done', 'tmdb_error'):
                    self.tmdb_stop = None
                    if kind == 'tmdb_done':
                        checked, found, cancelled = data
                        outcome = 'Busca cancelada' if cancelled else 'Busca concluída'
                        self.set_status(f'{outcome} · {found} de {checked} filmes receberam capa.')
                    else:
                        self.set_status(data[0])
                    if not self.current:
                        self.refresh(keep_scroll=True)
                elif kind == 'playback':
                    self.playback_event(*data)
                elif kind == 'playback_error' and data[0] == self.token and self.current:
                    self.state, self.pausable, self.seekable = 7, False, False
                    self.set_play_status(data[1], True)
                    self.update_controls()
        except queue.Empty:
            pass
        self.root.after(70, self.poll)

    def close(self):
        if self.closing:
            return
        self.persist()
        self.closing = True
        if self.tmdb_stop:
            self.tmdb_stop.set()
        catalog.set_preference(self.conn, 'volume', self.volume)
        self.conn.close()
        self.images.close()
        self.player.send('close')
        self.root.withdraw()
        self.root.after(3000, self.root.destroy)


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=DATA / 'PluckPlay.log', level=logging.ERROR, encoding='utf-8')
    bundled_fonts()
    root = tk.Tk()

    def report(exc_type, error, traceback):
        logging.error('Erro na interface', exc_info=(exc_type, error, traceback))
        messagebox.showerror('PluckPlay', 'Ocorreu um erro. Feche e abra o aplicativo se o problema continuar.', parent=root)

    root.report_callback_exception = report
    configure_window(root)
    splash = Startup(root)
    ready = queue.Queue()
    app = None

    def prepare():
        try:
            catalog.initialize(DATA / 'catalog.db')
        except Exception as error:
            ready.put(error)
        else:
            ready.put(None)

    def show_library():
        nonlocal app
        try:
            error = ready.get_nowait()
        except queue.Empty:
            root.after(25, show_library)
            return
        try:
            if error:
                raise error
            app = App(root, initialized=True)
            splash.destroy()
            app.images.schedule()
        except Exception:
            logging.exception('Erro ao iniciar o PluckPlay')
            messagebox.showerror('PluckPlay', 'Falha ao iniciar. Veja o arquivo PluckPlay.log na pasta de dados do app.', parent=root)
            root.destroy()

    threading.Thread(target=prepare, daemon=True, name='PluckPlay biblioteca').start()
    root.after(410, show_library)
    try:
        root.mainloop()
    finally:
        if app and app.updater:
            app.updater.close()


if __name__ == '__main__':
    main()
