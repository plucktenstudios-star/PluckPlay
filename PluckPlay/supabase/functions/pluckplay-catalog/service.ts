type Content = Record<string, unknown>;
type Stream = [key: string, kind: 'movie' | 'tv', title: string, year: string, alternate: string];
type Manifest = { revision: string; entries: number };
type Options = { origin: string; serviceKey: string; keys: string[]; tmdb: () => string };

const streamPath = /^\/metadata\/([a-f0-9]{40})$/;
const imagePath = /^\/[\w-]+\.(?:jpg|jpeg|png|webp)$/i;
const days = 86_400_000;
const pending = 'Catálogo ainda não publicado.';

function json(value: Content, status = 200, cache = 'no-store') {
  return Response.json(value, { status, headers: { 'Cache-Control': cache, Vary: 'apikey', 'X-Content-Type-Options': 'nosniff' } });
}

function image(value: unknown, size: string) {
  return typeof value === 'string' && imagePath.test(value) ? `https://image.tmdb.org/t/p/${size}${value}` : '';
}

function normalize(value: unknown) {
  return typeof value === 'string' ? value.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')
    .replace(/[^\p{L}\p{N}]+/gu, ' ').trim() : '';
}

function records(value: unknown): Content[] {
  return Array.isArray(value) ? value.filter((item) => item && typeof item === 'object') : [];
}

function names(value: unknown) {
  return records(value).slice(0, 25).map((item) => item.name);
}

function certificate(movie: boolean, items: unknown) {
  for (const code of ['BR', 'US']) {
    const region = records(items).find((entry) => entry.iso_3166_1 === code);
    const rating = movie ? records(region?.release_dates).find((entry) => entry.certification)?.certification : region?.rating;
    if (rating) return rating;
  }
  return '';
}

function details(data: Content, kind: Stream[1], full: boolean): Content {
  const movie = kind === 'movie';
  const common = {
    media: kind, id: data.id, title: data[movie ? 'title' : 'name'],
    release: data[movie ? 'release_date' : 'first_air_date'], overview: data.overview,
    poster: image(data.poster_path, 'w500'), backdrop: image(data.backdrop_path, 'w1280'),
    rating: data.vote_average, votes: data.vote_count,
  };
  if (!full) return common;
  const ratings = data[movie ? 'release_dates' : 'content_ratings'] as Content | undefined;
  const credits = data.credits as Content | undefined;
  const crew = records(credits?.crew);
  return {
    ...common, original: data[movie ? 'original_title' : 'original_name'], tagline: data.tagline,
    runtime: movie ? data.runtime : (Array.isArray(data.episode_run_time) ? data.episode_run_time[0] : 0),
    certificate: certificate(movie, ratings?.results), genres: names(data.genres), studios: names(data.production_companies),
    countries: names(data.production_countries), languages: names(data.spoken_languages), networks: names(data.networks),
    language: data.original_language, status: data.status, collection: (data.belongs_to_collection as Content | undefined)?.name,
    directors: names(crew.filter((entry) => entry.job === 'Director')),
    writers: names(crew.filter((entry) => ['Writer', 'Screenplay', 'Story'].includes(String(entry.job)))),
    creators: names(data.created_by), last_air_date: data.last_air_date, episodes: data.number_of_episodes,
    season_count: data.number_of_seasons, imdb: (data.external_ids as Content | undefined)?.imdb_id ?? data.imdb_id,
    cast: records(credits?.cast).slice(0, 24).map((entry) => ({
      name: entry.name, role: entry.character, photo: image(entry.profile_path, 'w185'),
    })),
    seasons: records(data.seasons).slice(0, 35).map((entry) => ({
      number: entry.season_number, episodes: entry.episode_count, name: entry.name, air: entry.air_date,
      poster: image(entry.poster_path, 'w342'),
    })),
    videos: records((data.videos as Content | undefined)?.results).filter((entry) => entry.site === 'YouTube' &&
      ['Trailer', 'Teaser'].includes(String(entry.type))).slice(0, 12).map(({ key, name, type }) => ({ key, name, type })),
  };
}

export function createService(options: Options, request = fetch) {
  const projects = new Map<string, { value: Record<string, Stream>; until: number }>();
  const resolving = new Map<string, Promise<Content>>();
  let current: { value: Manifest | null; until: number } | undefined;
  const serviceHeaders: Record<string, string> = { apikey: options.serviceKey };
  if (!options.serviceKey.startsWith('sb_secret_')) serviceHeaders.Authorization = `Bearer ${options.serviceKey}`;

  function call(path: string, init?: RequestInit) {
    return request(`${options.origin}${path}`, { redirect: 'error', signal: AbortSignal.timeout(6000), ...init });
  }

  function storage(path: string, timeout = 6000) {
    return call(`/storage/v1/object/authenticated/pluckplay-library/${path}`, {
      headers: serviceHeaders, signal: AbortSignal.timeout(timeout),
    });
  }

  async function manifest() {
    if (current && current.until > Date.now()) return current.value;
    const response = await storage('current.json');
    let value: Manifest | null = null;
    if (response.ok) {
      const candidate = await response.json() as Manifest;
      if (/^[a-f0-9]{64}$/.test(candidate.revision) && Number.isSafeInteger(candidate.entries) && candidate.entries > 0) value = candidate;
    } else if (![400, 404].includes(response.status)) throw new Error('storage');
    current = { value, until: Date.now() + 15_000 };
    return value;
  }

  async function identity(revision: string, id: string) {
    const path = `${revision}/index/${id.slice(0, 2)}.json`;
    let shard = projects.get(path);
    if (!shard || Date.now() > shard.until) {
      const response = await storage(path);
      if ([400, 404].includes(response.status)) return undefined;
      if (!response.ok) throw new Error('storage');
      shard = { value: await response.json(), until: Date.now() + 300_000 };
      projects.delete(path);
      if (projects.size >= 12) projects.delete(projects.keys().next().value!);
      projects.set(path, shard);
    }
    return shard.value[id];
  }

  async function tmdb(path: string, query: Record<string, string>, token: string): Promise<Content> {
    const args = new URLSearchParams({ language: 'pt-BR', ...query });
    const result = await request(`https://api.themoviedb.org/3${path}?${args}`, {
      headers: { Authorization: `Bearer ${token}` }, redirect: 'error', signal: AbortSignal.timeout(4000),
    });
    if (result.status === 404) return {};
    if (!result.ok) throw new Error('tmdb');
    return result.json();
  }

  async function resolve(ref: Stream, full: boolean): Promise<Content> {
    const [key, kind, title, year, alternate] = ref;
    const mode = full ? 1 : 0;
    const url = '/rest/v1/pluckplay_metadata';
    const cache = await call(`${url}?select=payload&key=eq.${key}&mode=gte.${mode}&valid_until=gt.now&order=mode.desc&limit=1`, { headers: serviceHeaders });
    if (!cache.ok) throw new Error('cache');
    const rows = await cache.json() as { payload: Content }[];
    if (rows.length) return rows[0].payload;
    const token = options.tmdb().trim();
    if (!token) throw new Error('tmdb');
    const movie = kind === 'movie';
    async function match(text: string, date: string) {
      const query: Record<string, string> = { query: text, include_adult: 'false' };
      if (date) query[movie ? 'year' : 'first_air_date_year'] = date;
      const results = records((await tmdb(`/search/${kind}`, query, token)).results);
      const key = normalize(text);
      const matches = new Map(results.filter((item) => Number.isSafeInteger(item.id) &&
        [item[movie ? 'title' : 'name'], item[movie ? 'original_title' : 'original_name']].some((name) => normalize(name) === key) &&
        (!date || String(item[movie ? 'release_date' : 'first_air_date']).startsWith(date)))
        .map((item) => [item.id, item]));
      return matches.size === 1 ? matches.values().next().value : undefined;
    }
    const matchRow = await match(title, year) ?? (alternate ? await match(alternate, '') : undefined);
    const fresh = full && matchRow ? await tmdb(`/${kind}/${matchRow.id}`, {
      append_to_response: `credits,videos,external_ids,${movie ? 'release_dates' : 'content_ratings'}`,
    }, token) : matchRow;
    const payload = fresh?.id ? details(fresh, kind, full) : {};
    if (new TextEncoder().encode(JSON.stringify(payload)).length > 32000) {
      delete payload.cast;
      delete payload.seasons;
      delete payload.videos;
    }
    const saved = await call(`${url}?on_conflict=key,mode`, {
      method: 'POST', headers: { ...serviceHeaders, 'Content-Type': 'application/json', Prefer: 'resolution=merge-duplicates,return=minimal' },
      body: JSON.stringify({ key, mode, payload, valid_until: new Date(Date.now() + (fresh?.id ? 30 : 3) * days) }),
    });
    if (!saved.ok) throw new Error('cache');
    return payload;
  }

  return async (incoming: Request) => {
    if (incoming.method !== 'GET') return json({ error: 'Método indisponível.' }, 405);
    const key = incoming.headers.get('apikey');
    if (!key || !options.keys.includes(key)) return json({ error: 'Chave pública do aplicativo inválida.' }, 401);
    const url = new URL(incoming.url);
    const path = url.pathname.replace(/^\/(?:functions\/v1\/)?pluckplay-catalog(?=\/|$)/, '') || '/';
    if (path === '/status') return json({ metadataConfigured: Boolean(options.tmdb().trim()) });
    const match = streamPath.exec(path);
    if (path !== '/catalogo.json.gz' && !match) return json({ error: 'Endereço inválido.' }, 404);
    try {
      if (!match) {
        const release = await manifest();
        if (!release) return json({ error: pending }, 503);
        const etag = `"${release.revision}"`;
        const headers = { 'Content-Type': 'application/gzip', 'Cache-Control': 'public, max-age=15', ETag: etag, Vary: 'apikey' };
        if (incoming.headers.get('If-None-Match') === etag) return new Response(null, { status: 304, headers });
        const stored = await storage(`${release.revision}/catalogo.json.gz`, 45000);
        if (!stored.ok) throw new Error('storage');
        return new Response(stored.body, { headers });
      }
      const source = await call(`/rest/v1/pluckplay_titles?select=identity&id=eq.${match[1]}&limit=1`, { headers: serviceHeaders });
      let ref: Stream | undefined;
      if (source.ok) {
        const [row] = await source.json() as { identity?: Stream }[];
        ref = row?.identity;
      }
      if (!ref) {
        const release = await manifest();
        if (release) ref = await identity(release.revision, match[1]);
      }
      if (!ref) return json({}, 200, 'public, max-age=300');
      const full = url.searchParams.get('detail') === '1';
      const lookupKey = `${ref[0]}:${Number(full)}`;
      let task = resolving.get(lookupKey);
      if (!task) {
        task = resolve(ref, full).finally(() => resolving.delete(lookupKey));
        resolving.set(lookupKey, task);
      }
      const payload = await task;
      const result = full ? payload : (payload.poster ? { media: payload.media, poster: payload.poster } : {});
      return json(result, 200, 'public, max-age=900');
    } catch {
      return json({ error: 'Catálogo ou metadados temporariamente indisponíveis.' }, 503);
    }
  };
}
