import sqlite3
import subprocess
import threading
import time
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox

import official_catalog
import tmdb
from detail_view import text
from visual import ACCENT, ERROR, Action, BORDER, MUTED, PANEL


class AdminPanel:
    def __init__(self, app, gh):
        self.app = app
        dialog = app.dialog('Catálogo oficial', 'Prepare uma playlist M3U para quem usa o PluckPlay.')
        if not dialog:
            return
        self.window, panel, self.dismiss, show = dialog
        self.publisher = official_catalog.GithubPublisher(gh) if gh else None
        self.account = ''
        self.items, self.details = [], {}
        self.busy = False
        self.stop = threading.Event()
        self.window.bind('<Destroy>', self.destroyed, add=True)
        self.auth = text(panel, 'Verificando acesso ao GitHub…' if gh else 'GitHub CLI indisponível neste computador.',
                         9, strong=True, color=ACCENT, wrap=398)
        self.auth.pack(fill='x', pady=(0, 12))
        Action(panel, 'Escolher arquivo M3U', self.choose, icon='plus', variant='primary', align='left').pack(fill='x')
        info = tk.Frame(panel, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        info.pack(fill='x', pady=(10, 10))
        self.selection = text(info, 'Nenhum arquivo selecionado.', 9, color=MUTED, wrap=369)
        self.selection.pack(fill='x', padx=10, pady=9)
        Action(panel, 'Preparar capas e fichas', self.prepare, icon='search', align='left').pack(fill='x', pady=(0, 8))
        self.notice = text(panel, '', 9, color=MUTED, wrap=393)
        self.notice.pack(fill='x', pady=(1, 12))
        bar = tk.Frame(panel, bg=PANEL)
        bar.pack(fill='x', side='bottom')
        Action(bar, 'Salvar prévia', self.export, align='left').pack(side='left')
        Action(bar, 'Publicar catálogo', self.publish, icon='right', variant='primary').pack(side='right')
        show(435)
        if gh:
            self.background(self.publisher.authorize, self.authorization)

    def destroyed(self, event):
        if event.widget is self.window:
            self.stop.set()

    def queue(self, callback, *args):
        self.app.events.put(('admin_event', partial(callback, *args)))

    def background(self, operation, complete):
        def work():
            try:
                self.queue(complete, operation(), '')
            except tmdb.Cancelled:
                self.queue(complete, None, 'Preparação interrompida.')
            except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, tmdb.TmdbError) as error:
                message = str(error) if isinstance(error, (ValueError, tmdb.TmdbError)) else 'Não foi possível concluir. Confira o arquivo ou a conexão.'
                self.queue(complete, None, message)

        threading.Thread(target=work, daemon=True, name='PluckPlay administração').start()

    def tell(self, message, error=False):
        if self.window.winfo_exists():
            self.notice.configure(text=message, fg=ERROR if error else MUTED)

    def authorization(self, result, error):
        if not self.window.winfo_exists():
            return
        if result:
            self.account = result[0]
            self.auth.configure(text=f'GitHub autorizado · {self.account}')
        else:
            self.auth.configure(text=error, fg=ERROR)

    def choose(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self.window, title='Escolher playlist do catálogo oficial',
                                         filetypes=[('Playlist M3U', '*.m3u *.m3u8'), ('Todos os arquivos', '*.*')])
        if not path:
            return
        self.busy = True
        self.tell('Lendo as entradas da playlist…')

        def complete(result, error):
            self.busy = False
            if not self.window.winfo_exists():
                return
            if error:
                self.tell(error, True)
                return
            self.items, skipped = result
            self.details = {}
            self.selection.configure(text=f'{Path(path).name}\n{len(self.items)} itens prontos para revisar')
            if skipped:
                self.tell(f'{skipped} itens ignorados. Endereços locais ou com acesso privado ficam fora do catálogo público.', True)
            else:
                self.tell('Prepare as capas e fichas para quem abrir o catálogo.')

        self.background(partial(official_catalog.read_playlist, path), complete)

    def prepare(self):
        if self.busy:
            return
        if not self.items:
            self.tell('Escolha uma playlist com endereços públicos primeiro.', True)
            return
        try:
            credential = tmdb.saved_credential(self.app.conn)
        except tmdb.TmdbError as error:
            self.tell(str(error), True)
            return
        if not credential:
            self.tell('Configure sua chave em Configurações → Capas do TMDB e volte a este painel.', True)
            return
        self.busy = True
        self.tell('Buscando capas e fichas no TMDB…')
        last = 0.0

        def report(current, total, found):
            nonlocal last
            if time.monotonic() - last >= .4:
                last = time.monotonic()
                self.queue(self.tell, f'Preparando · {current}/{total} itens · {found} fichas')

        def process():
            client = tmdb.Client(credential, self.stop)
            return official_catalog.prepare(self.app.db, self.items, client, report)

        def complete(result, error):
            self.busy = False
            if result:
                self.items, self.details = result
                self.tell(f'Preparado · {len(self.details)} fichas com os dados disponíveis no TMDB.')
            else:
                self.tell(error, True)

        self.background(process, complete)

    def export(self):
        if self.busy or not self.items:
            self.tell('Escolha e prepare uma playlist primeiro.', True)
            return
        path = filedialog.asksaveasfilename(parent=self.window, title='Salvar prévia do catálogo',
                                           initialfile=official_catalog.SNAPSHOT, defaultextension='.gz',
                                           filetypes=[('Catálogo compactado', '*.gz')])
        if not path:
            return

        def write():
            Path(path).write_bytes(official_catalog.encode(self.items, self.details))
            return True

        def complete(result, error):
            self.busy = False
            self.tell('Prévia salva.' if result else error, not result)

        self.busy = True
        self.background(write, complete)

    def publish(self):
        if self.busy:
            return
        if not self.account:
            self.tell('Entre no GitHub CLI com uma conta autorizada no repositório do PluckPlay.', True)
            return
        if not self.items:
            self.tell('Escolha uma playlist com endereços públicos primeiro.', True)
            return
        confirmed = messagebox.askyesno('Publicar catálogo oficial',
            f'Publicar {len(self.items)} itens e {len(self.details)} fichas no repositório público? '
            'As pessoas que usam o app poderão ver o catálogo e os endereços de reprodução.', parent=self.window)
        if not confirmed:
            return
        self.busy = True
        self.tell('Publicando catálogo oficial no GitHub…')

        def upload():
            return self.publisher.publish(official_catalog.encode(self.items, self.details))

        def complete(result, error):
            self.busy = False
            if result:
                self.tell(f'Publicado pela conta {result}. O catálogo aparecerá na próxima sincronização.')
                self.app.set_status('Catálogo oficial publicado.')
                self.app.sync_official()
            else:
                self.tell(error, True)

        self.background(upload, complete)
