const TMDB_API = 'https://api.themoviedb.org/3';
const IMG = 'https://image.tmdb.org/t/p/';

const publishable = [
  ...Object.values(JSON.parse(Deno.env.get('SUPABASE_PUBLISHABLE_KEYS') ?? '{}') as Record<string, string>),
  Deno.env.get('SUPABASE_ANON_KEY') ?? '',
].filter(Boolean);

const CORS_HEADERS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, OPTIONS',
  'Access-Control-Allow-Headers': 'apikey, authorization, content-type',
};

function json(body: unknown, status = 200, cache = false) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      ...CORS_HEADERS,
      ...(cache ? { 'Cache-Control': 'public, max-age=86400' } : {}),
    },
  });
}

async function tmdbGet(path: string, token: string) {
  const isBearer = token.includes('.');
  const url = isBearer
    ? `${TMDB_API}${path}`
    : `${TMDB_API}${path}${path.includes('?') ? '&' : '?'}api_key=${encodeURIComponent(token)}`;
  const res = await fetch(url, {
    signal: AbortSignal.timeout(10_000),
    headers: {
      Accept: 'application/json',
      ...(isBearer ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (!res.ok) throw new Error(`TMDB ${res.status}`);
  return await res.json();
}

function pickCert(entries: Array<{ iso_3166_1?: string; rating?: string; release_dates?: Array<{ certification?: string }> }> | undefined, isSeries: boolean) {
  if (!Array.isArray(entries)) return '';
  for (const country of ['BR', 'US']) {
    const match = entries.find(entry => entry?.iso_3166_1 === country);
    if (!match) continue;
    if (isSeries) {
      const value = (match.rating ?? '').trim();
      if (value) return value === 'L' ? 'Livre' : value;
    } else if (Array.isArray(match.release_dates)) {
      for (const item of match.release_dates) {
        const value = (item?.certification ?? '').trim();
        if (value) return value === 'L' ? 'Livre' : value;
      }
    }
  }
  return '';
}

Deno.serve(async request => {
  if (request.method === 'OPTIONS') return new Response(null, { status: 204, headers: CORS_HEADERS });
  if (request.method !== 'GET') return json({ error: 'Method not allowed' }, 405);
  const apikey = request.headers.get('apikey') ?? '';
  if (!apikey || !publishable.includes(apikey)) return json({ error: 'Unauthorized' }, 401);

  const token = (Deno.env.get('TMDB_READ_ACCESS_TOKEN') ?? '').trim();
  if (!token) return json({ error: 'TMDB token not configured' }, 503);

  const url = new URL(request.url);
  const title = (url.searchParams.get('title') ?? '').trim().slice(0, 140);
  const kind = url.searchParams.get('kind') === 'series' ? 'series' : 'film';
  const year = /^\d{4}$/.test(url.searchParams.get('year') ?? '') ? url.searchParams.get('year')! : '';
  const full = url.searchParams.get('full') === '1';
  if (!title) return json({}, 200, true);

  const media = kind === 'series' ? 'tv' : 'movie';
  try {
    const yearParam = year ? `&${kind === 'series' ? 'first_air_date_year' : 'year'}=${year}` : '';
    let search = await tmdbGet(`/search/${media}?query=${encodeURIComponent(title)}&language=pt-BR&include_adult=false${yearParam}`, token);
    if ((!search?.results || search.results.length === 0) && year) {
      search = await tmdbGet(`/search/${media}?query=${encodeURIComponent(title)}&language=pt-BR&include_adult=false`, token);
    }
    const hit = search?.results?.[0];
    if (!hit) return json({}, 200, true);

    const out: Record<string, unknown> = {};
    if (hit.poster_path) out.poster = `${IMG}w500${hit.poster_path}`;
    if (hit.backdrop_path) out.backdrop = `${IMG}w1280${hit.backdrop_path}`;
    if (hit.overview) out.overview = hit.overview;
    const release = hit[kind === 'series' ? 'first_air_date' : 'release_date'];
    if (typeof release === 'string' && release.length >= 4) out.year = release.slice(0, 4);
    if (hit.vote_count > 0 && hit.vote_average > 0) out.rating = Math.round(hit.vote_average * 10) / 10;

    if (full && hit.id) {
      const append = kind === 'series' ? 'content_ratings' : 'release_dates';
      const details = await tmdbGet(`/${media}/${hit.id}?language=pt-BR&append_to_response=${append}`, token);
      if (details.poster_path) out.poster = `${IMG}w500${details.poster_path}`;
      if (details.backdrop_path) out.backdrop = `${IMG}w1280${details.backdrop_path}`;
      if (details.overview) out.overview = details.overview;
      if (typeof details.runtime === 'number' && details.runtime > 0) {
        out.runtime = details.runtime >= 60 ? `${Math.floor(details.runtime / 60)}h ${details.runtime % 60}min` : `${details.runtime} min`;
      }
      if (Array.isArray(details.genres) && details.genres.length > 0) {
        out.genres = details.genres.slice(0, 3).map((g: { name?: string }) => g?.name).filter(Boolean);
      }
      const cert = pickCert(kind === 'series' ? details.content_ratings?.results : details.release_dates?.results, kind === 'series');
      if (cert) out.certification = cert;
    }
    return json(out, 200, true);
  } catch {
    return json({ error: 'TMDB lookup failed' }, 502);
  }
});
