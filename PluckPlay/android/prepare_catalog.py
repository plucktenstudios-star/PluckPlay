import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import catalog
from classification import normalize

EPISODE = re.compile(r'\bS(\d{1,3})[\s._-]*E(\d{1,4})\b', re.I)
KINDS = {'Filmes': 1, 'Séries': 2, 'TV ao vivo': 3}


def build(playlist, output):
    with closing(sqlite3.connect(output)) as db, db:
        db.executescript((HERE / 'catalog.sql').read_text(encoding='utf-8'))
        batch = []
        shows = {}
        with playlist.open('rb') as stream:
            for name, group, kind, url, _, agent, referrer, *_ in catalog.read_entries(stream, playlist, str(playlist)):
                if not catalog.valid_web(url):
                    continue
                show, order = '', 0
                if kind == 'Séries':
                    match = EPISODE.search(name)
                    title = (name[:match.start()].rstrip(' -:._|') or name) if match else name
                    show = normalize(title) or title.lower()
                    shows.setdefault((show, group), title)
                    if match:
                        order = int(match[1]) * 10_000 + int(match[2])
                batch.append((name, normalize(name), group, KINDS[kind], show, order, url, agent, referrer))
                if len(batch) >= 2500:
                    insert(db, batch)
                    batch.clear()
        insert(db, batch)
        db.executemany('INSERT INTO shows VALUES (?,?,?)', ((title, norm, group) for (norm, group), title in shows.items()))
        db.execute('DELETE FROM shows WHERE NOT EXISTS (SELECT 1 FROM media WHERE kind=2 AND show=shows.norm AND grp=shows.grp)')
        db.execute('INSERT INTO totals SELECT kind,count(*) FROM media GROUP BY kind')
        totals = dict(db.execute('SELECT kind,total FROM totals'))
        if not totals:
            raise ValueError('O arquivo M3U não contém transmissões HTTP ou HTTPS.')
        print(f'{totals.get(1, 0)} filmes, {totals.get(2, 0)} episódios, {totals.get(3, 0)} canais.', flush=True)


def insert(db, batch):
    db.executemany('INSERT OR IGNORE INTO media(title,norm,grp,kind,show,ord,url,agent,referrer) VALUES (?,?,?,?,?,?,?,?,?)',
                   batch)
