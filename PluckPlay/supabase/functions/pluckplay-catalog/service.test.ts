import assert from 'node:assert/strict';
import test from 'node:test';
import { createService } from './service.ts';

const revision = '1'.repeat(64);
const first = 'ab'.padEnd(40, '1');
const second = 'ab'.padEnd(40, '2');
const missing = 'ab'.padEnd(40, '3');
const identity = ['c'.repeat(40), 'movie', 'Toy Story 4', '2019', ''];
const key = 'sb_publishable_fixture';
const base = 'https://project.example/functions/v1/pluckplay-catalog';
const catalog = '/catalogo.json.gz';
const get = (path: string, extra = {}) => new Request(base + path, { headers: { apikey: key, ...extra } });

test('gates the catalog and honors its revision ETag', async () => {
  let calls = 0;
  const app = createService({ origin: 'https://project.example', serviceKey: 'fixture', keys: [key], tmdb: () => '' },
    async (input) => {
      calls++;
      const path = String(input);
      if (path.endsWith('/current.json')) return Response.json({ revision, entries: 2 });
      assert.ok(path.endsWith(`/${revision}${catalog}`));
      return new Response('fake gzip');
    });
  assert.equal((await app(new Request(base + catalog))).status, 401);
  assert.equal(calls, 0);
  const download = await app(get(catalog));
  assert.equal(download.headers.get('Content-Type'), 'application/gzip');
  assert.equal(await download.text(), 'fake gzip');
  assert.equal((await app(get(catalog, { 'If-None-Match': `"${revision}"` }))).status, 304);
  assert.equal(calls, 2);
});

test('status only reports whether the secret is configured', async () => {
  const app = createService({ origin: 'https://project.example', serviceKey: 'fixture', keys: [key],
    tmdb: () => 'fixture-secret-value' }, async () => { throw new Error('Status should not access the network.'); });
  assert.equal((await app(new Request(base + '/status'))).status, 401);
  const response = await app(get('/status'));
  assert.equal(response.headers.get('Cache-Control'), 'no-store');
  assert.deepEqual(await response.json(), { metadataConfigured: true });
});

test('shares cover metadata across versions and looks up the full record separately', async () => {
  const rows = new Map<number, unknown>();
  let searches = 0;
  const tmdb = { id: 99, title: 'Toy Story 4', release_date: '2019-06-19', overview: 'Sinopse',
    poster_path: '/poster.jpg', vote_average: 7.4, vote_count: 11 };
  const app = createService({ origin: 'https://project.example', serviceKey: 'fixture', keys: [key], tmdb: () => 'fixture' },
    async (input, init) => {
      const url = new URL(String(input));
      if (url.pathname === '/rest/v1/pluckplay_titles') return Response.json([]);
      if (url.pathname.endsWith('/current.json')) return Response.json({ revision, entries: 2 });
      if (url.pathname.endsWith('/index/ab.json')) return Response.json({ [first]: identity, [second]: identity });
      if (url.pathname === '/3/search/movie') {
        searches++;
        return Response.json({ results: [tmdb] });
      }
      if (url.pathname === '/3/movie/99') return Response.json({ ...tmdb, runtime: 100, genres: [{ name: 'Animação' }] });
      assert.equal(url.pathname, '/rest/v1/pluckplay_metadata');
      if (init?.method === 'POST') {
        const row = JSON.parse(String(init.body));
        rows.set(row.mode, row.payload);
        return new Response(null, { status: 201 });
      }
      const minimum = Number(url.searchParams.get('mode')?.split('.').at(-1));
      const row = rows.get(1) ?? rows.get(minimum);
      return Response.json(row ? [{ payload: row }] : []);
    });
  const metadata = (id: string, full = 0) => app(get(`/metadata/${id}?detail=${full}`));
  assert.equal((await (await metadata(first)).json()).poster, 'https://image.tmdb.org/t/p/w500/poster.jpg');
  assert.deepEqual(await (await metadata(second)).json(), { media: 'movie', poster: 'https://image.tmdb.org/t/p/w500/poster.jpg' });
  assert.deepEqual(await (await metadata(missing)).json(), {});
  assert.equal(searches, 1);
  const full = await (await metadata(first, 1)).json();
  assert.equal(full.runtime, 100);
  assert.equal(full.votes, 11);
  assert.deepEqual(full.genres, ['Animação']);
  assert.equal((await (await metadata(second, 1)).json()).overview, 'Sinopse');
  assert.equal(searches, 2);
});
