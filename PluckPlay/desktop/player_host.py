"""Open the existing native VLC view from the Electron shell."""
import sys
import time
import tkinter as tk

from service import database

import pluckplay


class PlayerHost(pluckplay.App):
    def check_catalog_periodically(self):
        pass  # The desktop catalog service owns synchronization.

    def start_updater(self):
        pass  # The native helper only plays media.

    def leave_player(self):
        self.close()


def main(action, verify=False):
    root = tk.Tk()
    root.withdraw()
    if verify:
        root.attributes('-alpha', 0)
    host = PlayerHost(root, database())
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

    root.after(80, open_player)
    result = 0
    if verify:
        deadline = time.monotonic() + 16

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
