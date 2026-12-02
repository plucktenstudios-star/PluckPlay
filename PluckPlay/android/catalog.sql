CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    norm TEXT NOT NULL,
    grp TEXT NOT NULL,
    kind INTEGER NOT NULL,
    show TEXT NOT NULL,
    ord INTEGER NOT NULL,
    url TEXT NOT NULL UNIQUE,
    agent TEXT NOT NULL,
    referrer TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS media_browse ON media(kind, norm, id);
CREATE INDEX IF NOT EXISTS media_group ON media(kind, grp, norm, id);
CREATE INDEX IF NOT EXISTS episodes ON media(show, grp, ord, id) WHERE kind=2;
CREATE TABLE IF NOT EXISTS shows (
    title TEXT NOT NULL,
    norm TEXT NOT NULL,
    grp TEXT NOT NULL,
    PRIMARY KEY(norm, grp)
);
CREATE TABLE IF NOT EXISTS totals (kind INTEGER PRIMARY KEY, total INTEGER NOT NULL);
