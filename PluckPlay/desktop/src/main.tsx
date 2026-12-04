import '@fontsource-variable/manrope'
import './styles.css'
import { ArrowDown, ArrowLeft, Bookmark, Check, ChevronLeft, ChevronRight, Eye, EyeOff, Link,
  LogOut, FolderOpen, Info, MonitorPlay, Pencil, Play, Plus, QrCode, RefreshCw, Search, Settings, Trash2, User, Users, X } from 'lucide-react'
import { AnimatePresence, motion, MotionConfig } from 'motion/react'
import qrcode from 'qrcode-generator'
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Art, CatalogGrid, Meta, Rail, SaveButton } from './components'
import { androidLocalLibrary, type AndroidBridge } from './android-library'
import { clearSession, fetchRemoteCatalogUrl, loadSession, loginWithPassword, refreshSession, type AuthSession } from './auth'
import { androidCatalogTransport, cloudLibrary, setCloudLookup } from './cloud-library'
import { demonstration, type Detail, type Episode, type Home, type Kind, type PlaybackSettings, type Title, type TitleMetadata } from './library'
import { AVATARS, MAX_PROFILES, avatarById, fetchCloudProfiles, fetchCloudProfileState, loadLocalProfileState, loadProfiles, mediaSyncKey, saveCloudProfiles, saveCloudProfileState, saveProfiles, type Profile, type ProfileCloudState } from './profiles'
import { tizenLibrary, type PlayableStream } from './tizen-library'
import pkg from '../package.json'

const TizenPlayer = lazy(() => import('./TizenPlayer').then(m => ({ default: m.TizenPlayer })))

type Page = 'home' | Kind | 'mine' | 'search' | 'settings'
const parameters = new URLSearchParams(location.search)
const connected = parameters.has('demo') ? undefined : window.pluck
const androidDemo = (window as Window & { PluckPlayAndroid?: AndroidBridge; __pluckBack?: () => boolean }).PluckPlayAndroid
const transport = connected?.catalogRequest ?? (androidDemo?.hasCatalog?.() && androidDemo.catalogRequest
  ? androidCatalogTransport((id, path) => androidDemo.catalogRequest?.(id, path)) : undefined)
const online = transport ? cloudLibrary(transport) : undefined
if (online) setCloudLookup(online.enrichTitle)
const androidLocal = !online && androidDemo?.hasLocalLibrary?.() ? androidLocalLibrary(androidDemo) : undefined
if (androidLocal) setCloudLookup(androidLocal.enrichTitle)
type WebkitBridge = { messageHandlers?: { pluckPlay?: { postMessage: (v: unknown) => void }; pluckFetch?: { postMessage: (v: unknown) => void } } }
let setTizenStreamExternal: ((stream: PlayableStream | null) => void) | undefined
const webkitHandlers = (window as unknown as { webkit?: WebkitBridge }).webkit?.messageHandlers
const isIos = !connected && !androidDemo && Boolean(webkitHandlers?.pluckPlay)
const isTizen = !connected && !androidDemo && !isIos && (Boolean((window as unknown as { tizen?: unknown }).tizen) || parameters.has('tizen'))
const isLiteTv = Boolean(androidDemo?.isLiteMode?.() || isTizen)
if (isLiteTv) document.documentElement.classList.add('lite-tv')
const tizenKey = (import.meta as unknown as { env?: Record<string, string> }).env?.VITE_PLUCKPLAY_KEY || ''

function iosFetchText(url: string): Promise<string> {
  const fetchHandler = webkitHandlers?.pluckFetch
  if (!fetchHandler) return Promise.reject(new Error('iOS fetch handler indisponível'))
  return new Promise((resolve, reject) => {
    const id = 'f' + Math.random().toString(36).slice(2)
    const cleanup = () => {
      window.clearTimeout(timer)
      window.removeEventListener('pluckplay:ios-fetch', onDone)
    }
    const timer = window.setTimeout(() => {
      cleanup()
      reject(new Error('Tempo limite excedido ao baixar playlist'))
    }, 30_000)
    const onDone = (e: Event) => {
      const detail = (e as CustomEvent<{ id: string; text?: string; error?: string }>).detail
      if (!detail || detail.id !== id) return
      cleanup()
      if (detail.error) reject(new Error(detail.error))
      else resolve(detail.text ?? '')
    }
    window.addEventListener('pluckplay:ios-fetch', onDone)
    fetchHandler.postMessage({ id, url })
  })
}

const tizenLocal = isIos
  ? tizenLibrary(tizenKey, stream => webkitHandlers?.pluckPlay?.postMessage(stream), iosFetchText)
  : isTizen
    ? tizenLibrary(tizenKey, stream => setTizenStreamExternal?.(stream))
    : undefined
if (tizenLocal) {
  setCloudLookup(tizenLocal.enrichTitle)
}
const api = online ?? androidLocal ?? tizenLocal ?? connected ?? demonstration
const publicMode = Boolean(online || connected?.publicMode)
let publicBoot: Promise<void> | undefined
const labels: Record<Page, string> = {
  home: 'Início', film: 'Filmes', series: 'Séries', live: 'TV ao vivo', mine: 'Minha lista', search: 'Busca', settings: 'Configurações',
}
const tabs: Page[] = ['home', 'film', 'series']
const fromQuery = parameters.get('detail')

function Featured({ items, open, play, favorite }: {
  items: Title[]; open: (id: string) => void; play: (id: string) => void; favorite: (id: string) => void
}) {
  const [selected, setSelected] = useState(0)
  useEffect(() => {
    if (items.length < 2) return
    const timer = window.setInterval(() => setSelected(value => (value + 1) % items.length), 7000)
    return () => clearInterval(timer)
  }, [items.length, selected])
  const item = items[selected] ?? items[0]
  if (!item) return null
  const step = (by: number) => setSelected((selected + by + items.length) % items.length)
  const split = item.id === 'cinzas'
  return <section className="feature" aria-label="Em destaque">
    <AnimatePresence initial={false}>
      <motion.div className="feature-image" key={item.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }}
        exit={{ opacity: 0 }} transition={{ duration: .32 }}>
        <Art src={item.backdrop || item.poster} reference={item.id} eager />
      </motion.div>
    </AnimatePresence>
    <div className="feature-shade" />
    <div className="feature-inner frame">
      <motion.div className="feature-copy" key={item.id} initial={{ opacity: .5, y: 6 }} animate={{ opacity: 1, y: 0 }}
        transition={{ duration: .3 }}>
        <div className="feature-label"><span />Em destaque</div>
        <h1>{split ? <>Horizonte <br />de Cinzas</> : item.title}</h1>
        <Meta item={item} />
        {item.overview && <p>{item.overview}</p>}
        <div className="feature-actions">
          <button className="primary-button" onClick={() => item.kind === 'series' || (item.versionCount ?? 0) > 1 ? open(item.id) : play(item.id)}><Play fill="currentColor" /> Assistir</button>
          <button className="quiet-button" onClick={() => open(item.id)}><Info /> Detalhes</button>
          <SaveButton active={item.favorite} label={false} change={() => favorite(item.id)} />
        </div>
      </motion.div>
      {items.length > 1 && <div className="feature-steps" aria-label="Destaques do catálogo">
        <button className="icon-button" aria-label="Destaque anterior" onClick={() => step(-1)}><ChevronLeft /></button>
        <div className="feature-dots">{items.map((entry, index) => <button key={entry.id} aria-label={entry.title}
          aria-pressed={index === selected} onClick={() => setSelected(index)} />)}</div>
        <button className="icon-button" aria-label="Próximo destaque" onClick={() => step(1)}><ChevronRight /></button>
      </div>}
    </div>
  </section>
}

function DetailView({ value, back, open, play, favorite }: {
  value: Detail; back: () => void; open: (id: string) => void; play: (id: string) => void; favorite: (id: string) => void
}) {
  const [metadata, setMetadata] = useState<TitleMetadata>({})
  const [checked, setChecked] = useState(false)
  const { id, kind, overview, poster, backdrop, rating } = value.title
  const enrich = online?.enrichTitle ?? androidLocal?.enrichTitle ?? tizenLocal?.enrichTitle ?? connected?.enrichTitle
  const fetchDetails = Boolean(enrich && kind !== 'live' && (!overview || !poster || !backdrop || !rating))
  const item = { ...value.title, ...metadata }
  if (value.seasons.length) item.runtime = value.title.runtime
  useEffect(() => {
    if (!fetchDetails || !enrich) return
    let current = true
    enrich(id, true).then(data => { if (current) setMetadata(data) })
      .catch(() => {}).finally(() => { if (current) setChecked(true) })
    return () => { current = false }
  }, [enrich, fetchDetails, id])
  const [season, setSeason] = useState(item.resumeSeason ?? value.seasons[0]?.number)
  const versions = value.versions ?? []
  const [version, setVersion] = useState(versions.find(entry => entry.resume)?.id ?? versions[0]?.id)
  const [offset, setOffset] = useState(0)
  const [loaded, setLoaded] = useState<{ season: number; offset: number; items: Episode[]; more: boolean }>()
  const [error, setError] = useState(false)
  const selected = value.seasons.find(entry => entry.number === season) ?? value.seasons[0]
  const ready = loaded && loaded.season === selected?.number && loaded.offset === offset ? loaded : undefined
  const episodes = ready?.items ?? (offset === 0 ? selected?.episodes ?? [] : [])
  const resume = versions.length ? version === item.resumeId : !selected || (selected.number === item.resumeSeason && offset === 0)
  const playId = version ?? (resume ? item.resumeId : undefined) ?? episodes[0]?.id ?? (!selected ? item.id : undefined)
  useEffect(() => {
    if (!selected) return
    let current = true
    setError(false)
    api.episodes(item.id, selected.number, offset)
      .then(result => { if (current) setLoaded({ season: selected.number, offset, ...result }) })
      .catch(() => { if (current) setError(true) })
    return () => { current = false }
  }, [item.id, selected, offset])
  const playButtonRef = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!isLiteTv && !androidDemo) return
    const timer = window.setTimeout(() => {
      playButtonRef.current?.focus({ preventScroll: true })
    }, 60)
    return () => window.clearTimeout(timer)
  }, [item.id])
  return <motion.article key={item.id} className="details" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: .23 }}>
    <div className="details-feature">
      <div className="feature-image"><Art src={item.backdrop || item.poster} eager /></div>
      <div className="feature-shade" />
      <div className="details-inner frame">
        <button className="back-button details-back" onClick={back}><ArrowLeft size={17} /> Voltar</button>
        <div className="details-summary">
          <div className="details-poster"><Art src={item.poster || item.backdrop} eager /></div>
          <div className="details-text">
            <div className="feature-label"><span />{item.kind === 'series' ? 'Série' : item.kind === 'live' ? 'Ao vivo' : 'Filme'}</div>
            <h1>{item.title}</h1>
            <Meta item={item} />
            <p aria-live="polite">{item.overview || (fetchDetails && !checked ? 'Buscando sinopse no TMDB…' : 'Sinopse indisponível para este título.')}</p>
            {versions.length > 1 && <div className="film-versions" role="group" aria-labelledby="film-versions-title">
              <h2 id="film-versions-title">Versão para assistir</h2>
              <div className="film-version-list">
                {versions.map((entry, index) => {
                  const label = entry.labels.join(' · ')
                  const matching = versions.filter(other => other.labels.join(' · ') === label)
                  const option = matching.length < 2 ? label : matching.filter(other => other.name === entry.name).length === 1
                    ? entry.name : `${label} · Opção ${index + 1}`
                  return <button key={entry.id} type="button" title={entry.name} aria-pressed={entry.id === version}
                    onClick={() => setVersion(entry.id)}>
                    <span>{option}</span>
                    {entry.resume && <small>Em andamento</small>}
                    {entry.id === version && <Check size={15} aria-hidden="true" />}
                  </button>
                })}
              </div>
            </div>}
            <div className="feature-actions details-actions">
              <button ref={playButtonRef} className="primary-button" disabled={!playId} onClick={() => playId && play(playId)}>
                <Play fill="currentColor" />{item.progress && resume ? 'Continuar assistindo' : 'Assistir'}
              </button>
              <SaveButton active={item.favorite} change={() => favorite(item.id)} />
            </div>
          </div>
        </div>
      </div>
    </div>
    <div className="details-rails">
      {selected && <section className="episodes frame">
        <div className="episode-heading"><h2>Episódios</h2><div className="season-select" aria-label="Temporadas">
          {value.seasons.map(entry => <button key={entry.number} aria-pressed={selected.number === entry.number}
            onClick={() => { setSeason(entry.number); setOffset(0) }}>{entry.name}</button>)}
        </div></div>
        {!episodes.length && <p className="status-text">{error ? 'Não foi possível carregar os episódios.' : 'Carregando episódios…'}</p>}
        <div className="episode-track">{episodes.map(episode => <button className="tile tile-wide" key={episode.id} onClick={() => play(episode.id)}>
          <span className="tile-image"><Art src={episode.backdrop || item.backdrop || item.poster} /><span className="play-overlay"><Play size={18} fill="currentColor" /></span></span>
          <span className="tile-title">{episode.title}</span>
          {episode.subtitle && <span className="tile-note">{episode.subtitle}</span>}
        </button>)}</div>
        {(offset > 0 || ready?.more) && <div className="episode-pagination flex items-center gap-2">
          {offset > 0 && <button className="quiet-button" onClick={() => setOffset(Math.max(0, offset - 24))}>Episódios anteriores</button>}
          {ready?.more && <button className="quiet-button" onClick={() => setOffset(offset + 24)}>Próximos episódios</button>}
        </div>}
      </section>}
      <Rail name="Relacionados" items={value.related} open={open} variant="related" />
    </div>
  </motion.article>
}

function spatial(event: KeyboardEvent) {
  const target = event.target
  if (!(target instanceof HTMLElement) || target.matches('input, textarea, select, video') || !event.key.startsWith('Arrow')) return
  const vectors: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
  const [dx, dy] = vectors[event.key] ?? [0, 0]
  const origin = target.getBoundingClientRect()
  const x = origin.left + origin.width / 2, y = origin.top + origin.height / 2
  let best: HTMLButtonElement | undefined, distance = Infinity
  const area = document.querySelector('[aria-modal="true"]') ?? document
  for (const node of area.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')) {
    if (node === target || node.closest('[inert]') || !node.getClientRects().length) continue
    const box = node.getBoundingClientRect()
    const forward = (box.left + box.width / 2 - x) * dx + (box.top + box.height / 2 - y) * dy
    const lateral = Math.abs((box.left + box.width / 2 - x) * dy + (box.top + box.height / 2 - y) * dx)
    if (forward <= 10 || box.right < 0 || box.left > innerWidth) continue
    const score = forward + lateral * 3.2
    if (score < distance) { distance = score; best = node }
  }
  if (best) {
    event.preventDefault()
    best.focus({ preventScroll: true })
    best.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
}

function PlaybackPreferences() {
  const [settings, setSettings] = useState<PlaybackSettings>()
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')

  useEffect(() => {
    api.playbackSettings().then(setSettings).catch(() => setMessage('Não foi possível carregar os ajustes.'))
  }, [])

  async function change(action: () => Promise<PlaybackSettings | null>, success: string, error: string) {
    setBusy(true)
    setMessage('')
    try {
      const updated = await action()
      if (updated) {
        setSettings(updated)
        setMessage(success)
      }
    } catch { setMessage(error) }
    finally { setBusy(false) }
  }

  return <div className="playback-settings" id="playback-settings">
    {settings && <>
      <h2>VLC</h2>
      <p>{settings.vlcDirectory || 'VLC de 64 bits ainda não detectado.'}</p>
      <button className="quiet-button" disabled={busy} onClick={() => change(api.chooseVlc, 'VLC configurado.', 'Selecione uma instalação completa do VLC de 64 bits.')}>Selecionar vlc.exe</button>
      <small>This product uses the TMDB API but is not endorsed or certified by TMDB.</small>
    </>}
    <p className="settings-feedback" role="status">{message || (busy ? 'Aguarde…' : !settings ? 'Carregando ajustes…' : '')}</p>
  </div>
}

function SplashScreen() {
  return <motion.div className="splash-screen" initial={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: .42 }}>
    <div className="splash-content">
      <motion.div className="splash-mark" initial={{ scale: .72, opacity: 0 }} animate={{ scale: [0.72, 1.06, 1], opacity: 1 }}
        transition={{ duration: .65, ease: [0.22, 1, 0.36, 1] }}>
        <Play fill="currentColor" size={34} strokeWidth={1.6} />
      </motion.div>
      <motion.div className="splash-wordmark" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
        transition={{ duration: .45, delay: .2 }}>
        Pluck<span>Play</span>
      </motion.div>
      <div className="splash-bar" aria-hidden="true">
        <motion.i initial={{ scaleX: 0 }} animate={{ scaleX: 1 }} transition={{ duration: 1.05, delay: .25, ease: 'easeInOut' }} />
      </div>
    </div>
  </motion.div>
}

function AuthScreen({ apikey, onSuccess }: { apikey: string; onSuccess: (session: AuthSession) => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (submitting) return
    setError('')
    setSubmitting(true)
    try {
      const session = await loginWithPassword(email, password, apikey)
      onSuccess(session)
    } catch (failure) {
      setError(failure instanceof Error && failure.message ? failure.message : 'Não foi possível entrar agora.')
    } finally {
      setSubmitting(false)
    }
  }

  return <motion.main className="auth-screen" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: .3 }}>
    <section className="auth-card" aria-label="Login">
      <div className="auth-header">
        <div className="brand"><span className="brand-mark"><Play fill="currentColor" size={17} strokeWidth={1.6} /></span>Pluck<span>Play</span></div>
        <h1>Entrar no PluckPlay</h1>
        <p>Use seu e-mail e senha cadastrados para acessar o catálogo.</p>
      </div>
      <form className="auth-form" onSubmit={submit}>
        <div className="auth-field">
          <label htmlFor="auth-email">E-mail</label>
          <div className="auth-input-wrap">
            <input id="auth-email" type="email" required autoComplete="email" placeholder="voce@exemplo.com"
              value={email} onChange={event => setEmail(event.target.value)} autoFocus />
          </div>
        </div>
        <div className="auth-field">
          <label htmlFor="auth-password">Senha</label>
          <div className="auth-input-wrap">
            <input id="auth-password" type={showPassword ? 'text' : 'password'} required autoComplete="current-password"
              placeholder="Sua senha" value={password} onChange={event => setPassword(event.target.value)} />
            <button type="button" className="auth-eye" aria-label={showPassword ? 'Ocultar senha' : 'Mostrar senha'}
              onClick={() => setShowPassword(value => !value)}>
              {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
            </button>
          </div>
        </div>
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="primary-button auth-submit" type="submit" disabled={submitting}>
          {submitting ? 'Entrando…' : 'Entrar'}
        </button>
      </form>
    </section>
  </motion.main>
}

function ProfileScreen({ email, profiles, loading, onSelect, onSave }: {
  email: string; profiles: Profile[]; loading?: boolean; onSelect: (profile: Profile) => void; onSave: (next: Profile[]) => void
}) {
  const [managing, setManaging] = useState(false)
  const [editing, setEditing] = useState<{ id?: string; name: string; avatar: string } | null>(null)
  const promptedFirst = useRef(false)

  useEffect(() => {
    if (!loading && profiles.length === 0 && !promptedFirst.current && !editing) {
      promptedFirst.current = true
      setEditing({ name: '', avatar: AVATARS[0].id })
    }
  }, [loading, profiles.length, editing])

  function submitProfile(event: React.FormEvent) {
    event.preventDefault()
    if (!editing) return
    const clean = editing.name.trim()
    if (!clean) return
    if (editing.id) {
      onSave(profiles.map(p => p.id === editing.id ? { ...p, name: clean, avatar: editing.avatar } : p))
    } else if (profiles.length < MAX_PROFILES) {
      onSave([...profiles, { id: 'p' + Date.now(), name: clean, avatar: editing.avatar }])
    }
    setEditing(null)
  }

  return <motion.main className="profile-screen" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: .25 }}>
    <section className="profile-wrap">
      <h1>Quem está assistindo?</h1>
      <p>{loading && profiles.length === 0 ? 'Sincronizando perfis…' : email}</p>
      <div className="profile-grid">
        {profiles.map(profile => {
          const av = avatarById(profile.avatar)
          return <button key={profile.id} className="profile-card" onClick={() => {
            if (managing) setEditing({ id: profile.id, name: profile.name, avatar: profile.avatar })
            else onSelect(profile)
          }}>
            <span className="profile-avatar" style={{ background: av.bg }}>{av.emoji}</span>
            <span className="profile-name">{profile.name}</span>
            {managing && <span className="profile-edit-badge"><Pencil size={12} style={{ display: 'inline', marginRight: 4 }} />Editar</span>}
          </button>
        })}
        {!loading && profiles.length < MAX_PROFILES && <button className="profile-card" onClick={() => setEditing({ name: '', avatar: AVATARS[profiles.length % AVATARS.length].id })}>
          <span className="profile-avatar profile-avatar-add"><Plus size={36} /></span>
          <span className="profile-name">{profiles.length === 0 ? 'Criar perfil' : 'Novo perfil'}</span>
        </button>}
      </div>
      {profiles.length > 0 && <button className="quiet-button" onClick={() => setManaging(value => !value)}>
        {managing ? 'Concluir' : 'Gerenciar perfis'}
      </button>}
    </section>
    {editing && <div className="link-overlay" role="dialog" aria-modal="true" aria-labelledby="profile-dialog-title">
      <form className="link-form" onSubmit={submitProfile}>
        <h2 id="profile-dialog-title">{editing.id ? 'Editar perfil' : 'Criar perfil'}</h2>
        <label htmlFor="profile-name-input">Nome do perfil</label>
        <input id="profile-name-input" maxLength={24} required value={editing.name} placeholder="Ex.: Sala, Kids, João"
          onChange={event => setEditing({ ...editing, name: event.target.value })} autoFocus />
        <label>Escolha um avatar</label>
        <div className="avatar-picker">
          {AVATARS.map(av => <button key={av.id} type="button" className="avatar-option" aria-label={av.label}
            aria-pressed={editing.avatar === av.id} style={{ background: av.bg }}
            onClick={() => setEditing({ ...editing, avatar: av.id })}>{av.emoji}</button>)}
        </div>
        <div className="flex justify-between gap-2" style={{ marginTop: 8 }}>
          {editing.id ? (
            <button type="button" className="quiet-button" style={{ color: '#fca5a5' }} onClick={() => {
              onSave(profiles.filter(p => p.id !== editing.id))
              setEditing(null)
            }}>Excluir</button>
          ) : <span />}
          <div className="flex gap-2">
            <button type="button" className="quiet-button" onClick={() => setEditing(null)}>Cancelar</button>
            <button className="primary-button" type="submit">Salvar</button>
          </div>
        </div>
      </form>
    </div>}
  </motion.main>
}

function App() {
  const [page, setPage] = useState<Page>('home')
  const [home, setHome] = useState<Home>()
  const [detail, setDetail] = useState<Detail>()
  const [detailPending, setDetailPending] = useState(false)
  const [revision, setRevision] = useState(0)
  const [sourceGenres, setSourceGenres] = useState<string[]>([])
  const [genre, setGenre] = useState('')
  const [term, setTerm] = useState('')
  const [queryTerm, setQueryTerm] = useState('')
  const [toast, setToast] = useState('')
  const [tizenStream, setTizenStream] = useState<PlayableStream | null>(null)
  const [demoPlaying, setDemoPlaying] = useState(false)
  const [linkOpen, setLinkOpen] = useState(false)
  const [linkAddress, setLinkAddress] = useState('')
  const [qrUrl, setQrUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [syncStatus, setSyncStatus] = useState('')
  const [showPlaybackSettings, setShowPlaybackSettings] = useState(false)
  const [homeError, setHomeError] = useState(false)
  const [bootstrapping, setBootstrapping] = useState(false)
  const [showSplash, setShowSplash] = useState(true)
  const [supabaseKey, setSupabaseKey] = useState('')
  const [authReady, setAuthReady] = useState(false)
  const [session, setSession] = useState<AuthSession | null>(() => loadSession())
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [profilesLoading, setProfilesLoading] = useState(false)
  const [activeProfile, setActiveProfile] = useState<Profile | null>(null)
  const [cloudState, setCloudState] = useState<ProfileCloudState>({ favorites: [], watching: [] })
  const [publicReady, setPublicReady] = useState(!publicMode)
  const [pastHeader, setPastHeader] = useState(false)
  const content = useRef<HTMLElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const lastFocus = useRef<HTMLElement | null>(null)
  const parentScroll = useRef(0)
  const detailsToken = useRef(0)
  const autoBootAttempted = useRef(false)
  const kind = page === 'film' || page === 'series' || page === 'live' ? page : undefined
  const query = useMemo(() => ({ kind, term: page === 'search' ? queryTerm : undefined, genre: genre || undefined, mine: page === 'mine' }), [kind, page, queryTerm, genre])
  const notify = useCallback((message: string) => setToast(message), [])

  useEffect(() => {
    const timer = window.setTimeout(() => setShowSplash(false), 1400)
    return () => clearTimeout(timer)
  }, [])

  useEffect(() => {
    setTizenStreamExternal = setTizenStream
    const tizenObj = (window as unknown as { tizen?: { tvinputdevice?: { registerKey?: (key: string) => void } } }).tizen
    if (tizenObj?.tvinputdevice?.registerKey) {
      for (const k of ['MediaPlayPause', 'MediaPlay', 'MediaPause', 'MediaRewind', 'MediaFastForward']) {
        try { tizenObj.tvinputdevice.registerKey(k) } catch { /* Ignora tecla indisponível. */ }
      }
    }
    const onIosProgress = (e: Event) => {
      const d = (e as CustomEvent<{ id: string; position: number; duration: number }>).detail
      if (d && tizenLocal) void tizenLocal.saveProgress(d.id, d.position, d.duration).then(() => setRevision(v => v + 1))
    }
    window.addEventListener('pluckplay:ios-progress', onIosProgress)
    return () => {
      setTizenStreamExternal = undefined
      window.removeEventListener('pluckplay:ios-progress', onIosProgress)
    }
  }, [])

  useEffect(() => {
    let active = true
    async function initAuth() {
      let key = ''
      try {
        if (androidDemo?.supabaseKey) key = androidDemo.supabaseKey()
        else if (connected?.supabaseKey) key = await connected.supabaseKey()
        else if (tizenKey) key = tizenKey
      } catch { key = '' }
      if (!active) return
      setSupabaseKey(key)
      if (key) {
        const stored = loadSession()
        if (stored) {
          const valid = await refreshSession(stored, key)
          if (active) setSession(valid)
        }
      }
      if (active) setAuthReady(true)
    }
    void initAuth()
    return () => { active = false }
  }, [])

  const ensureSession = useCallback(async (current: AuthSession | null): Promise<AuthSession | null> => {
    if (!current || !supabaseKey) return null
    const valid = await refreshSession(current, supabaseKey)
    if (!valid) {
      setSession(null)
      return null
    }
    if (valid.accessToken !== current.accessToken || valid.refreshToken !== current.refreshToken) {
      setSession(valid)
    }
    return valid
  }, [supabaseKey])

  const cloudStateRef = useRef<ProfileCloudState>(cloudState)
  cloudStateRef.current = cloudState

  useEffect(() => {
    if (!session) {
      setProfiles([])
      setProfilesLoading(false)
      setActiveProfile(null)
      return
    }
    const local = loadProfiles(session.email)
    setProfiles(local)
    if (!supabaseKey) return
    let active = true
    setProfilesLoading(true)
    void (async () => {
      const valid = await ensureSession(session)
      if (!active || !valid) {
        if (active) setProfilesLoading(false)
        return
      }
      const cloud = await fetchCloudProfiles(valid.accessToken, supabaseKey, valid.email)
      if (!active) return
      if (cloud !== null) {
        if (cloud.length > 0) setProfiles(cloud)
        else if (local.length > 0) void saveCloudProfiles(valid.accessToken, supabaseKey, valid.email, local)
        else setProfiles([])
      }
      setProfilesLoading(false)
    })()
    return () => { active = false }
  }, [session?.email, supabaseKey, ensureSession])

  useEffect(() => {
    if (!session || !activeProfile || !supabaseKey) {
      setCloudState({ favorites: [], watching: [] })
      return
    }
    const cached = loadLocalProfileState(session.email, activeProfile.id)
    setCloudState(cached)
    let active = true
    void (async () => {
      const valid = await ensureSession(session)
      if (!active || !valid) return
      const remote = await fetchCloudProfileState(valid.accessToken, supabaseKey, valid.email, activeProfile.id)
      if (active && remote) setCloudState(remote)
    })()
    return () => { active = false }
  }, [session?.email, activeProfile?.id, supabaseKey, ensureSession])

  const persistCloudState = useCallback((next: ProfileCloudState) => {
    cloudStateRef.current = next
    setCloudState(next)
    if (!session || !activeProfile || !supabaseKey) return
    void (async () => {
      const valid = await ensureSession(session)
      if (valid) await saveCloudProfileState(valid.accessToken, supabaseKey, valid.email, activeProfile.id, next)
    })()
  }, [session, activeProfile, supabaseKey, ensureSession])

  useEffect(() => {
    if (!home?.watching.length || !session || !activeProfile || !supabaseKey) return
    const latestState = cloudStateRef.current
    let changed = false
    const nextMap = new Map(latestState.watching.map(w => [w.key, w]))
    for (const item of home.watching) {
      if (item.kind === 'live' || !item.progress) continue
      const key = mediaSyncKey(item.kind, item.title)
      const prev = nextMap.get(key)
      if (!prev || Math.abs(prev.progress - item.progress) > 0.02 || prev.resumeLabel !== item.resumeLabel) {
        nextMap.set(key, {
          key, title: item.title, kind: item.kind, poster: item.poster,
          progress: item.progress, resumeLabel: item.resumeLabel, updated: Date.now(),
        })
        changed = true
      }
    }
    if (changed) {
      const sorted = [...nextMap.values()].sort((a, b) => b.updated - a.updated).slice(0, 20)
      persistCloudState({ ...latestState, watching: sorted })
    }
  }, [home?.watching, persistCloudState])

  useEffect(() => {
    if (!authReady || (supabaseKey && (!session || !activeProfile))) return
    let current = true
    setHomeError(false)
    if (!online && connected?.bootstrap) {
      publicBoot ??= connected.bootstrap().catch(error => { publicBoot = undefined; throw error })
    }
    (publicBoot ?? Promise.resolve()).then(() => api.home())
      .then(data => {
        if (!current) return
        setHome(data)
        setPublicReady(true)
        const empty = !data.features.length && !data.watching.length && !data.around.length && !data.films.length && !data.series.length && !(data.live?.length)
        if (empty && !publicMode && (androidLocal || connected || tizenLocal) && !autoBootAttempted.current && !localStorage.getItem('pluckplay-cleared') && session && supabaseKey) {
          autoBootAttempted.current = true
          setBootstrapping(true)
          void (async () => {
            const valid = await ensureSession(session)
            const remoteUrl = valid ? await fetchRemoteCatalogUrl(valid.accessToken, supabaseKey) : ''
            if (!remoteUrl) return
            await api.importUrl(remoteUrl)
            if (current) setRevision(value => value + 1)
          })()
            .catch(() => {
              if (current) {
                setHomeError(true)
                notify('Não foi possível carregar o catálogo PluckPlay agora.')
              }
            })
            .finally(() => { if (current) setBootstrapping(false) })
        }
      })
      .catch(() => { if (current) setHomeError(true) })
    return () => { current = false }
  }, [revision, authReady, supabaseKey, session?.email, activeProfile?.id, ensureSession])
  useEffect(() => {
    if (!kind) return
    let current = true
    api.genres(kind).then(values => { if (current) setSourceGenres(values) }).catch(() => { if (current) setSourceGenres([]) })
    return () => { current = false }
  }, [kind, revision])
  useEffect(() => {
    const timeout = window.setTimeout(() => setQueryTerm(term.trim()), 200)
    return () => clearTimeout(timeout)
  }, [term])
  useEffect(() => {
    if (!androidDemo && !isTizen) return
    const onKeyDown = (event: KeyboardEvent) => {
      const dir = event.key === 'ArrowUp' ? 'up' : event.key === 'ArrowDown' ? 'down'
        : event.key === 'ArrowLeft' ? 'left' : event.key === 'ArrowRight' ? 'right' : null
      if (!dir) return
      const active = document.activeElement as HTMLElement | null
      if (active && (active.tagName === 'INPUT' || active.tagName === 'TEXTAREA') && (dir === 'left' || dir === 'right')) {
        return
      }
      const rootScope = document.querySelector('[role="dialog"]') ?? document.body
      const candidates = Array.from(rootScope.querySelectorAll<HTMLElement>(
        'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
      )).filter(el => {
        if (el.closest('[inert]')) return false
        const rect = el.getBoundingClientRect()
        return rect.width > 0 && rect.height > 0
      })
      if (!candidates.length) return
      if (!active || !candidates.includes(active)) {
        event.preventDefault()
        candidates[0].focus()
        candidates[0].scrollIntoView({ block: 'nearest', inline: 'nearest' })
        return
      }
      const cur = active.getBoundingClientRect()
      const cx = cur.left + cur.width / 2
      const cy = cur.top + cur.height / 2
      let best: HTMLElement | null = null
      let bestScore = Infinity
      for (const el of candidates) {
        if (el === active) continue
        const r = el.getBoundingClientRect()
        const ex = r.left + r.width / 2
        const ey = r.top + r.height / 2
        const dx = ex - cx
        const dy = ey - cy
        let valid = false
        let score = Infinity
        if (dir === 'down' && dy > 6) {
          valid = true
          score = dy + Math.abs(dx) * 0.35
        } else if (dir === 'up' && dy < -6) {
          valid = true
          score = -dy + Math.abs(dx) * 0.35
        } else if (dir === 'right' && dx > 6 && Math.abs(dy) <= Math.max(cur.height, r.height) * 1.4) {
          valid = true
          score = dx + Math.abs(dy) * 1.6
        } else if (dir === 'left' && dx < -6 && Math.abs(dy) <= Math.max(cur.height, r.height) * 1.4) {
          valid = true
          score = -dx + Math.abs(dy) * 1.6
        }
        if (valid && score < bestScore) {
          bestScore = score
          best = el
        }
      }
      if (best) {
        event.preventDefault()
        best.focus()
        best.scrollIntoView({ block: 'nearest', inline: 'nearest' })
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
  useEffect(() => {
    if (!toast) return
    const timeout = window.setTimeout(() => setToast(''), 3800)
    return () => clearTimeout(timeout)
  }, [toast])

  function navigate(target: Page, selectedGenre = '') {
    if (!publicReady && target !== 'home') return
    detailsToken.current++
    lastFocus.current = null
    setDetail(undefined)
    setDetailPending(false)
    setPage(target)
    setGenre(selectedGenre)
    if (target === 'search') window.setTimeout(() => search.current?.focus(), 20)
    content.current?.scrollTo({ top: 0 })
  }

  const open = useCallback(async (id: string) => {
    if (!lastFocus.current) {
      lastFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
      parentScroll.current = content.current?.scrollTop ?? 0
    }
    const token = ++detailsToken.current
    setDetailPending(true)
    try {
      let targetId = id
      if (id.startsWith('cloud:')) {
        const [, kindPart, ...rest] = id.split(':')
        const term = decodeURIComponent(rest.join(':'))
        const found = await api.list({ kind: (kindPart === 'series' ? 'series' : 'film'), term, offset: 0, limit: 1 })
        if (!found.items.length) throw new Error('Título não encontrado na lista deste aparelho.')
        targetId = found.items[0].id
      }
      const data = await api.detail(targetId)
      if (token === detailsToken.current) {
        setDetail(data)
        content.current?.scrollTo({ top: 0 })
        window.setTimeout(() => document.querySelector<HTMLButtonElement>('.back-button')?.focus({ preventScroll: true }), 30)
      }
    } catch { if (token === detailsToken.current) notify('Título indisponível neste aparelho.') }
    finally { if (token === detailsToken.current) setDetailPending(false) }
  }, [notify])
  useEffect(() => { if (fromQuery && !connected) void open(fromQuery) }, [open])

  function back() {
    detailsToken.current++
    setDetail(undefined)
    setDetailPending(false)
    window.setTimeout(() => {
      content.current?.scrollTo({ top: parentScroll.current })
      lastFocus.current?.focus({ preventScroll: true })
      lastFocus.current = null
    }, 30)
  }

  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        navigate('search')
      } else if (event.key === 'Escape') {
        if (demoPlaying) setDemoPlaying(false)
        else if (linkOpen) setLinkOpen(false)
        else if (detail || detailPending) back()
        else if (page === 'search') navigate('home')
      } else spatial(event)
    }
    window.addEventListener('keydown', keys)
    return () => window.removeEventListener('keydown', keys)
  }, [detail, detailPending, page, demoPlaying, linkOpen, publicReady])

  async function changeFavorite(id: string) {
    try {
      const selected = await api.favorite(id)
      setDetail(current => current?.title.id === id ? { ...current, title: { ...current.title, favorite: selected } } : current)
      setRevision(value => value + 1)
      notify(selected ? 'Adicionado à minha lista.' : 'Removido da minha lista.')
      if (session && activeProfile && supabaseKey) {
        const source = detail?.title.id === id ? detail.title
          : [...(home?.features ?? []), ...(home?.around ?? []), ...(home?.films ?? []), ...(home?.series ?? []), ...(home?.watching ?? [])].find(t => t.id === id)
          ?? (await api.detail(id).then(d => d.title).catch(() => undefined))
        if (source && source.kind !== 'live') {
          const key = mediaSyncKey(source.kind, source.title)
          const filtered = cloudState.favorites.filter(f => f.key !== key)
          const nextFavs = selected
            ? [{ key, title: source.title, kind: source.kind as 'film' | 'series', poster: source.poster }, ...filtered].slice(0, 30)
            : filtered
          persistCloudState({ ...cloudState, favorites: nextFavs })
        }
      }
    } catch { notify('Não foi possível atualizar sua lista.') }
  }

  useEffect(() => {
    if (!androidLocal) return
    const onResume = () => { if (!busy) setRevision(value => value + 1) }
    const onQrImported = (event: Event) => {
      const msg = (event as CustomEvent<string>).detail
      setQrUrl('')
      androidDemo?.stopQrImport?.()
      if (msg) {
        localStorage.removeItem('pluckplay-cleared')
        notify(msg)
        setRevision(value => value + 1)
      }
    }
    window.addEventListener('pluckplay:resume', onResume)
    window.addEventListener('pluckplay:qr-imported', onQrImported)
    return () => {
      window.removeEventListener('pluckplay:resume', onResume)
      window.removeEventListener('pluckplay:qr-imported', onQrImported)
    }
  }, [busy, notify])

  useEffect(() => {
    const win = window as Window & { __pluckBack?: () => boolean }
    win.__pluckBack = () => {
      if (demoPlaying) { setDemoPlaying(false); return true }
      if (qrUrl) { setQrUrl(''); androidDemo?.stopQrImport?.(); return true }
      if (linkOpen) { setLinkOpen(false); return true }
      if (detail || detailPending) { back(); return true }
      if (page !== 'home') { navigate('home'); return true }
      return false
    }
    return () => { delete win.__pluckBack }
  }, [detail, detailPending, page, demoPlaying, linkOpen, qrUrl, publicReady])

  function play(id: string) {
    if (id === 'demo' && androidDemo) { androidDemo.playDemo(); return }
    if (online) { notify('A reprodução do catálogo oficial ainda está em preparação.'); return }
    if (androidDemo && !androidLocal) { androidDemo.playDemo(); return }
    if (!connected && !androidLocal && !tizenLocal) { setDemoPlaying(true); return }
    api.play(id).catch(error => notify(error instanceof Error && error.message ? error.message : 'Não foi possível abrir o player nativo.'))
  }

  async function perform(action: () => Promise<string | null | void>, report = notify, failure = 'Não foi possível concluir a operação.') {
    if (busy) return
    setBusy(true)
    try {
      const message = await action()
      if (message) { report(message); setRevision(value => value + 1) }
    } catch (error) { report(error instanceof Error && error.message ? error.message : failure) }
    finally { setBusy(false) }
  }

  async function syncCatalog() {
    if (busy) return
    setSyncing(true)
    setSyncStatus(androidLocal ? 'Atualizando playlists por link…' : 'Verificando o catálogo oficial…')
    await perform(api.sync, setSyncStatus, 'Não foi possível sincronizar o catálogo. Tente novamente.')
    setSyncing(false)
  }

  const mergedWatching = useMemo(() => {
    const local = home?.watching ?? []
    const localKeys = new Set(local.map(item => mediaSyncKey(item.kind, item.title)))
    const remote: Title[] = cloudState.watching
      .filter(w => !localKeys.has(w.key))
      .map(w => ({
        id: `cloud:${w.kind}:${encodeURIComponent(w.title)}`,
        title: w.title,
        kind: w.kind,
        poster: w.poster,
        progress: w.progress,
        resumeLabel: w.resumeLabel,
        genres: [],
      }))
    return [...local, ...remote]
  }, [home?.watching, cloudState.watching])

  const currentAvatar = activeProfile ? avatarById(activeProfile.avatar) : null

  return <MotionConfig reducedMotion={isLiteTv ? 'always' : 'user'}>
    <AnimatePresence>{showSplash && <SplashScreen key="splash" />}</AnimatePresence>
    {authReady && supabaseKey && !session ? (
      <AuthScreen apikey={supabaseKey} onSuccess={next => setSession(next)} />
    ) : authReady && supabaseKey && session && !activeProfile ? (
      <ProfileScreen email={session.email} profiles={profiles} loading={profilesLoading} onSelect={profile => setActiveProfile(profile)}
        onSave={next => {
          saveProfiles(session.email, next)
          setProfiles(next)
          void (async () => {
            const valid = await ensureSession(session)
            if (valid) await saveCloudProfiles(valid.accessToken, supabaseKey, valid.email, next)
          })()
        }} />
    ) : !authReady ? null : <>
    <header className={`topbar ${(detail || page === 'home') && !pastHeader ? 'over-art' : ''}`}>
      <div className="topbar-inner frame">
        <button className="brand" onClick={() => navigate('home')} aria-label="PluckPlay, início">
          <span className="brand-mark"><Play fill="currentColor" size={17} strokeWidth={1.6} /></span>Pluck<span>Play</span>
        </button>
        <nav className="tabs" aria-label="Navegação">
          {tabs.map(target => {
            const active = !detail && target === page
            return <button key={target} disabled={!publicReady && target !== 'home'} onClick={() => navigate(target)} aria-current={active ? 'page' : undefined}>
              {labels[target]}
              {active && <motion.span className="tab-indicator" layoutId="tab-indicator" transition={{ type: 'spring', stiffness: 420, damping: 32 }} />}
            </button>
          })}
        </nav>
        <div className="top-actions">
          <button className="top-action search-action" disabled={!publicReady} onClick={() => navigate('search')} aria-label="Buscar"><Search size={18} /><span>Buscar</span></button>
          <button className="top-action" disabled={!publicReady} onClick={() => navigate('mine')} aria-label="Minha lista" aria-current={page === 'mine' ? 'page' : undefined}><Bookmark size={20} /></button>
          {(androidDemo?.checkUpdates || connected?.checkUpdates) && <button className="top-action" onClick={() => {
            if (androidDemo?.checkUpdates) androidDemo.checkUpdates()
            else void connected?.checkUpdates?.().catch(() => notify('Não foi possível consultar as versões agora.'))
          }} aria-label="Verificar atualizações" title="Verificar atualizações"><RefreshCw size={19} /></button>}
          {!publicMode && (!androidDemo || androidLocal) && <button className="profile-trigger" onClick={() => navigate('settings')} aria-label="Perfil e configurações" aria-current={page === 'settings' ? 'page' : undefined}>
            {currentAvatar ? <span className="profile-trigger-avatar" style={{ background: currentAvatar.bg }}>{currentAvatar.emoji}</span>
              : <span className="profile-trigger-avatar" style={{ background: '#8851f033' }}><User size={16} /></span>}
            <span className="profile-trigger-name">{activeProfile?.name ?? 'Perfil'}</span>
          </button>}
        </div>
      </div>
    </header>
    <main className="screen" ref={content} onScroll={event => setPastHeader(event.currentTarget.scrollTop > 45)}>
      {detail ? <DetailView key={detail.title.id} value={detail} back={back} play={play} open={open} favorite={changeFavorite} />
        : detailPending ? <p className="status-text frame page-start">Carregando detalhes…</p> : null}
      <div className="retained-layer" inert={!!detail || detailPending}>
      <motion.div key={page} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: .2 }}>
      {page === 'home' ? <div>
          {home && !bootstrapping ? <>
            {home.features.length ? <Featured items={home.features} open={open} play={play} favorite={changeFavorite} />
              : <section className="empty-home frame page-start">
                <h1>Catálogo PluckPlay</h1>
                {!publicMode && <div className="feature-actions">
                  <button className="primary-button" disabled={busy} onClick={() => perform(async () => {
                    localStorage.removeItem('pluckplay-cleared')
                    const valid = await ensureSession(session)
                    const remoteUrl = valid ? await fetchRemoteCatalogUrl(valid.accessToken, supabaseKey) : ''
                    if (!remoteUrl) throw new Error('Nenhum catálogo padrão configurado no Supabase ainda. Use Importar por link.')
                    return api.importUrl(remoteUrl)
                  })}><Play /> Carregar catálogo PluckPlay</button>
                  <button className="quiet-button" onClick={() => navigate('settings')}><Settings /> Configurações</button>
                </div>}
              </section>}
            <div className="home-rails">
              <Rail name="Continue assistindo" items={mergedWatching} wide open={open} />
              <Rail name="Para descobrir" items={home.around} open={open} />
              <Rail name="Filmes" items={home.films} open={open} more={() => navigate('film')} />
              <Rail name="Séries" items={home.series} open={open} more={() => navigate('series')} />
            </div>
          </> : <section className="page-start frame"><p className="status-text">{bootstrapping ? 'Preparando o catálogo PluckPlay…' : homeError ? 'Não foi possível abrir o catálogo.' : 'Abrindo catálogo…'}</p>
            {homeError && !bootstrapping && <button className="quiet-button" onClick={() => setRevision(value => value + 1)}>Tentar novamente</button>}</section>}
        </div> : page === 'settings' ? <section className="page-start frame settings">
          <div className="settings-hero">
            <div className="settings-hero-id">
              <span className="settings-hero-avatar" style={{ background: currentAvatar?.bg ?? 'linear-gradient(135deg,#9868ff,#5b28c9)' }}>
                {currentAvatar?.emoji ?? <User size={28} />}
              </span>
              <div>
                <div className="settings-hero-title">
                  <h1>{activeProfile?.name ?? 'Meu Perfil'}</h1>
                  <span className="settings-version-pill">v{androidDemo?.version?.() || pkg.version}</span>
                </div>
                <p>{session?.email ?? 'Biblioteca local'}</p>
              </div>
            </div>
            <div className="settings-hero-actions">
              {supabaseKey && session && <button className="quiet-button" onClick={() => {
                setActiveProfile(null)
                navigate('home')
              }}><Users size={17} /> Trocar perfil</button>}
              {supabaseKey && session && <button className="quiet-button" onClick={() => {
                clearSession()
                autoBootAttempted.current = false
                setSession(null)
                setActiveProfile(null)
                setHome(undefined)
                navigate('home')
              }}><LogOut size={17} /> Sair da conta</button>}
            </div>
          </div>

          <div className="settings-stats">
            <div className="settings-stat">
              <strong>{home?.watching.length ?? 0} em andamento</strong>
              <span>Continue assistindo</span>
            </div>
            <div className="settings-stat">
              <strong>{profiles.length || 1} de {MAX_PROFILES} perfis</strong>
              <span>Sincronizados na conta</span>
            </div>
            <div className="settings-stat">
              <strong>{androidDemo?.isLiteMode?.() ? 'Modo leve TV' : androidLocal ? 'Android / TV' : isTizen ? 'Samsung Tizen TV' : isIos ? 'iOS / Apple' : 'Windows + VLC'}</strong>
              <span>Plataforma e player</span>
            </div>
          </div>

          <h2 className="settings-section-title">Sua biblioteca</h2>
          <div className="settings-cards">
            <button className="settings-card" disabled={busy} aria-busy={syncing} onClick={syncCatalog}>
              <span className="settings-card-icon"><RefreshCw size={20} className={syncing ? 'motion-safe:animate-spin' : undefined} /></span>
              <span className="settings-card-body"><strong>Sincronizar catálogo</strong><small>{syncStatus || 'Atualize filmes, séries e listas salvas.'}</small></span>
            </button>
            <button className="settings-card" disabled={busy} onClick={() => perform(() => {
              localStorage.removeItem('pluckplay-cleared')
              return api.importPlaylist()
            })}><span className="settings-card-icon"><FolderOpen size={20} /></span><span className="settings-card-body"><strong>Importar arquivo M3U</strong><small>Selecione uma playlist M3U ou M3U8 local.</small></span></button>
            <button className="settings-card" disabled={busy} onClick={() => { setLinkAddress(''); setLinkOpen(true) }}>
              <span className="settings-card-icon"><Link size={20} /></span><span className="settings-card-body"><strong>Adicionar por link</strong><small>Importe uma playlist via endereço HTTP/HTTPS.</small></span></button>
            {androidDemo?.startQrImport && <button className="settings-card" disabled={busy} onClick={() => {
              const url = androidDemo.startQrImport?.() || ''
              if (url) setQrUrl(url)
            }}><span className="settings-card-icon"><QrCode size={20} /></span><span className="settings-card-body"><strong>Enviar pelo celular (QR Code)</strong><small>Envie links ou arquivos na mesma rede Wi-Fi.</small></span></button>}
          </div>

          <h2 className="settings-section-title">Sistema e conta</h2>
          <div className="settings-cards">
            {(androidDemo?.checkUpdates || connected?.checkUpdates) && <button className="settings-card" onClick={() => {
              if (androidDemo?.checkUpdates) androidDemo.checkUpdates()
              else void connected?.checkUpdates?.().catch(() => notify('Não foi possível consultar as versões agora.'))
            }}><span className="settings-card-icon"><ArrowDown size={20} /></span><span className="settings-card-body"><strong>Verificar atualizações</strong><small>Versão instalada: {androidDemo?.version?.() || pkg.version}</small></span></button>}
            {Boolean(connected) && <button className="settings-card" aria-expanded={showPlaybackSettings} aria-controls="playback-settings"
              onClick={() => setShowPlaybackSettings(value => !value)}>
              <span className="settings-card-icon"><MonitorPlay size={20} /></span><span className="settings-card-body"><strong>Player (VLC)</strong><small>Gerencie o VLC usado na reprodução.</small></span>
            </button>}
            <button className="settings-card" onClick={() => navigate('mine')}>
              <span className="settings-card-icon"><Bookmark size={20} /></span><span className="settings-card-body"><strong>Minha lista</strong><small>Acesse seus filmes e séries salvos.</small></span>
            </button>
            {(androidLocal || tizenLocal) && <button className="settings-card settings-card-danger" disabled={busy} onClick={() => perform(() => {
              localStorage.setItem('pluckplay-cleared', '1')
              return (androidLocal ?? tizenLocal)!.clear()
            })}><span className="settings-card-icon"><Trash2 size={20} /></span><span className="settings-card-body"><strong>Limpar biblioteca</strong><small>Remova as playlists salvas deste aparelho.</small></span></button>}
          </div>
          {showPlaybackSettings && <PlaybackPreferences />}
        </section> : <section className="page-start frame browse">
          <h1>{labels[page]}</h1>
          {page === 'search' && <label className="search-box"><Search size={20} /><input ref={search} value={term}
            onChange={event => setTerm(event.target.value)} aria-label="Buscar filmes e séries" placeholder="Digite o nome de um filme ou série…" />
            {term && <button className="top-action" aria-label="Limpar busca" onClick={() => { setTerm(''); search.current?.focus() }}><X size={19} /></button>}
          </label>}
          {page === 'search' && !queryTerm ? (
            home && (home.around.length || home.films.length) ? (
              <div className="search-suggestions">
                <Rail name="Sugestões para você" items={home.around.length ? home.around : home.films} open={open} />
                {home.series.length > 0 && <Rail name="Séries em destaque" items={home.series} open={open} />}
              </div>
            ) : <p className="status-text search-empty"><ArrowDown size={19} /> Digite o nome de um título para pesquisar.</p>
          ) : (
            <>
              <CatalogGrid key={JSON.stringify([query, revision])} api={api} query={query} open={open} wide={page === 'live'} />
              {page === 'mine' && cloudState.favorites.length > 0 && (
                <div className="search-suggestions" style={{ marginTop: 24 }}>
                  <Rail name="Salvos na nuvem do perfil" items={cloudState.favorites.map(f => ({
                    id: `cloud:${f.kind}:${encodeURIComponent(f.title)}`,
                    title: f.title,
                    kind: f.kind,
                    poster: f.poster,
                    genres: [],
                    favorite: true,
                  }))} open={open} />
                </div>
              )}
            </>
          )}
        </section>}
      </motion.div>
      </div>
    </main>
    <AnimatePresence>{toast && <motion.div className="toast" role="status" initial={{ opacity: 0, y: 9 }} animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 9 }}>{toast}</motion.div>}</AnimatePresence>
    {tizenStream && tizenLocal && <Suspense fallback={null}><TizenPlayer stream={tizenStream}
      onProgress={(id, pos, dur) => void tizenLocal.saveProgress(id, pos, dur)}
      onClose={() => { setTizenStream(null); setRevision(v => v + 1) }} /></Suspense>}
    {demoPlaying && <div className="demo-dialog" role="dialog" aria-modal="true" aria-label="Vídeo de demonstração">
      <button className="icon-button" aria-label="Fechar vídeo" onClick={() => setDemoPlaying(false)} autoFocus><X /></button>
      <video src="./demo.mp4" controls autoPlay />
    </div>}
    {linkOpen && <div className="link-overlay" role="dialog" aria-modal="true" aria-labelledby="link-title">
      <form className="link-form" onSubmit={event => {
        event.preventDefault()
        setLinkOpen(false)
        localStorage.removeItem('pluckplay-cleared')
        void perform(() => api.importUrl(linkAddress.trim()))
      }}>
        <h2 id="link-title">Importar por link</h2>
        <label htmlFor="playlist-url">Endereço da playlist</label>
        <input id="playlist-url" type="url" required value={linkAddress} placeholder="https://"
          onChange={event => setLinkAddress(event.target.value)} autoFocus />
        <div className="flex justify-end gap-2">
          <button type="button" className="quiet-button" onClick={() => setLinkOpen(false)}>Cancelar</button>
          <button className="primary-button" type="submit">Importar</button>
        </div>
      </form>
    </div>}
    {qrUrl && <QrModal url={qrUrl} close={() => { setQrUrl(''); androidDemo?.stopQrImport?.() }} />}
    </>}
  </MotionConfig>
}

function QrModal({ url, close }: { url: string; close: () => void }) {
  const svg = useMemo(() => {
    const qr = qrcode(0, 'M')
    qr.addData(url)
    qr.make()
    return qr.createSvgTag({ cellSize: 6, margin: 3, scalable: true })
  }, [url])
  return <div className="link-overlay" role="dialog" aria-modal="true" aria-labelledby="qr-title">
    <div className="link-form" style={{ textAlign: 'center', alignItems: 'center' }}>
      <h2 id="qr-title">Enviar playlist pelo celular</h2>
      <p style={{ color: '#a69fb5', fontSize: 14 }}>Conecte o celular no mesmo Wi-Fi e aponte a câmera para o código:</p>
      <div style={{ width: 210, height: 210, background: '#fff', borderRadius: 14, padding: 10 }}
        dangerouslySetInnerHTML={{ __html: svg }} />
      <code style={{ fontSize: 13, color: '#d2baef' }}>{url}</code>
      <button type="button" className="quiet-button" onClick={close} autoFocus>Fechar</button>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
