"""Entry point for the two roles of the bundled Windows executable."""
import sys


def main():
    if sys.argv[1:] == ['catalog']:
        from service import serve
        serve()
        return 0
    if len(sys.argv) >= 3 and sys.argv[1] == 'player':
        from player_host import main as open_player
        return open_player(sys.argv[2], '--verify-native' in sys.argv[3:])
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
