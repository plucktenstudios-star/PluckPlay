import '@fontsource-variable/manrope'
import './styles.css'
import { ArrowDown, ArrowLeft, ArrowRight, Bookmark, ChevronLeft, ChevronRight, CircleHelp, Link,
  FolderOpen, Info, MonitorPlay, Play, RefreshCw, Search, Settings, X } from 'lucide-react'
import { AnimatePresence, motion, MotionConfig } from 'motion/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Art, CatalogGrid, Meta, Rail, SaveButton } from './components'
import { demonstration, type Detail, type Episode, type Home, type Kind, type PlaybackSettings, type Title } from './library'

type Page = 'home' | Kind | 'mine' | 'search' | 'settings'
const parameters = new URLSearchParams(location.search)
const connected = parameters.has('demo') ? undefined : window.pluck
const api = connected ?? demonstration
const labels: Record<Page, string> = {
  home: 'Início', film: 'Filmes', series: 'Séries', live: 'TV ao vivo', mine: 'Minha lista', search: 'Busca', settings: 'Configurações',
}
const tabs: Page[] = ['home', 'film', 'series', 'live']
const fromQuery = parameters.get('detail')

function Featured({ items, open, play, favorite }: {
  items: Title[]; open: (id: string) => void; play: (id: string) => void; favorite: (id: string) => void
}) {
  const [selected, setSelected] = useState(0)
  const item = items[selected] ?? items[0]
  if (!item) return null
  const step = (by: number) => setSelected((selected + by + items.length) % items.length)
  const split = item.id === 'cinzas'
  return <section className="feature" aria-label="Em destaque">
    <AnimatePresence initial={false}>
      <motion.div className="feature-image" key={item.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }}
        exit={{ opacity: 0 }} transition={{ duration: .32 }}>
        <Art src={item.backdrop || item.poster} eager />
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
          <button className="primary-button" onClick={() => item.kind === 'series' ? open(item.id) : play(item.id)}><Play fill="currentColor" /> Assistir</button>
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
  const item = value.title
  const [season, setSeason] = useState(item.resumeSeason ?? value.seasons[0]?.number)
  const [offset, setOffset] = useState(0)
  const [loaded, setLoaded] = useState<{ season: number; offset: number; items: Episode[]; more: boolean }>()
  const [error, setError] = useState(false)
  const selected = value.seasons.find(entry => entry.number === season) ?? value.seasons[0]
  const ready = loaded && loaded.season === selected?.number && loaded.offset === offset ? loaded : undefined
  const episodes = ready?.items ?? (offset === 0 ? selected?.episodes ?? [] : [])
  const resume = !selected || (selected.number === item.resumeSeason && offset === 0)
  const playId = (resume ? item.resumeId : undefined) ?? episodes[0]?.id ?? (!selected ? item.id : undefined)
  useEffect(() => {
    if (!selected) return
    let current = true
    setError(false)
    api.episodes(item.id, selected.number, offset)
      .then(result => { if (current) setLoaded({ season: selected.number, offset, ...result }) })
      .catch(() => { if (current) setError(true) })
    return () => { current = false }
  }, [item.id, selected, offset])
  return <motion.article key={item.id} className="details" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: .23 }}>
    <div className="details-feature">
      <div className="feature-image"><Art src={item.backdrop || item.poster} eager /></div>
      <div className="feature-shade" />
      <div className="details-inner frame">
        <button className="back-button" onClick={back}><ArrowLeft size={17} /> Voltar</button>
        <div className="details-summary">
          <div className="details-poster"><Art src={item.poster || item.backdrop} eager /></div>
          <div className="details-text">
            <div className="feature-label"><span />{item.kind === 'series' ? 'Série' : item.kind === 'live' ? 'Ao vivo' : 'Filme'}</div>
            <h1>{item.title}</h1>
            <Meta item={item} />
            <p>{item.overview || 'Sinopse indisponível para este título.'}</p>
            <div className="feature-actions">
              <button className="primary-button" disabled={!playId} onClick={() => playId && play(playId)}>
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
      <Rail name="Relacionados" items={value.related} open={open} />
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
  const [secret, setSecret] = useState('')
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
        setSecret('')
        setMessage(success)
      }
    } catch { setMessage(error) }
    finally { setBusy(false) }
  }

  async function saveCredential() {
    await change(() => api.setTmdb(secret), 'TMDB conectado e credencial salva.', 'Confira a credencial e a conexão com o TMDB.')
  }

  return <div className="playback-settings" id="playback-settings">
    {settings && <>
      <h2>VLC</h2>
      <p>{settings.vlcDirectory || 'VLC de 64 bits ainda não detectado.'}</p>
      <button className="quiet-button" disabled={busy} onClick={() => change(api.chooseVlc, 'VLC configurado.', 'Selecione uma instalação completa do VLC de 64 bits.')}>Selecionar vlc.exe</button>
      <form onSubmit={event => { event.preventDefault(); void saveCredential() }}>
        <h2>Capas do TMDB</h2>
        <label htmlFor="tmdb-credential">{settings.tmdbConfigured ? 'Credencial salva neste perfil do Windows.' : 'API Key ou API Read Access Token'}</label>
        <input id="tmdb-credential" type="password" autoComplete="off" maxLength={2055} required={!settings.tmdbConfigured}
          placeholder={settings.tmdbConfigured ? 'Cole outra credencial para substituir' : undefined} value={secret} onChange={event => setSecret(event.target.value)} />
        <div className="flex flex-wrap gap-2">
          <button className="primary-button" disabled={busy} type="submit">Testar e salvar</button>
          {settings.tmdbConfigured && <button className="quiet-button" disabled={busy} type="button"
            onClick={() => change(() => api.setTmdb(null), 'Credencial do TMDB removida.', 'Não foi possível remover a credencial.')}>Remover credencial</button>}
        </div>
        <small>This product uses the TMDB API but is not endorsed or certified by TMDB.</small>
      </form>
    </>}
    <p className="settings-feedback" role="status">{message || (busy ? 'Aguarde…' : !settings ? 'Carregando ajustes…' : '')}</p>
  </div>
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
  const [demoPlaying, setDemoPlaying] = useState(false)
  const [linkOpen, setLinkOpen] = useState(false)
  const [linkAddress, setLinkAddress] = useState('')
  const [busy, setBusy] = useState(false)
  const [syncing, setSyncing] = useState(false)
  const [syncStatus, setSyncStatus] = useState('')
  const [showPlaybackSettings, setShowPlaybackSettings] = useState(false)
  const [homeError, setHomeError] = useState(false)
  const [pastHeader, setPastHeader] = useState(false)
  const content = useRef<HTMLElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const lastFocus = useRef<HTMLElement | null>(null)
  const parentScroll = useRef(0)
  const detailsToken = useRef(0)
  const kind = page === 'film' || page === 'series' || page === 'live' ? page : undefined
  const query = useMemo(() => ({ kind, term: page === 'search' ? queryTerm : undefined, genre: genre || undefined, mine: page === 'mine' }), [kind, page, queryTerm, genre])
  const notify = useCallback((message: string) => setToast(message), [])

  useEffect(() => {
    let current = true
    setHomeError(false)
    api.home().then(data => { if (current) setHome(data) }).catch(() => { if (current) setHomeError(true) })
    return () => { current = false }
  }, [revision])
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
    if (!toast) return
    const timeout = window.setTimeout(() => setToast(''), 3800)
    return () => clearTimeout(timeout)
  }, [toast])

  function navigate(target: Page, selectedGenre = '') {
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
      const data = await api.detail(id)
      if (token === detailsToken.current) {
        setDetail(data)
        content.current?.scrollTo({ top: 0 })
        window.setTimeout(() => document.querySelector<HTMLButtonElement>('.back-button')?.focus({ preventScroll: true }), 30)
      }
    } catch { if (token === detailsToken.current) notify('Título indisponível.') }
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
  }, [detail, detailPending, page, demoPlaying, linkOpen])

  async function changeFavorite(id: string) {
    try {
      const selected = await api.favorite(id)
      setDetail(current => current?.title.id === id ? { ...current, title: { ...current.title, favorite: selected } } : current)
      setRevision(value => value + 1)
      notify(selected ? 'Adicionado à minha lista.' : 'Removido da minha lista.')
    } catch { notify('Não foi possível atualizar sua lista.') }
  }

  function play(id: string) {
    if (!connected) { setDemoPlaying(true); return }
    api.play(id).catch(() => notify('Não foi possível abrir o player nativo.'))
  }

  async function perform(action: () => Promise<string | null | void>, report = notify, failure = 'Não foi possível concluir a operação.') {
    if (busy) return
    setBusy(true)
    try {
      const message = await action()
      if (message) { report(message); setRevision(value => value + 1) }
    } catch { report(failure) }
    finally { setBusy(false) }
  }

  async function syncCatalog() {
    if (busy) return
    setSyncing(true)
    setSyncStatus('Verificando o catálogo oficial…')
    await perform(api.sync, setSyncStatus, 'Não foi possível sincronizar o catálogo. Tente novamente.')
    setSyncing(false)
  }

  return <MotionConfig reducedMotion="user">
    <header className={`topbar ${(detail || page === 'home') && !pastHeader ? 'over-art' : ''}`}>
      <div className="topbar-inner frame">
        <button className="brand" onClick={() => navigate('home')} aria-label="PluckPlay, início">
          <span className="brand-mark"><Play fill="currentColor" size={17} strokeWidth={1.6} /></span>Pluck<span>Play</span>
        </button>
        <nav className="tabs" aria-label="Navegação">
          {tabs.map(target => <button key={target} onClick={() => navigate(target)} aria-current={!detail && target === page ? 'page' : undefined}>{labels[target]}</button>)}
        </nav>
        <div className="top-actions">
          <button className="top-action search-action" onClick={() => navigate('search')} aria-label="Busca universal (Ctrl+K)"><Search size={20} /><span>Buscar</span><kbd>Ctrl K</kbd></button>
          <button className="top-action" onClick={() => navigate('mine')} aria-label="Minha lista" aria-current={page === 'mine' ? 'page' : undefined}><Bookmark size={20} /></button>
          <button className="top-action" onClick={() => navigate('settings')} aria-label="Configurações" aria-current={page === 'settings' ? 'page' : undefined}><Settings size={20} /></button>
        </div>
      </div>
    </header>
    <main className="screen" ref={content} onScroll={event => setPastHeader(event.currentTarget.scrollTop > 45)}>
      {detail ? <DetailView key={detail.title.id} value={detail} back={back} play={play} open={open} favorite={changeFavorite} />
        : detailPending ? <p className="status-text frame page-start">Carregando detalhes…</p> : null}
      <div className="retained-layer" inert={!!detail || detailPending}>
      {page === 'home' ? <div>
          {home ? <>
            {home.features.length ? <Featured items={home.features} open={open} play={play} favorite={changeFavorite} />
              : <section className="empty-home frame page-start">
                <h1>Sua biblioteca</h1>
                <div className="feature-actions">
                  <button className="primary-button" onClick={() => perform(api.importPlaylist)}><FolderOpen /> Importar uma playlist</button>
                  {connected && <button className="quiet-button" onClick={() => connected.showDemo()}><Play /> Explorar demonstração</button>}
                </div>
              </section>}
            <div className="home-rails">
              <Rail name="Continue assistindo" items={home.watching} wide open={open} />
              <Rail name="Para descobrir" items={home.around} open={open} />
              <Rail name="Filmes" items={home.films} open={open} more={() => navigate('film')} />
              <Rail name="Séries" items={home.series} open={open} more={() => navigate('series')} />
              {!!home.genres.length && <section className="frame genre-section">
                <h2>Explore por categoria</h2><div className="filters">{home.genres.map(entry =>
                  <button key={entry} onClick={() => navigate('film', entry)}>{entry}</button>)}</div>
              </section>}
            </div>
          </> : <section className="page-start frame"><p className="status-text">{homeError ? 'Não foi possível abrir o catálogo.' : 'Abrindo catálogo…'}</p>
            {homeError && <button className="quiet-button" onClick={() => setRevision(value => value + 1)}>Tentar novamente</button>}</section>}
        </div> : page === 'settings' ? <section className="page-start frame settings">
          <h1>Configurações</h1>
          <div className="settings-group">
            <button disabled={busy} onClick={() => perform(api.importPlaylist)}><FolderOpen /><span><strong>Importar playlist</strong><small>Selecione um arquivo M3U ou M3U8 autorizado.</small></span><ArrowRight /></button>
            <button disabled={busy} onClick={() => { setLinkAddress(''); setLinkOpen(true) }}><Link /><span><strong>Importar por link</strong><small>Adicione uma playlist a partir de um endereço HTTP ou HTTPS.</small></span><ArrowRight /></button>
            <button disabled={busy} aria-busy={syncing} onClick={syncCatalog}><RefreshCw className={syncing ? 'motion-safe:animate-spin' : undefined} /><span><strong>Sincronizar catálogo oficial</strong><small>Atualize a biblioteca integrada.</small></span></button>
            <p className="settings-feedback catalog-sync-feedback" role="status">{syncStatus}</p>
            <button aria-expanded={showPlaybackSettings} aria-controls="playback-settings"
              onClick={() => connected ? setShowPlaybackSettings(value => !value) : notify('Os ajustes do player ficam disponíveis na sua biblioteca.')}>
              <MonitorPlay /><span><strong>Player e capas</strong><small>Gerencie o VLC e a conexão com o TMDB.</small></span>{showPlaybackSettings ? <ChevronRight className="settings-chevron-expanded" /> : <ChevronRight />}
            </button>
            {showPlaybackSettings && <PlaybackPreferences />}
            <button onClick={() => play('demo')}><CircleHelp /><span><strong>Testar reprodução</strong><small>Abra o vídeo de demonstração.</small></span><ArrowRight /></button>
            {window.pluck && <button onClick={() => connected ? connected.showDemo() : window.pluck?.showLibrary()}>
              {connected ? <Play /> : <ArrowLeft />}<span><strong>{connected ? 'Explorar demonstração' : 'Voltar à minha biblioteca'}</strong></span>
            </button>}
          </div>
        </section> : <section className="page-start frame browse">
          <h1>{labels[page]}</h1>
          {page === 'search' && <label className="search-box"><Search size={23} /><input ref={search} value={term}
            onChange={event => setTerm(event.target.value)} aria-label="Buscar filmes, séries e canais" placeholder="Encontre filmes, séries e canais" />
            {term && <button className="top-action" aria-label="Limpar busca" onClick={() => { setTerm(''); search.current?.focus() }}><X size={19} /></button>}
          </label>}
          {kind && !!sourceGenres.length && <div className="filters" aria-label="Categorias">
            <button aria-pressed={!genre} onClick={() => setGenre('')}>Todos</button>
            {sourceGenres.map(entry => <button key={entry} aria-pressed={entry === genre} onClick={() => setGenre(entry)}>{entry}</button>)}
          </div>}
          {page === 'search' && !queryTerm ? <p className="status-text search-empty"><ArrowDown size={19} /> Digite o nome de um título para pesquisar.</p> :
            <CatalogGrid key={JSON.stringify([query, revision])} api={api} query={query} open={open} wide={page === 'live'} />}
        </section>}
      </div>
    </main>
    <AnimatePresence>{toast && <motion.div className="toast" role="status" initial={{ opacity: 0, y: 9 }} animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 9 }}>{toast}</motion.div>}</AnimatePresence>
    {demoPlaying && <div className="demo-dialog" role="dialog" aria-modal="true" aria-label="Vídeo de demonstração">
      <button className="icon-button" aria-label="Fechar vídeo" onClick={() => setDemoPlaying(false)} autoFocus><X /></button>
      <video src="./demo.mp4" controls autoPlay />
    </div>}
    {linkOpen && <div className="link-overlay" role="dialog" aria-modal="true" aria-labelledby="link-title">
      <form className="link-form" onSubmit={event => {
        event.preventDefault()
        setLinkOpen(false)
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
  </MotionConfig>
}

createRoot(document.getElementById('root')!).render(<App />)
