"""Open the existing native VLC view from the Electron shell."""
import sys
import time
import tkinter as tk

from service import database

from cinema_player import CinemaPlayer


class PlayerHost(CinemaPlayer):
    def check_catalog_periodically(self):
        pass  # The desktop catalog service owns synchronization.

    def start_updater(self):
        pass  # The native helper only plays media.

    def leave_player(self):
        self.close()


def main(action, verify=False):
    root = tk.Tk()
    root.withdraw()
    root.attributes('-alpha', 1 if verify else 0)
    host = PlayerHost(root, database())
    if verify:
        host.player.send('volume', 0)
    root.title('PluckPlay · Player')
    host.root.protocol('WM_DELETE_WINDOW', host.close)
    if action != 'demo':
        if not action.isascii() or not action.isdigit():
            raise ValueError('Título inválido.')
        row = host.conn.execute('SELECT * FROM media WHERE id=? AND (personal=1 OR official=1)', (int(action),)).fetchone()
        if row is None:
            host.close()
            root.mainloop()
            return 2
    def open_player():
        if action == 'demo':
            host.demo()
        else:
            host.start_item(dict(row))
        root.deiconify()
        if not verify:
            started = time.monotonic()

            def reveal():
                amount = min(1, (time.monotonic() - started) / .18)
                root.attributes('-alpha', 1 - (1 - amount) ** 2)
                if amount < 1:
                    root.after(16, reveal)

            reveal()

    root.after(80, open_player)
    result = 0
    if verify:
        deadline = time.monotonic() + 35

        def inspect():
            nonlocal result
            if host.state == 3 and host.position > 0:
                print('Reprodução VLC confirmada.', flush=True)
                host.close()
            elif host.state == 7 or time.monotonic() >= deadline:
                print(host.play_status.cget('text'), file=sys.stderr, flush=True)
                result = 1
                host.close()
            else:
                root.after(75, inspect)

        root.after(100, inspect)
    root.mainloop()
    return result


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1], '--verify-native' in sys.argv[2:]))
