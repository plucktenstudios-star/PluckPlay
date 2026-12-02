"""Index equivalent film editions without rewriting existing catalog rows."""
from classification import words
from tmdb import split_editions


ACTIVE = '(personal=1 OR official=1)'
RESOLUTIONS = (('4K', {'4K', 'UHD', '2160P'}), ('1080p', {'FHD', '1080P'}),
               ('720p', {'HD', '720P'}), ('480p', {'SD', '480P'}))


def version_labels(name):
    _, markers = split_editions(name)
    tags = set(markers)
    quality = next((quality for quality, names in RESOLUTIONS if tags & names), '')
    video = 'Dolby Vision' if tags & {'DV', 'DOLBY VISION'} else next(
        (tag for tag in ('HDR10+', 'HDR10', 'HDR', 'HYBRID') if tag in tags), '')
    language = ('Legendado' if tags & {'L', 'LEG', 'LEGENDADO'} else
                'Dublado' if tags & {'DUB', 'DUBLADO'} else
                'Áudio duplo' if tags & {'DUAL', 'DUAL ÁUDIO', 'MULTI'} else '')
    return [value for value in (quality, video, language) if value]


class FilmIndex:
    def __init__(self, connection):
        self.connection = connection
        self.signature = None
        self.data_version = None

    def prepare(self):
        connection = self.connection
        version = connection.execute('PRAGMA data_version').fetchone()[0]
        if self.signature is not None and self.data_version == version:
            return
        signature = tuple(connection.execute(f"SELECT count(*),max(id),max(added) FROM media WHERE kind='Filmes' AND {ACTIVE}").fetchone())
        self.data_version = version
        if self.signature == signature:
            return
        records, editions = {}, []
        for row in connection.execute(f"SELECT id,name FROM media WHERE kind='Filmes' AND {ACTIVE} ORDER BY id"):
            title = split_editions(row['name'])[0] or row['name']
            identity = words(title).strip() or title.casefold()
            representative = records.setdefault(identity, (row['id'], title))[0]
            editions.append((row['id'], representative))
        with connection:
            connection.execute('DROP TABLE IF EXISTS temp.pp_film_editions')
            connection.execute('DROP TABLE IF EXISTS temp.pp_films')
            connection.execute('CREATE TEMP TABLE pp_films (id INTEGER PRIMARY KEY, title TEXT NOT NULL)')
            connection.execute('CREATE TEMP TABLE pp_film_editions (id INTEGER PRIMARY KEY, film_id INTEGER NOT NULL)')
            connection.executemany('INSERT INTO pp_films VALUES (?, ?)', records.values())
            connection.executemany('INSERT INTO pp_film_editions VALUES (?, ?)', editions)
            connection.execute('CREATE INDEX temp.pp_film_editions_group ON pp_film_editions(film_id,id)')
        self.signature = signature

    def group(self, edition_id):
        self.prepare()
        return self.connection.execute('''SELECT f.* FROM pp_film_editions e JOIN pp_films f ON f.id=e.film_id
            WHERE e.id=?''', (edition_id,)).fetchone()

    def editions(self, film_id):
        return self.connection.execute('''SELECT m.* FROM pp_film_editions e JOIN media m USING(id)
            WHERE e.film_id=? ORDER BY m.id''', (film_id,)).fetchall()
