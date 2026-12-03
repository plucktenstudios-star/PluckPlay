export type Kind = 'film' | 'series' | 'live'

export interface Title {
  id: string
  title: string
  kind: Kind
  poster?: string
  backdrop?: string
  year?: string
  runtime?: string
  certification?: string
  rating?: number
  genres: string[]
  overview?: string
  group?: string
  favorite?: boolean
  progress?: number
  resumeLabel?: string
  resumeId?: string
  resumeSeason?: number
  versionCount?: number
}

export type TitleMetadata = Partial<Pick<Title, 'title' | 'poster' | 'backdrop' | 'year' | 'runtime' | 'certification' | 'rating' | 'genres' | 'overview'>>

export interface Episode {
  id: string
  title: string
  subtitle?: string
  backdrop?: string
}

export interface Season {
  number: number
  name: string
  episodes: Episode[]
}

export interface Detail {
  title: Title
  seasons: Season[]
  related: Title[]
  versions?: FilmVersion[]
}

export interface FilmVersion {
  id: string
  labels: string[]
  name: string
  resume: boolean
}

export interface Home {
  features: Title[]
  watching: Title[]
  around: Title[]
  films: Title[]
  series: Title[]
  live?: Title[]
  genres: string[]
}

export interface Query {
  kind?: Kind
  term?: string
  genre?: string
  mine?: boolean
  offset: number
  limit: number
}

export interface PlaybackSettings {
  vlcDirectory: string
  tmdbConfigured: boolean
}

export interface Library {
  checkUpdates?: () => Promise<void>
  home: () => Promise<Home>
  list: (query: Query) => Promise<{items: Title[]; more: boolean}>
  genres: (kind?: Kind) => Promise<string[]>
  detail: (id: string) => Promise<Detail>
  episodes: (id: string, season: number, offset: number) => Promise<{ items: Episode[]; more: boolean }>
  favorite: (id: string) => Promise<boolean>
  play: (id: string) => Promise<void>
  importPlaylist: () => Promise<string | null>
  importUrl: (address: string) => Promise<string>
  sync: () => Promise<string>
  playbackSettings: () => Promise<PlaybackSettings>
  chooseVlc: () => Promise<PlaybackSettings | null>
  setTmdb: (secret: string | null) => Promise<PlaybackSettings>
}

interface DesktopLibrary extends Library {
  publicMode: boolean
  catalogRequest?: (path: string) => Promise<unknown>
  bootstrap?: () => Promise<void>
  enrichTitle: (id: string, full: boolean) => Promise<TitleMetadata>
  showLibrary: () => Promise<void>
  showDemo: () => Promise<void>
  supabaseKey?: () => Promise<string>
}

declare global {
  interface Window { pluck?: DesktopLibrary }
}

const art = (name: string) => new URL(`./art/${name}.webp`, document.baseURI).href
const demo: Title[] = [
  { id: 'cinzas', title: 'Horizonte de Cinzas', kind: 'film', poster: art('cinzas'), backdrop: art('cinzas-wide'),
    year: '2025', runtime: '1h 52min', certification: '14', genres: ['Ficção científica', 'Aventura'],
    overview: 'Uma exploradora segue um sinal impossível por um deserto de cinzas em busca da última chance de salvar a Terra.' },
  { id: 'mare', title: 'Maré de Vidro', kind: 'series', poster: art('mare'), backdrop: art('mare-wide'),
    year: '2025', runtime: '2 temporadas', certification: '14', genres: ['Suspense', 'Drama'],
    overview: 'Depois de uma tempestade, uma faroleira volta à ilha onde cresceu. As gravações encontradas no farol apontam para um desaparecimento que ninguém quer investigar.',
    progress: .57, resumeLabel: 'T1 · E3 • A luz na névoa', resumeId: 'mare-1-3', resumeSeason: 1 },
  { id: 'serra', title: 'Os Últimos da Serra', kind: 'series', poster: art('serra'), backdrop: art('serra-wide'),
    year: '2024', runtime: '1 temporada', certification: '12', genres: ['Drama', 'Mistério'],
    overview: 'Uma nevasca isola a última família que vive em uma vila de montanha. Quando alguém bate à porta, o passado volta para ficar.',
    progress: .31, resumeLabel: 'T1 · E2 • Depois da neve', resumeId: 'serra-1-2', resumeSeason: 1 },
  { id: 'sinal', title: 'O Último Sinal', kind: 'film', poster: art('sinal'), backdrop: art('sinal-wide'),
    year: '2025', runtime: '1h 36min', certification: '16', genres: ['Suspense', 'Mistério'],
    overview: 'Uma ligação na madrugada leva um investigador a revisitar o único caso que abandonou.',
    progress: .43, resumeLabel: 'Restam 55 min' },
  { id: 'agosto', title: 'Luzes de Agosto', kind: 'film', poster: art('agosto'), backdrop: art('agosto-wide'),
    year: '2024', runtime: '1h 42min', certification: '12', genres: ['Drama', 'Romance'],
    overview: 'Dois amigos refazem a viagem que mudou suas vidas, agora com menos tempo e mais histórias por contar.',
    progress: .71, resumeLabel: 'Restam 29 min' },
  { id: 'submersos', title: 'Submersos', kind: 'film', poster: art('submersos'), backdrop: art('submersos'),
    year: '2025', runtime: '1h 31min', certification: '14', genres: ['Aventura', 'Suspense'],
    overview: 'Uma missão de resgate chega a um navio abandonado nas profundezas. Alguém já estava lá antes.',
    progress: .22, resumeLabel: 'Restam 71 min' },
  { id: 'cidade', title: 'Cidade em Suspensão', kind: 'film', poster: art('cidade'), backdrop: art('cidade-wide'),
    year: '2023', runtime: '1h 48min', certification: '14', genres: ['Ficção científica', 'Drama'],
    overview: 'Um mensageiro percorre uma metrópole prestes a perder a última conexão com o mundo fora dela.' },
  { id: 'lago', title: 'Os Dias do Lago', kind: 'film', poster: art('lago'), backdrop: art('lago-wide'),
    year: '2024', runtime: '1h 34min', certification: 'Livre', genres: ['Drama', 'Aventura'],
    overview: 'Uma volta ao lago da infância abre espaço para refazer planos e acertar as contas com uma promessa.' },
  { id: 'canal-filme', title: 'Canal Cinema', kind: 'live', backdrop: art('sinal-wide'), genres: ['Cinema'], group: 'Cinema' },
  { id: 'canal-aventura', title: 'Canal Aventura', kind: 'live', backdrop: art('serra-wide'), genres: ['Documentários'], group: 'Documentários' },
]

function savedIds() {
  const raw = localStorage.getItem('pluckplay-demo-saved')
  return new Set<string>(raw ? JSON.parse(raw) : ['mare', 'lago'])
}

function demoItems() {
  const saved = savedIds()
  return demo.map(item => ({ ...item, favorite: saved.has(item.id) }))
}

export const folded = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLocaleLowerCase('pt-BR')
const genreNames = (items: Title[]) => [...new Set(items.flatMap(item => item.genres))]

function sampleSeasons(title: Title): Season[] {
  if (title.kind !== 'series') return []
  const names = title.id === 'mare'
    ? ['O farol', 'A costa vazia', 'A luz na névoa', 'A última gravação', 'As águas baixam', 'A outra margem']
    : ['A véspera', 'Depois da neve', 'Por cima das árvores', 'Casa acesa']
  const episodes = (start: number, end: number, season: number) =>
    names.slice(start, end).map((name, index) => ({
      id: `${title.id}-${season}-${index + 1}`,
      title: `${index + 1}. ${name}`,
      subtitle: `${43 + index * 3} min`,
      backdrop: [title.backdrop, art('serra-wide'), art('sinal-wide'), art('agosto-wide')][index % 4],
    }))
  const list = [{ number: 1, name: 'Temporada 1', episodes: episodes(0, 4, 1) }]
  if (title.id === 'mare') list.push({ number: 2, name: 'Temporada 2', episodes: episodes(4, 6, 2) })
  return list
}

export const demonstration: Library = {
  async home() {
    const items = demoItems()
    const [cinzas, mare, serra, sinal, agosto, submersos] = items
    return { features: [cinzas, mare, serra], watching: [serra, mare, sinal, agosto, submersos],
      around: items.filter(item => item.kind !== 'live'), films: items.filter(item => item.kind === 'film'),
      series: items.filter(item => item.kind === 'series'), genres: genreNames(items.filter(item => item.kind !== 'live')) }
  },
  async list(query) {
    const terms = folded(query.term ?? '').trim().split(/\s+/).filter(Boolean)
    const items = demoItems().filter(item => (!query.kind || item.kind === query.kind)
      && (!query.genre || item.genres.includes(query.genre))
      && (!query.mine || item.favorite)
      && terms.every(term => folded(item.title + ' ' + item.genres.join(' ')).includes(term)))
    return { items: items.slice(query.offset, query.offset + query.limit), more: items.length > query.offset + query.limit }
  },
  async genres(kind) { return genreNames(demo.filter(item => !kind || item.kind === kind)) },
  async detail(id) {
    const items = demoItems()
    const item = items.find(title => title.id === id)
    if (!item) throw new Error('Título indisponível.')
    const related = items.filter(title => title.id !== id && title.kind !== 'live')
      .sort((a, b) => b.genres.filter(genre => item.genres.includes(genre)).length - a.genres.filter(genre => item.genres.includes(genre)).length)
    return { title: item, seasons: sampleSeasons(item), related: related.slice(0, 6) }
  },
  async episodes(id, season, offset) {
    const title = demo.find(item => item.id === id)
    const items = title ? sampleSeasons(title).find(entry => entry.number === season)?.episodes ?? [] : []
    return { items: items.slice(offset, offset + 24), more: items.length > offset + 24 }
  },
  async favorite(id) {
    const ids = savedIds()
    if (ids.has(id)) ids.delete(id); else ids.add(id)
    localStorage.setItem('pluckplay-demo-saved', JSON.stringify([...ids]))
    return ids.has(id)
  },
  async play() {},
  async importPlaylist() { return 'O catálogo demonstrativo está aberto.' },
  async importUrl() { return 'O catálogo demonstrativo está aberto.' },
  async sync() { return 'O catálogo demonstrativo já está pronto.' },
  async playbackSettings() { return { vlcDirectory: '', tmdbConfigured: false } },
  async chooseVlc() { return null },
  async setTmdb(secret) { return { vlcDirectory: '', tmdbConfigured: Boolean(secret) } },
}
