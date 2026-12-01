import tkinter as tk
import webbrowser
from functools import partial
from tkinter import ttk

from PIL import ImageTk, ImageOps

import media_details
from visual import (ACCENT, Action, BG, BORDER, MUTED, PANEL, SUBTLE, TEXT,
                    Scrollbar, art, display_font, font, photo)


def text(parent, value, size=10, strong=False, color=TEXT, wrap=0):
    return tk.Label(parent, text=value, anchor='w', justify='left', fg=color, bg=parent['bg'],
                    font=font(size, strong), wraplength=wrap)


def names(data, key):
    return ', '.join(data.get(key, []))


def compact(number):
    return f'{number:,}'.replace(',', '.')


def local_date(value):
    if value and len(value) == 10 and value[4] == '-' and value[7] == '-':
        year, month, day = value.split('-')
        return f'{day}/{month}/{year}'
    return value


class DetailView(tk.Frame):
    def __init__(self, app, item, data):
        super().__init__(app.root, bg=BG)
        self.app, self.item, self.data = app, item, data
        self.backdrop = None
        top = tk.Frame(self, bg=BG)
        top.pack(fill='x', padx=28, pady=(13, 9))
        Action(top, 'Voltar à biblioteca', app.close_detail, icon='back').pack(side='left')
        text(top, 'Catálogo oficial' if item['official'] else 'Minha biblioteca', 9, color=MUTED).pack(side='right')
        self.scroll = tk.Canvas(self, bg=BG, bd=0, highlightthickness=0)
        scrollbar = Scrollbar(self, self.scroll.yview_moveto)
        scrollbar.pack(side='right', fill='y', padx=(0, 5))
        self.scroll.pack(side='left', fill='both', expand=True)
        self.scroll.configure(yscrollcommand=scrollbar.update_position)
        self.body = tk.Frame(self.scroll, bg=BG)
        embedded = self.scroll.create_window(28, 0, window=self.body, anchor='nw')
        self.scroll.bind('<Configure>', lambda event: self.scroll.itemconfigure(embedded, width=max(1, event.width - 49)))
        self.body.bind('<Configure>', lambda _: self.scroll.configure(scrollregion=self.scroll.bbox('all')))
        self.render()

    def render(self, data=None, notice=''):
        self.app.images.hide('detail')
        if data is not None:
            self.data = data
        self.backdrop = None
        for child in self.body.winfo_children():
            child.destroy()
        info, item = self.data, self.item
        self.hero = tk.Canvas(self.body, bg=BG, height=322, bd=0, highlightthickness=0)
        self.hero.pack(fill='x')
        self.hero_image_id = self.hero.create_image(0, 0, anchor='nw')
        self.hero.create_text(27, 41, text=(names(info, 'genres') or item['kind'])[:78], fill=MUTED,
                              font=font(10), anchor='w')
        title = info.get('title') or item['name']
        shown = title if len(title) <= 67 else title[:64] + '…'
        self.hero.create_text(25, 67, text=shown, fill=TEXT, font=display_font(33), width=565, anchor='nw')
        rating = info.get('rating', 0)
        season = info.get('season_count', 0)
        duration = (f'{info["runtime"]} min' if info.get('runtime') else '') if not season else f'{season} temp.'
        facts = (info.get('release', '')[:4], duration, info.get('certificate', ''),
                 f'★ {rating:.1f} TMDB'.replace('.', ',') if rating else '')
        self.hero.create_text(29, 193 if info.get('tagline') else 213, text='   ·   '.join(filter(None, facts)), fill=TEXT,
                              font=font(10, True), anchor='w')
        if tagline := info.get('tagline'):
            self.hero.create_text(29, 219, text=tagline[:85], fill=MUTED, font=font(10), anchor='w')
        play = Action(self.hero, 'Continuar assistindo' if item['position'] else 'Reproduzir',
                      partial(self.app.start_item, item), icon='play', variant='primary', surface=BG)
        favorite = Action(self.hero, 'Remover dos favoritos' if item['favorite'] else 'Favoritar',
                          self.favorite, icon='star', variant='glass', surface=BG)
        x = 27
        for button in (play, favorite):
            self.hero.create_window(x, 267, window=button, anchor='w')
            x += button.winfo_reqwidth() + 10
        if videos := info.get('videos'):
            trailer = Action(self.hero, 'Ver trailer', partial(self.open_trailer, videos[0]['key']),
                             icon='play', variant='glass', surface=BG)
            self.hero.create_window(x, 267, window=trailer, anchor='w')
        self.hero.bind('<Configure>', self.paint_hero)
        if backdrop := info.get('backdrop'):
            target = self.hero
            self.app.load_detail_art(self, backdrop,
                                     lambda image: self.set_backdrop(image) if target.winfo_exists() else None,
                                     'banner')

        panels = tk.Frame(self.body, bg=BG)
        panels.pack(fill='x', pady=(20, 0))
        panels.columnconfigure(0, weight=3, uniform='info')
        panels.columnconfigure(1, weight=2, uniform='info')
        left = tk.Frame(panels, bg=BG)
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 16))
        right = tk.Frame(panels, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        right.grid(row=0, column=1, sticky='nsew')
        text(left, 'Sinopse', 15, True).pack(fill='x', pady=(0, 7))
        synopsis = text(left, info.get('overview') or 'Sinopse indisponível para este título.', 11, color=MUTED, wrap=460)
        synopsis.pack(fill='x')
        left.bind('<Configure>', lambda event: synopsis.configure(wraplength=max(120, event.width - 8)))
        if notice:
            text(left, notice, 9, color=ACCENT, wrap=390).pack(fill='x', pady=(9, 0))
        if not info and not item['official']:
            Action(left, 'Buscar dados no TMDB', partial(self.app.fetch_details, self, True), icon='search').pack(anchor='w', pady=(12, 0))
        self.facts(right, item, info)
        if cast := info.get('cast'):
            self.cast_grid(left, cast)
        if seasons := info.get('seasons'):
            self.season_grid(seasons)
        if (gallery := info.get('gallery')) or videos:
            self.extras(gallery or [], videos or [])
        tk.Frame(self.body, bg=BG, height=24).pack(fill='x')

    def set_backdrop(self, image):
        if image:
            self.backdrop = image.convert('RGB')
            self.paint_hero()

    def paint_hero(self, _=None):
        self.hero.picture = photo(self.backdrop or art('hero'), self.hero.winfo_width(), self.hero.winfo_height(),
                                  BG, radius=17, shade='side')
        self.hero.itemconfigure(self.hero_image_id, image=self.hero.picture)

    def favorite(self):
        self.item['favorite'] = self.app.favorite_detail(self.item['id'])
        self.render()

    def facts(self, parent, item, info):
        text(parent, 'Ficha técnica', 13, True).pack(fill='x', padx=17, pady=(15, 10))
        ratings = compact(info['votes']) + ' votos' if info.get('votes') else ''
        fields = [('Título na playlist', item['name'] if info.get('title') != item['name'] else ''),
                  ('Título original', info.get('original')), ('Categoria', item['grp']),
                  ('Lançamento', local_date(info.get('release'))), ('Último episódio', local_date(info.get('last_air_date'))),
                  ('Classificação', info.get('certificate')), ('Avaliações', ratings),
                  ('Popularidade no TMDB', f'{info["popularity"]:.1f}'.replace('.', ',') if info.get('popularity') else ''),
                  ('Direção', names(info, 'directors')), ('Roteiro', names(info, 'writers')),
                  ('Criação', names(info, 'creators')), ('Estúdios', names(info, 'studios')),
                  ('Coleção', info.get('collection')), ('Emissoras', names(info, 'networks')),
                  ('Temporadas', info.get('season_count')), ('Episódios', info.get('episodes')),
                  ('Origem', names(info, 'countries')), ('Idiomas', names(info, 'languages') or info.get('language')),
                  ('Situação', info.get('status')), ('Orçamento', self.money(info.get('budget'))),
                  ('Bilheteria', self.money(info.get('revenue')))]
        for caption, value in fields:
            if value:
                row = tk.Frame(parent, bg=PANEL)
                row.pack(fill='x', padx=17, pady=3)
                text(row, caption, 8, True, SUBTLE).pack(fill='x')
                field = text(row, str(value), 9, wrap=280)
                field.pack(fill='x')
                row.bind('<Configure>', lambda event, widget=field: widget.configure(wraplength=max(90, event.width - 4)))
        links = tk.Frame(parent, bg=PANEL)
        links.pack(fill='x', padx=17, pady=13)
        if external := info.get('imdb'):
            Action(links, 'IMDb', lambda: webbrowser.open('https://www.imdb.com/title/' + external + '/'),
                   icon='link').pack(side='left', padx=(0, 7))
        if title_id := info.get('id'):
            url = f'https://www.themoviedb.org/{info["media"]}/{int(title_id)}'
            Action(links, 'TMDB', partial(webbrowser.open, url), icon='link').pack(side='left')

    def cast_grid(self, parent, cast):
        text(parent, 'Elenco', 15, True).pack(fill='x', pady=(20, 9))
        panel = tk.Frame(parent, bg=BG)
        panel.pack(fill='x')
        for index in range(3):
            panel.columnconfigure(index, weight=1, uniform='cast')
        for index, person in enumerate(cast[:24]):
            card = tk.Frame(panel, bg=PANEL, highlightbackground=BORDER, highlightthickness=1, height=70)
            card.grid_propagate(False)
            card.pack_propagate(False)
            card.grid(row=index//3, column=index%3, sticky='ew', padx=(0, 7), pady=(0, 7))
            if url := person.get('photo'):
                portrait = tk.Label(card, bg=PANEL, width=45, bd=0)
                portrait.place(x=6, y=5, width=42, height=58)
                self.app.load_detail_art(self, url, partial(self.art_in_label, portrait, (42, 58)))
            offset = 54 if person.get('photo') else 10
            text(card, person['name'], 9, True, wrap=128).place(x=offset, y=11)
            text(card, person.get('role', ''), 8, color=MUTED, wrap=128).place(x=offset, y=34)

    def season_grid(self, seasons):
        text(self.body, 'Temporadas', 15, True).pack(fill='x', pady=(20, 9))
        for entry in seasons:
            row = tk.Frame(self.body, bg=PANEL)
            row.pack(fill='x', pady=(0, 6))
            header = tk.Frame(row, bg=PANEL)
            header.pack(fill='x')
            count = entry['episodes']
            text(header, entry['name'], 10, True).pack(side='left', padx=13, pady=8)
            text(header, f'{count} episódios' + (f' · {entry["air"][:4]}' if entry['air'] else ''),
                 9, color=MUTED).pack(side='right', padx=13)
            if overview := entry.get('overview'):
                synopsis = text(row, overview, 9, color=MUTED, wrap=680)
                synopsis.pack(fill='x', padx=13, pady=(0, 10))
                row.bind('<Configure>', lambda event, widget=synopsis: widget.configure(wraplength=max(160, event.width - 30)))

    def extras(self, gallery, videos):
        if videos[1:]:
            text(self.body, 'Vídeos', 15, True).pack(fill='x', pady=(20, 7))
            for video in videos[1:6]:
                Action(self.body, video['name'][:52] or 'Ver vídeo', partial(self.open_trailer, video['key']),
                       icon='play').pack(anchor='w', pady=(0, 5))
        if gallery:
            text(self.body, 'Galeria', 15, True).pack(fill='x', pady=(20, 7))
            row = tk.Frame(self.body, bg=BG)
            row.pack(fill='x')
            for url in gallery[:6]:
                cell = tk.Label(row, bg=PANEL, cursor='hand2', height=4)
                cell.pack(side='left', fill='x', expand=True, padx=(0, 7))
                cell.bind('<Button-1>', lambda _, reference=url: webbrowser.open(reference))
                self.app.load_detail_art(self, url, partial(self.art_in_label, cell, (109, 73)), 'wide')

    @staticmethod
    def art_in_label(widget, size, image):
        if widget.winfo_exists() and image:
            widget.picture = ImageTk.PhotoImage(ImageOps.fit(image, size))
            widget.configure(image=widget.picture, width=0, height=0)

    @staticmethod
    def open_trailer(key):
        if media_details.TRAILER.fullmatch(key):
            webbrowser.open('https://www.youtube.com/watch?v=' + key)

    @staticmethod
    def money(value):
        return f'US$ {compact(value)}' if value else ''
