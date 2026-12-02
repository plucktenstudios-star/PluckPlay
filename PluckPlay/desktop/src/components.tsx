import { useVirtualizer } from '@tanstack/react-virtual'
import { ArrowRight, Bookmark, BookmarkCheck, ChevronLeft, ChevronRight, Film, Play, Star } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { Library, Query, Title } from './library'
import { cloudLookup } from './cloud-library'

const coverQueue = new Set<() => Promise<void>>()
let runningCovers = 0

function loadQueuedCovers() {
  while (runningCovers < 3 && coverQueue.size) {
    const next = coverQueue.values().next().value!
    coverQueue.delete(next)
    runningCovers++
    void next().finally(() => { runningCovers--; loadQueuedCovers() })
  }
}

export function Art({ src, eager = false, reference }: { src?: string; eager?: boolean; reference?: string }) {
  const element = useRef<HTMLSpanElement>(null)
  const [loaded, setLoaded] = useState('')
  const [failed, setFailed] = useState('')
  const [cover, setCover] = useState<{ reference: string; url: string }>()
  const primary = src && src !== failed ? src : undefined
  const fallback = cover?.reference === reference && cover?.url !== failed ? cover?.url : undefined
  const image = primary || fallback

  useEffect(() => {
    const enrich = cloudLookup() ?? window.pluck?.enrichTitle
    const target = element.current
    if (primary || !enrich || !reference || !target || !/^(?:[mfs]:?\d+|[a-f0-9]{40})$/.test(reference)) return
    let active = true
    const request = async () => {
      try {
        const metadata = await enrich(reference, false)
        if (active && metadata.poster) setCover({ reference, url: metadata.poster })
      } catch { /* Unavailable images keep their placeholder. */ }
    }
    const queue = () => { coverQueue.add(request); loadQueuedCovers() }
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) { observer.disconnect(); queue() }
    }, { rootMargin: '120px 0px' })
    if (eager) queue()
    else observer.observe(target)
    return () => { active = false; observer.disconnect(); coverQueue.delete(request) }
  }, [eager, primary, reference])

  return <span className="art" ref={element}>
    <Film className="art-placeholder" size={30} strokeWidth={1.35} aria-hidden="true" />
    {image && <img key={image} src={image} alt="" className={loaded === image ? 'is-loaded' : ''} loading={eager ? 'eager' : 'lazy'}
      decoding="async" onLoad={() => setLoaded(image)} onError={() => setFailed(image)} />}
  </span>
}

export function Meta({ item, genres = true }: { item: Title; genres?: boolean }) {
  const rating = item.rating?.toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  return <div className="meta">
    {rating && <span className="tmdb-rating" aria-label={`Nota do TMDB ${rating} de 10`} title="Nota do TMDB"><Star size={15} fill="currentColor" aria-hidden="true" /> {rating}<small>/10</small></span>}
    {item.year && <span>{item.year}</span>}
    {item.runtime && <span>{item.runtime}</span>}
    {item.certification && <span className="cert" aria-label={`Classificação ${item.certification}`}>{item.certification}</span>}
    {genres && item.genres.length > 0 && <span>{item.genres.slice(0, 2).join(' · ')}</span>}
  </div>
}

export function SaveButton({ active, change, label = true }: { active?: boolean; change: () => void; label?: boolean }) {
  const Icon = active ? BookmarkCheck : Bookmark
  return <button type="button" className={label ? 'quiet-button' : 'icon-button'}
    aria-pressed={!!active} aria-label={active ? 'Remover da minha lista' : 'Adicionar à minha lista'} onClick={change}>
    <Icon size={19} />{label && (active ? 'Na minha lista' : 'Minha lista')}
  </button>
}

export function Tile({ item, wide = false, onClick }: { item: Title; wide?: boolean; onClick: () => void }) {
  return <button type="button" className={`tile ${wide ? 'tile-wide' : 'tile-portrait'}`} onClick={onClick}>
    <span className="tile-image">
      <Art src={wide ? item.backdrop || item.poster : item.poster || item.backdrop} reference={item.kind !== 'live' ? item.id : undefined} />
      {wide && <span className="play-overlay"><Play size={18} fill="currentColor" /></span>}
      {item.progress && wide && <span className="progress" role="img" aria-label={`${Math.round(item.progress * 100)}% assistido`}>
        <i style={{ width: `${item.progress * 100}%` }} />
      </span>}
    </span>
    <span className="tile-title" title={item.title}>{item.title}</span>
    <span className="tile-note">{item.resumeLabel || [item.year, item.genres[0] || item.group].filter(Boolean).join(' · ')}</span>
  </button>
}

export function Rail({ name, items, wide = false, open, more, variant }: {
  name: string; items: Title[]; wide?: boolean; open: (id: string) => void; more?: () => void; variant?: 'related'
}) {
  const scroller = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState([false, false])
  useEffect(() => {
    const node = scroller.current
    if (!node) return
    const read = () => setPosition([node.scrollLeft > 2, node.scrollLeft + node.clientWidth < node.scrollWidth - 2])
    const observer = new ResizeObserver(read)
    observer.observe(node)
    node.addEventListener('scroll', read, { passive: true })
    read()
    return () => { observer.disconnect(); node.removeEventListener('scroll', read) }
  }, [items])
  if (!items.length) return null
  const move = (direction: number) => scroller.current?.scrollBy({ left: direction * scroller.current.clientWidth * .82, behavior: 'smooth' })
  return <section className={`rail ${wide ? 'rail-wide' : ''} ${variant ? `rail-${variant}` : ''}`} aria-label={name}>
    <div className="rail-head">
      <h2>{name}</h2>
      <div className="rail-actions">
        {more && <button className="text-button" onClick={more}>Ver todos <ArrowRight size={14} /></button>}
        {(position[0] || position[1]) && <>
          <button className="rail-arrow" aria-label={`Voltar em ${name}`} disabled={!position[0]} onClick={() => move(-1)}><ChevronLeft size={19} /></button>
          <button className="rail-arrow" aria-label={`Avançar em ${name}`} disabled={!position[1]} onClick={() => move(1)}><ChevronRight size={19} /></button>
        </>}
      </div>
    </div>
    <div className="rail-track" ref={scroller}>
      {items.map(item => <Tile key={item.id} item={item} wide={wide} onClick={() => open(item.id)} />)}
    </div>
  </section>
}

const PAGE = 60

export function CatalogGrid({ api, query, open, wide }: {
  api: Library; query: Omit<Query, 'limit' | 'offset'>; open: (id: string) => void; wide?: boolean
}) {
  const viewport = useRef<HTMLDivElement>(null)
  const [items, setItems] = useState<Title[]>([])
  const [more, setMore] = useState(true)
  const [working, setWorking] = useState(false)
  const [failure, setFailure] = useState(false)
  const [width, setWidth] = useState(1000)
  const request = useRef(false)
  const mounted = useRef(true)
  const columns = Math.max(2, Math.floor(width / (wide ? 245 : 166)))
  const cell = (width - 16 * (columns - 1)) / columns
  const height = Math.ceil(cell * (wide ? 9 / 16 : 1.5) + 68)
  const rowCount = Math.ceil(items.length / columns)
  const virtual = useVirtualizer({
    count: rowCount, getScrollElement: () => viewport.current, estimateSize: () => height, overscan: 2,
  })
  const virtualRows = virtual.getVirtualItems()
  const nearEnd = rowCount === 0 || (virtualRows.at(-1)?.index ?? 0) >= rowCount - 3

  useEffect(() => {
    mounted.current = true
    const node = viewport.current
    if (!node) return
    setWidth(node.clientWidth)
    const observer = new ResizeObserver(entries => {
      if (entries[0].contentRect.width > 0) setWidth(entries[0].contentRect.width)
    })
    observer.observe(node)
    return () => { mounted.current = false; observer.disconnect() }
  }, [])

  useEffect(() => { virtual.measure() }, [height, virtual])

  useEffect(() => {
    if (!nearEnd || !more || request.current || failure) return
    request.current = true
    setWorking(true)
    api.list({ ...query, offset: items.length, limit: PAGE }).then(result => {
      if (!mounted.current) return
      setItems(previous => [...previous, ...result.items])
      setMore(result.more)
    }).catch(() => { if (mounted.current) setFailure(true) })
      .finally(() => {
        request.current = false
        if (mounted.current) setWorking(false)
      })
  }, [api, items.length, more, nearEnd, query, failure])

  return <div className="catalog-viewport" ref={viewport} aria-busy={working}>
    {items.length > 0 && <div className="virtual-grid" style={{ height: virtual.getTotalSize() }} data-rendered-rows={virtualRows.length}>
      {virtualRows.map(row => <div className="virtual-row" key={row.key}
        style={{ transform: `translateY(${row.start}px)`, gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
        {items.slice(row.index * columns, (row.index + 1) * columns).map(item =>
          <Tile key={item.id} wide={wide} item={item} onClick={() => open(item.id)} />)}
      </div>)}
    </div>}
    {working && <p className="status-text" role="status">Carregando títulos…</p>}
    {!working && !items.length && !failure && !more && <p className="status-text">Nenhum título encontrado.</p>}
    {failure && <button className="quiet-button" onClick={() => setFailure(false)}>Tentar carregar novamente</button>}
  </div>
}
