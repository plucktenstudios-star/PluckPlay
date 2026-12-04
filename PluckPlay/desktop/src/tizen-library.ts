import type { Detail, Episode, FilmVersion, Home, Kind, Library, PlaybackSettings, Query, Season, Title, TitleMetadata } from './library'

const SUPABASE_ORIGIN = 'https://owslvysogpudchvhrafh.supabase.co'
const DB_NAME = 'pluckplay-tizen'
const DB_VERSION = 1

const EPISODE_TAG = /\b(?:S(\d{1,2})\s*E(\d{1,4})|T(\d{1,2})\s*E(\d{1,4})|(\d{1,2})x(\d{1,4}))\b/i
const SUFFIX_RE = /(?:\s*[\[(](?:2160p|1080p|720p|480p|4K|UHD|FHD|HD|SD|HDR(?:10\+?)?|DV|DUAL|MULTI|DUBLADO|LEGENDADO|LAN[CÇ]AMENTO|CAM|HDCAM|TS|HDTS|TC|NACIONAL|EXTENDED|UNRATED|IMAX|3D|WEB[ .-]?(?:DL|RIP)|BLU[ .-]?RAY|BDRIP|x26[45]|HEVC|MKV|MP4|AVI|L|LEG|DUB)[\])]\s*|\s+(?:2160p|1080p|720p|480p|4K|UHD|FHD|HD|SD|DUBLADO|LEGENDADO|LAN[CÇ]AMENTO|LEG|DUB))$/i
const EXTRA_BRACKET_RE = /\s*\[(?!(?:18|19|20)\d{2}\])[^\[\]]{2,28}\]\s*$/
const YEAR_RE = /(?:\s*[\[(](18\d{2}|19\d{2}|20\d{2})[\])]\s*|\s+(18\d{2}|19\d{2}|20\d{2}))$/

interface MediaRow {
  id?: number
  playlist: string
  title: string
  norm: string
  filmKey: string
  group: string
  kind: Kind
  showId: number
  season: number
  episode: number
  url: string
  logo: string
}

interface ShowRow {
  id?: number
  playlist: string
  key: string
  title: string
  norm: string
  group: string
  logo: string
}

interface ProgressRow {
  id: string
  position: number
  duration: number
  updated: number
}

export interface PlayableStream {
  id: string
  title: string
  url: string
  live: boolean
  position: number
}

function fold(value: string): string {
  return value
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
}

export function cleanTmdbQuery(raw: string): { title: string; year: string } {
  let title = (raw || '').trim()
  for (let i = 0; i < 6; i++) {
    const m = SUFFIX_RE.exec(title)
    if (m) {
      title = title.slice(0, m.index).replace(/[\s._|-]+$/, '').trim()
      continue
    }
    const extra = EXTRA_BRACKET_RE.exec(title)
    if (!extra) break
    title = title.slice(0, extra.index).replace(/[\s._|-]+$/, '').trim()
  }
  let year = ''
  const ym = YEAR_RE.exec(title)
  if (ym) {
    year = ym[1] || ym[2] || ''
    title = title.slice(0, ym.index).replace(/[\s._|-]+$/, '').trim()
  }
  return { title: title || raw.trim(), year }
}

function versionLabels(rawTitle: string): string[] {
  const upper = (rawTitle || '').toUpperCase()
  const labels: string[] = []
  if (upper.includes('4K') || upper.includes('UHD') || upper.includes('2160P')) labels.push('4K')
  else if (upper.includes('1080P') || upper.includes('FHD')) labels.push('1080p')
  else if (upper.includes('720P') || upper.includes('[HD]') || upper.includes('(HD)')) labels.push('720p')
  else if (upper.includes('480P') || upper.includes('[SD]') || upper.includes('(SD)')) labels.push('480p')
  if (upper.includes('DOLBY VISION') || upper.includes('[DV]') || upper.includes('(DV)')) labels.push('Dolby Vision')
  else if (upper.includes('HDR10+')) labels.push('HDR10+')
  else if (upper.includes('HDR10')) labels.push('HDR10')
  else if (upper.includes('HDR')) labels.push('HDR')
  if (upper.includes('[L]') || upper.includes('(L)') || upper.includes('LEGENDADO') || upper.includes('[LEG]') || upper.includes('(LEG)')) labels.push('Legendado')
  else if (upper.includes('DUBLADO') || upper.includes('[DUB]') || upper.includes('(DUB)')) labels.push('Dublado')
  else if (upper.includes('DUAL') || upper.includes('MULTI')) labels.push('Áudio duplo')
  if (!labels.length) labels.push('Padrão')
  return labels
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains('playlists')) db.createObjectStore('playlists', { keyPath: 'source' })
      if (!db.objectStoreNames.contains('shows')) {
        const shows = db.createObjectStore('shows', { keyPath: 'id', autoIncrement: true })
        shows.createIndex('key', 'key', { unique: false })
      }
      if (!db.objectStoreNames.contains('media')) {
        const media = db.createObjectStore('media', { keyPath: 'id', autoIncrement: true })
        media.createIndex('kind', 'kind', { unique: false })
        media.createIndex('showId', 'showId', { unique: false })
        media.createIndex('filmKey', 'filmKey', { unique: false })
      }
      if (!db.objectStoreNames.contains('favorites')) db.createObjectStore('favorites', { keyPath: 'id' })
      if (!db.objectStoreNames.contains('progress')) db.createObjectStore('progress', { keyPath: 'id' })
      if (!db.objectStoreNames.contains('tmdb')) db.createObjectStore('tmdb', { keyPath: 'cacheKey' })
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

function txDone(tx: IDBTransaction): Promise<void> {
  return new Promise((resolve, reject) => {
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error)
    tx.onabort = () => reject(tx.error)
  })
}

function getAll<T>(store: IDBObjectStore): Promise<T[]> {
  return new Promise((resolve, reject) => {
    const req = store.getAll()
    req.onsuccess = () => resolve((req.result || []) as T[])
    req.onerror = () => reject(req.error)
  })
}

function getOne<T>(store: IDBObjectStore, key: IDBValidKey): Promise<T | undefined> {
  return new Promise((resolve, reject) => {
    const req = store.get(key)
    req.onsuccess = () => resolve(req.result as T | undefined)
    req.onerror = () => reject(req.error)
  })
}

function classify(url: string, title: string, group: string): Kind {
  const lowerUrl = url.toLowerCase()
  const grp = fold(group)
  if (EPISODE_TAG.test(title) || grp.includes('serie') || grp.includes('novela') || grp.includes('dorama')) return 'series'
  if (lowerUrl.includes('/movie/') || /\.(mp4|mkv|avi|mov|m4v|webm)(\?|$)/i.test(lowerUrl) || grp.includes('filme') || grp.includes('vod')) return 'film'
  if (lowerUrl.includes('/series/')) return 'series'
  return 'live'
}

export type TizenLibrary = Library & {
  enrichTitle: (id: string, full: boolean) => Promise<TitleMetadata>
  clear: () => Promise<string>
  saveProgress: (id: string, position: number, duration: number) => Promise<void>
}

export function tizenLibrary(
  publishableKey: string,
  onPlay: (stream: PlayableStream) => void,
  fetchText?: (url: string) => Promise<string>,
): TizenLibrary {
  const dbPromise = openDb()

  async function downloadText(url: string): Promise<string> {
    if (fetchText) return fetchText(url)
    const res = await fetch(url)
    if (!res.ok) throw new Error('Não foi possível baixar a playlist.')
    return res.text()
  }

  async function importM3uText(source: string, text: string): Promise<string> {
    const db = await dbPromise
    const lines = text.split(/\r?\n/)
    const parsed: Array<{ title: string; group: string; logo: string; url: string }> = []
    let title = '', group = '', logo = ''
    for (const raw of lines) {
      const line = raw.trim()
      if (!line) continue
      if (line.startsWith('#EXTINF:')) {
        const comma = line.indexOf(',')
        const attrs = comma < 0 ? line : line.slice(0, comma)
        title = comma < 0 ? '' : line.slice(comma + 1).trim()
        group = ''
        logo = ''
        const gm = /group-title="([^"]*)"/i.exec(attrs)
        if (gm) group = gm[1].trim()
        const lm = /tvg-logo="([^"]*)"/i.exec(attrs)
        if (lm) logo = lm[1].trim()
        if (!title) {
          const nm = /tvg-name="([^"]*)"/i.exec(attrs)
          if (nm) title = nm[1].trim()
        }
      } else if (line.startsWith('#EXTGRP:')) {
        if (!group) group = line.slice(8).trim()
      } else if (!line.startsWith('#') && /^https?:\/\//i.test(line)) {
        parsed.push({ title: title || 'Sem título', group, logo, url: line })
        title = ''; group = ''; logo = ''
      }
    }
    if (!parsed.length) throw new Error('A playlist não tem links de vídeo HTTP ou HTTPS.')

    // Remove previous entries from this source
    const cleanTx = db.transaction(['media', 'shows', 'playlists'], 'readwrite')
    const mediaStore = cleanTx.objectStore('media')
    const showStore = cleanTx.objectStore('shows')
    const existingMedia = await getAll<MediaRow>(mediaStore)
    for (const row of existingMedia) {
      if (row.playlist === source && row.id != null) mediaStore.delete(row.id)
    }
    const existingShows = await getAll<ShowRow>(showStore)
    for (const show of existingShows) {
      if (show.playlist === source && show.id != null) showStore.delete(show.id)
    }
    cleanTx.objectStore('playlists').put({ source, updated: Date.now() })
    await txDone(cleanTx)

    const writeTx = db.transaction(['media', 'shows'], 'readwrite')
    const mStore = writeTx.objectStore('media')
    const sStore = writeTx.objectStore('shows')
    const showMap = new Map<string, number>()
    let films = 0, episodes = 0, live = 0

    for (const item of parsed) {
      const kind = classify(item.url, item.title, item.group)
      if (kind === 'series') {
        episodes++
        const epMatch = EPISODE_TAG.exec(item.title)
        const season = epMatch ? Number(epMatch[1] || epMatch[3] || epMatch[5] || 1) : 1
        const episode = epMatch ? Number(epMatch[2] || epMatch[4] || epMatch[6] || 1) : 1
        const showTitle = (epMatch ? item.title.slice(0, epMatch.index) : item.title).replace(/[\s._|-]+$/, '').trim() || item.title
        const sNorm = fold(showTitle)
        const sKey = `${sNorm}\u001f${item.group}`
        let showId = showMap.get(sKey)
        if (!showId) {
          showId = await new Promise<number>((resolve, reject) => {
            const req = sStore.add({ playlist: source, key: sKey, title: showTitle, norm: sNorm, group: item.group, logo: item.logo })
            req.onsuccess = () => resolve(Number(req.result))
            req.onerror = () => reject(req.error)
          })
          showMap.set(sKey, showId)
        }
        mStore.add({
          playlist: source, title: item.title, norm: fold(item.title), filmKey: '',
          group: item.group, kind, showId, season, episode, url: item.url, logo: item.logo,
        })
      } else {
        if (kind === 'film') films++
        else live++
        const filmKey = kind === 'film' ? fold(cleanTmdbQuery(item.title).title) : ''
        mStore.add({
          playlist: source, title: item.title, norm: fold(item.title), filmKey,
          group: item.group, kind, showId: 0, season: 0, episode: 0, url: item.url, logo: item.logo,
        })
      }
    }
    await txDone(writeTx)
    return `Playlist importada: ${films} filmes, ${episodes} episódios e ${live} canais.`
  }

  function toCard(id: string, title: string, kind: Kind, logo: string, group: string, favs: Set<string>, tmdbMap: Map<string, TitleMetadata>, versionCount?: number): Title {
    const cacheKey = `${kind === 'series' ? 's' : 'm'}:${fold(title)}`
    const cached = tmdbMap.get(cacheKey)
    return {
      id,
      title,
      kind,
      poster: cached?.poster || logo || undefined,
      backdrop: cached?.backdrop || undefined,
      year: cached?.year,
      runtime: cached?.runtime,
      certification: cached?.certification,
      rating: cached?.rating,
      overview: cached?.overview,
      genres: cached?.genres?.length ? cached.genres : (group ? [group] : []),
      group: group || undefined,
      favorite: favs.has(id),
      versionCount,
    }
  }

  async function snapshot() {
    const db = await dbPromise
    const tx = db.transaction(['media', 'shows', 'favorites', 'progress', 'tmdb'], 'readonly')
    const [media, shows, favRows, progRows, tmdbRows] = await Promise.all([
      getAll<MediaRow>(tx.objectStore('media')),
      getAll<ShowRow>(tx.objectStore('shows')),
      getAll<{ id: string }>(tx.objectStore('favorites')),
      getAll<ProgressRow>(tx.objectStore('progress')),
      getAll<{ cacheKey: string; payload: TitleMetadata }>(tx.objectStore('tmdb')),
    ])
    const favs = new Set(favRows.map(r => r.id))
    const progress = new Map(progRows.map(r => [r.id, r]))
    const tmdbMap = new Map(tmdbRows.map(r => [r.cacheKey, r.payload]))
    return { media, shows, favs, progress, tmdbMap }
  }

  function groupedFilms(media: MediaRow[]) {
    const groups = new Map<string, { rep: MediaRow; count: number; logo: string }>()
    for (const row of media) {
      if (row.kind !== 'film') continue
      const key = row.filmKey || `id:${row.id}`
      const existing = groups.get(key)
      if (!existing) {
        groups.set(key, { rep: row, count: 1, logo: row.logo })
      } else {
        existing.count++
        if (!existing.logo && row.logo) existing.logo = row.logo
      }
    }
    return [...groups.values()]
  }

  return {
    async home(): Promise<Home> {
      const { media, shows, favs, progress, tmdbMap } = await snapshot()
      const filmGroups = groupedFilms(media).reverse()
      const films = filmGroups.slice(0, 18).map(g => toCard(`m${g.rep.id}`, g.count > 1 ? cleanTmdbQuery(g.rep.title).title : g.rep.title, 'film', g.logo, g.rep.group, favs, tmdbMap, g.count))
      const series = shows.slice().reverse().slice(0, 12).map(s => toCard(`s${s.id}`, s.title, 'series', s.logo, s.group, favs, tmdbMap))
      const features = films.filter(f => f.poster).slice(0, 5)
      if (!features.length && films.length) features.push(films[0])
      if (!features.length && series.length) features.push(series[0])

      const watching: Title[] = []
      const sortedProgress = [...progress.values()].sort((a, b) => b.updated - a.updated)
      for (const p of sortedProgress) {
        if (p.duration <= 0 || p.position >= p.duration * 0.95) continue
        const idNum = Number(p.id.slice(1))
        const m = media.find(row => row.id === idNum)
        if (!m) continue
        const frac = Math.max(0.02, Math.min(1, p.position / p.duration))
        if (m.showId > 0) {
          const s = shows.find(row => row.id === m.showId)
          if (!s || watching.some(w => w.id === `s${s.id}`)) continue
          const card = toCard(`s${s.id}`, s.title, 'series', s.logo || m.logo, s.group, favs, tmdbMap)
          card.progress = frac
          card.resumeId = p.id
          card.resumeSeason = m.season
          card.resumeLabel = `T${m.season} · E${m.episode}`
          watching.push(card)
        } else {
          const card = toCard(p.id, m.title, m.kind, m.logo, m.group, favs, tmdbMap)
          card.progress = frac
          const left = Math.max(1, Math.round((p.duration - p.position) / 60000))
          card.resumeLabel = `Restam ${left} min`
          watching.push(card)
        }
        if (watching.length >= 10) break
      }

      const around = films.filter(f => f.poster).slice(0, 12)
      return { features, watching, around, films, series, live: [], genres: [] }
    },

    async list(query: Query) {
      const { media, shows, favs, tmdbMap } = await snapshot()
      const terms = fold(query.term || '').split(' ').filter(Boolean)
      const list: Title[] = []

      if (!query.kind || query.kind === 'film') {
        for (const g of groupedFilms(media).reverse()) {
          const card = toCard(`m${g.rep.id}`, g.count > 1 ? cleanTmdbQuery(g.rep.title).title : g.rep.title, 'film', g.logo, g.rep.group, favs, tmdbMap, g.count)
          if (query.mine && !card.favorite) continue
          if (terms.length && !terms.every(t => fold(card.title).includes(t))) continue
          list.push(card)
        }
      }
      if (!query.kind || query.kind === 'series') {
        for (const s of shows.slice().reverse()) {
          const card = toCard(`s${s.id}`, s.title, 'series', s.logo, s.group, favs, tmdbMap)
          if (query.mine && !card.favorite) continue
          if (terms.length && !terms.every(t => s.norm.includes(t))) continue
          list.push(card)
        }
      }

      const items = list.slice(query.offset, query.offset + query.limit)
      return { items, more: list.length > query.offset + query.limit }
    },

    async genres(): Promise<string[]> {
      return []
    },

    async detail(id: string): Promise<Detail> {
      const { media, shows, favs, progress, tmdbMap } = await snapshot()
      const num = Number(id.slice(1))
      if (id.startsWith('s')) {
        const s = shows.find(row => row.id === num)
        if (!s) throw new Error('Título indisponível.')
        const title = toCard(id, s.title, 'series', s.logo, s.group, favs, tmdbMap)
        const eps = media.filter(m => m.showId === num)
        const seasonNums = [...new Set(eps.map(e => e.season))].sort((a, b) => a - b)
        const seasons: Season[] = seasonNums.map(n => ({
          number: n,
          name: n === 0 ? 'Extras' : `Temporada ${n}`,
          episodes: [],
        }))
        title.runtime = seasons.length === 1 ? '1 temporada' : `${seasons.length} temporadas`
        const related = shows.filter(other => other.group === s.group && other.id !== s.id).slice(-12).reverse()
          .map(other => toCard(`s${other.id}`, other.title, 'series', other.logo, other.group, favs, tmdbMap))
        return { title, seasons, related }
      }

      const m = media.find(row => row.id === num)
      if (!m) throw new Error('Título indisponível.')
      const editions = m.kind === 'film' && m.filmKey
        ? media.filter(other => other.kind === 'film' && other.filmKey === m.filmKey)
        : [m]
      const displayTitle = editions.length > 1 ? cleanTmdbQuery(m.title).title : m.title
      const title = toCard(id, displayTitle, m.kind, m.logo, m.group, favs, tmdbMap, editions.length)
      const versions: FilmVersion[] = editions.length > 1 ? editions.map(ed => {
        const p = progress.get(`m${ed.id}`)
        const resume = Boolean(p && p.duration > 0 && p.position < p.duration * 0.95)
        if (resume) title.resumeId = `m${ed.id}`
        return { id: `m${ed.id}`, name: ed.title, labels: versionLabels(ed.title), resume }
      }) : []
      const p = progress.get(id)
      if (p && p.duration > 0 && p.position < p.duration * 0.95) {
        title.progress = Math.max(0.02, p.position / p.duration)
        title.resumeLabel = `Restam ${Math.max(1, Math.round((p.duration - p.position) / 60000))} min`
      }
      const related = groupedFilms(media).filter(g => g.rep.group === m.group && g.rep.id !== m.id).slice(-12).reverse()
        .map(g => toCard(`m${g.rep.id}`, g.count > 1 ? cleanTmdbQuery(g.rep.title).title : g.rep.title, 'film', g.logo, g.rep.group, favs, tmdbMap, g.count))
      return { title, seasons: [], related, versions: versions.length > 1 ? versions : undefined }
    },

    async episodes(id: string, season: number, offset: number): Promise<{ items: Episode[]; more: boolean }> {
      const { media, progress } = await snapshot()
      const showId = Number(id.slice(1))
      const eps = media
        .filter(m => m.showId === showId && m.season === season)
        .sort((a, b) => (a.episode - b.episode) || ((a.id ?? 0) - (b.id ?? 0)))
      const page = eps.slice(offset, offset + 24).map(e => {
        const p = progress.get(`m${e.id}`)
        let subtitle: string | undefined
        if (p && p.duration > 0) {
          const pct = Math.round((100 * p.position) / p.duration)
          subtitle = pct >= 95 ? 'Assistido' : `Assistido ${pct}%`
        }
        return { id: `m${e.id}`, title: `${e.episode > 0 ? `${e.episode}. ` : ''}${e.title}`, subtitle }
      })
      return { items: page, more: eps.length > offset + 24 }
    },

    async favorite(id: string): Promise<boolean> {
      const db = await dbPromise
      const tx = db.transaction('favorites', 'readwrite')
      const store = tx.objectStore('favorites')
      const existing = await getOne(store, id)
      if (existing) {
        store.delete(id)
        await txDone(tx)
        return false
      }
      store.put({ id, added: Date.now() })
      await txDone(tx)
      return true
    },

    async play(id: string): Promise<void> {
      const db = await dbPromise
      const tx = db.transaction(['media', 'progress'], 'readonly')
      const m = await getOne<MediaRow>(tx.objectStore('media'), Number(id.slice(1)))
      if (!m) throw new Error('Vídeo não encontrado.')
      const p = await getOne<ProgressRow>(tx.objectStore('progress'), id)
      onPlay({ id, title: m.title, url: m.url, live: m.kind === 'live', position: p?.position ?? 0 })
    },

    async importPlaylist(): Promise<string | null> {
      return new Promise((resolve, reject) => {
        const input = document.createElement('input')
        input.type = 'file'
        input.accept = '.m3u,.m3u8,text/plain'
        let settled = false
        const done = (fn: () => void) => {
          if (settled) return
          settled = true
          window.removeEventListener('focus', onFocus)
          fn()
        }
        const onFocus = () => {
          window.setTimeout(() => {
            if (!input.files?.length) done(() => resolve(null))
          }, 400)
        }
        input.addEventListener('cancel', () => done(() => resolve(null)))
        input.onchange = async () => {
          const file = input.files?.[0]
          if (!file) { done(() => resolve(null)); return }
          try {
            const text = await file.text()
            const msg = await importM3uText(`file:${file.name}`, text)
            done(() => resolve(msg))
          } catch (e) { done(() => reject(e)) }
        }
        window.addEventListener('focus', onFocus, { once: true })
        input.click()
      })
    },

    async importUrl(address: string): Promise<string> {
      const text = await downloadText(address)
      return importM3uText(address, text)
    },

    async sync(): Promise<string> {
      const db = await dbPromise
      const tx = db.transaction('playlists', 'readonly')
      const lists = await getAll<{ source: string }>(tx.objectStore('playlists'))
      const urls = lists.map(l => l.source).filter(s => /^https?:\/\//i.test(s))
      if (!urls.length) return 'Nenhuma playlist por link salva para sincronizar.'
      let ok = 0
      for (const u of urls) {
        try {
          const text = await downloadText(u)
          await importM3uText(u, text)
          ok++
        } catch { /* Ignora falha individual. */ }
      }
      return ok ? `${ok} playlist(s) sincronizada(s).` : 'Não foi possível atualizar as playlists agora.'
    },

    async playbackSettings(): Promise<PlaybackSettings> {
      return { vlcDirectory: '', tmdbConfigured: Boolean(publishableKey) }
    },

    async chooseVlc(): Promise<PlaybackSettings | null> {
      return null
    },

    async setTmdb(): Promise<PlaybackSettings> {
      return { vlcDirectory: '', tmdbConfigured: Boolean(publishableKey) }
    },

    async enrichTitle(id: string, full: boolean): Promise<TitleMetadata> {
      if (!publishableKey) return {}
      const db = await dbPromise
      const num = Number(id.slice(1))
      const readTx = db.transaction(['media', 'shows', 'tmdb'], 'readonly')
      let rawTitle = ''
      const isSeries = id.startsWith('s')
      if (isSeries) {
        const s = await getOne<ShowRow>(readTx.objectStore('shows'), num)
        if (!s) return {}
        rawTitle = s.title
      } else {
        const m = await getOne<MediaRow>(readTx.objectStore('media'), num)
        if (!m || m.kind === 'live') return {}
        rawTitle = m.title
      }
      const { title, year } = cleanTmdbQuery(rawTitle)
      const cacheKey = `${isSeries ? 's' : 'm'}:${fold(title || rawTitle)}`
      const cached = await getOne<{ cacheKey: string; payload: TitleMetadata; full: boolean }>(readTx.objectStore('tmdb'), cacheKey)
      if (cached && (!full || cached.full)) return cached.payload

      if (!title) return {}
      const params = new URLSearchParams({ title, kind: isSeries ? 'series' : 'film' })
      if (year) params.set('year', year)
      if (full) params.set('full', '1')
      try {
        const res = await fetch(`${SUPABASE_ORIGIN}/functions/v1/pluckplay-tmdb?${params.toString()}`, {
          headers: { Accept: 'application/json', apikey: publishableKey },
        })
        if (!res.ok) return {}
        const data = await res.json() as TitleMetadata
        if (data && Object.keys(data).length > 0) {
          const writeTx = db.transaction('tmdb', 'readwrite')
          writeTx.objectStore('tmdb').put({ cacheKey, payload: data, full })
          await txDone(writeTx)
        }
        return data
      } catch {
        return {}
      }
    },

    async clear(): Promise<string> {
      const db = await dbPromise
      const tx = db.transaction(['playlists', 'media', 'shows', 'favorites', 'progress'], 'readwrite')
      for (const name of ['playlists', 'media', 'shows', 'favorites', 'progress']) tx.objectStore(name).clear()
      await txDone(tx)
      return 'Biblioteca limpa neste aparelho.'
    },

    async saveProgress(id: string, position: number, duration: number): Promise<void> {
      if (duration <= 0) return
      const db = await dbPromise
      const tx = db.transaction('progress', 'readwrite')
      tx.objectStore('progress').put({ id, position, duration, updated: Date.now() } satisfies ProgressRow)
      await txDone(tx)
    },
  }
}
