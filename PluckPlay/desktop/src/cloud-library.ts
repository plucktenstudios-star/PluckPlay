import { demonstration, folded, type Library, type Title, type TitleMetadata, type Episode, type Query } from './library'

type Transport = (path: string) => Promise<unknown>
type Card = Title & { seasonNumbers?: number[] }
type Row = { card: Card; category: string }
const cacheKey = 'pluckplay-cloud-cache-v1'
const freshness = 10 * 60 * 1000
const pageSize = 24

function read<T>(key: string, fallback: T): T {
  try { return JSON.parse(localStorage.getItem(key) ?? 'null') ?? fallback } catch { return fallback }
}

function save(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* Browsing also works without disk cache. */ }
}

export function cloudLibrary(transport: Transport): Library & {
  enrichTitle(id: string, full: boolean): Promise<TitleMetadata>
} {
  type Cached = Record<string, { time: number; body: unknown }>
  const cache = read<Cached>(cacheKey, {})
  const pending = new Map<string, Promise<unknown>>()
  const saved = () => read<string[]>('pluckplay-cloud-saved', [])
  const isId = (id: string) => /^[a-f0-9]{40}$/.test(id)
  const withFavorite = (card: Card, ids = saved()) => ({ ...card, favorite: ids.includes(card.id) })

  async function request<T>(path: string): Promise<T> {
    const cached = cache[path]
    if (cached && Date.now() - cached.time < freshness) return cached.body as T
    let task = pending.get(path)
    if (!task) {
      task = transport(path).then(body => {
        cache[path] = { time: Date.now(), body }
        const keys = Object.keys(cache).sort((a, b) => cache[a].time - cache[b].time)
        for (const key of keys.slice(0, Math.max(0, keys.length - 42))) delete cache[key]
        save(cacheKey, cache)
        return body
      }).finally(() => pending.delete(path))
      pending.set(path, task)
    }
    try { return await task as T } catch (error) {
      if (cached) return cached.body as T
      throw error
    }
  }

  function get<T>(table: 'titles' | 'episodes' | 'categories', params: Record<string, string>) {
    return request<T>(`/rest/v1/pluckplay_${table}?${new URLSearchParams(params)}`)
  }

  function films(params: Record<string, string>) {
    return get<Row[]>('titles', { select: 'card,category', order: 'priority.desc,id.asc', ...params })
  }

  async function genres(kind?: Title['kind']) {
    const rows = await get<{ name: string }[]>('categories', { select: 'name', order: 'name.asc', limit: '70',
      ...(kind ? { kind: `eq.${kind}` } : {}) })
    return [...new Set(rows.map(row => row.name))]
  }

  return {
    ...demonstration,
    async home() {
      const [movieRows, seriesRows, categories] = await Promise.all([
        films({ kind: 'eq.film', limit: '18' }), films({ kind: 'eq.series', limit: '8' }), genres('film'),
      ])
      const movie = movieRows.map(row => withFavorite(row.card))
      const series = seriesRows.map(row => withFavorite(row.card))
      return { features: movie.filter(item => item.backdrop || item.poster).slice(0, 3).concat(movie).slice(0, 3),
        films: movie.slice(6), series, around: movie.slice(3, 9), watching: [], genres: categories.slice(0, 16) }
    },
    async list(query: Query) {
      const limit = Math.max(1, Math.min(pageSize, query.limit))
      const offset = Math.max(0, query.offset)
      const terms = folded(query.term ?? '').replace(/[^\p{L}\p{N} ]/gu, ' ').trim().slice(0, 90)
      const mine = query.mine ? saved().filter(isId) : undefined
      if (mine && !mine.length) return { items: [], more: false }
      const category = query.genre?.replaceAll('\\', '\\\\').replaceAll('"', '\\"')
      const rows = await films({ offset: String(offset), limit: String(limit + 1),
        ...(query.kind ? { kind: `eq.${query.kind}` } : {}), ...(category ? { category: `eq."${category}"` } : {}),
        ...(terms ? { search: `ilike.*${terms}*` } : {}), ...(mine ? { id: `in.(${mine.join(',')})` } : {}),
      })
      return { items: rows.slice(0, limit).map(row => withFavorite(row.card)), more: rows.length > limit }
    },
    genres,
    async detail(id) {
      if (!isId(id)) throw new Error('Título inválido.')
      const [row] = await films({ id: `eq.${id}`, limit: '1' })
      if (!row) throw new Error('Título indisponível.')
      const related = await films({ kind: `eq.${row.card.kind}`, id: `neq.${id}`, limit: '10',
        category: `eq."${row.category.replaceAll('\\', '\\\\').replaceAll('"', '\\"')}"` })
      const seasons = (row.card.seasonNumbers ?? []).map(number => ({ number, name: `Temporada ${number}`, episodes: [] }))
      return { title: withFavorite(row.card), related: related.map(item => withFavorite(item.card)), seasons }
    },
    async episodes(id, season, offset) {
      if (!isId(id) || !Number.isInteger(season) || !Number.isInteger(offset) || offset < 0)
        throw new Error('Episódios indisponíveis.')
      const rows = await get<Episode[]>('episodes', { title_id: `eq.${id}`, season: `eq.${season}`,
        select: 'id,title', order: 'number.asc,id.asc', offset: String(offset), limit: String(pageSize + 1) })
      return { items: rows.slice(0, pageSize), more: rows.length > pageSize }
    },
    async favorite(id) {
      if (!isId(id)) throw new Error('Título inválido.')
      const current = new Set(saved())
      if (current.has(id)) current.delete(id); else current.add(id)
      save('pluckplay-cloud-saved', [...current])
      return current.has(id)
    },
    async enrichTitle(id, full) {
      if (!isId(id)) return {}
      const item = await request<Record<string, unknown>>(`/functions/v1/pluckplay-catalog/metadata/${id}?detail=${Number(full)}`)
      const result: TitleMetadata = {}
      for (const field of ['poster', 'backdrop', 'overview', 'title'] as const) {
        const value = item[field]
        if (typeof value === 'string' && value) result[field] = value
      }
      if (typeof item.release === 'string') result.year = item.release.slice(0, 4)
      if (typeof item.rating === 'number' && typeof item.votes === 'number' && item.votes > 0) result.rating = item.rating
      if (typeof item.certificate === 'string') result.certification = item.certificate
      if (typeof item.runtime === 'number' && item.runtime > 0) result.runtime = `${item.runtime} min`
      if (Array.isArray(item.genres)) result.genres = item.genres.filter((value): value is string => typeof value === 'string')
      return result
    },
  }
}

let lookup: ((id: string, full: boolean) => Promise<TitleMetadata>) | undefined
export function setCloudLookup(next: typeof lookup) { lookup = next }
export function cloudLookup() { return lookup }

export function androidCatalogTransport(bridge: (id: number, path: string) => void): Transport {
  let sequence = 0
  const requests = new Map<number, (body: string | null) => void>()
  window.addEventListener('pluckplay:catalog', event => {
    const { id, body } = (event as CustomEvent<{ id: number; body: string | null }>).detail
    requests.get(id)?.(body)
  })
  return path => new Promise((resolve, reject) => {
    const id = ++sequence
    const timeout = window.setTimeout(() => { requests.delete(id); reject(new Error('A consulta demorou.')) }, 20_000)
    requests.set(id, body => {
      requests.delete(id)
      window.clearTimeout(timeout)
      try {
        if (body === null) throw new Error('Catálogo indisponível.')
        resolve(JSON.parse(body))
      } catch (error) { reject(error) }
    })
    try { bridge(id, path) } catch (error) { window.clearTimeout(timeout); requests.delete(id); reject(error) }
  })
}
