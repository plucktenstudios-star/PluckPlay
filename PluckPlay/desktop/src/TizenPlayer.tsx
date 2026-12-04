import { ArrowLeft, Pause, Play, RotateCcw, RotateCw } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import type { PlayableStream } from './tizen-library'

interface AvPlayApi {
  open: (url: string) => void
  setDisplayRect: (x: number, y: number, w: number, h: number) => void
  setDisplayMethod?: (mode: string) => void
  setListener: (listener: Record<string, (...args: unknown[]) => void>) => void
  prepareAsync: (onSuccess: () => void, onError?: (err: unknown) => void) => void
  play: () => void
  pause: () => void
  stop: () => void
  close: () => void
  getDuration: () => number
  getCurrentTime: () => number
  seekTo: (ms: number) => void
  jumpForward?: (ms: number) => void
  jumpBackward?: (ms: number) => void
}

function getAvPlay(): AvPlayApi | undefined {
  return (window as unknown as { webapis?: { avplay?: AvPlayApi } }).webapis?.avplay
}

function formatMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor(ms / 1000))
  const h = Math.floor(totalSec / 3600)
  const m = Math.floor((totalSec % 3600) / 60)
  const s = totalSec % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}

export function TizenPlayer({ stream, onProgress, onClose }: {
  stream: PlayableStream
  onProgress: (id: string, position: number, duration: number) => void
  onClose: () => void
}) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [currentMs, setCurrentMs] = useState(stream.position || 0)
  const [durationMs, setDurationMs] = useState(0)
  const durationRef = useRef(0)
  durationRef.current = durationMs
  const [hudVisible, setHudVisible] = useState(true)
  const hideTimer = useRef<number | undefined>(undefined)
  const usingAvPlay = Boolean(getAvPlay())

  useEffect(() => () => { if (hideTimer.current) window.clearTimeout(hideTimer.current) }, [])

  const showHud = useCallback(() => {
    setHudVisible(true)
    if (hideTimer.current) window.clearTimeout(hideTimer.current)
    hideTimer.current = window.setTimeout(() => setHudVisible(false), 4500)
  }, [])

  const saveNow = useCallback((pos: number, dur: number) => {
    if (!stream.live && dur > 0) onProgress(stream.id, pos, dur)
  }, [onProgress, stream.id, stream.live])

  const closePlayer = useCallback(() => {
    saveNow(currentMs, durationMs)
    onClose()
  }, [currentMs, durationMs, onClose, saveNow])

  useEffect(() => {
    showHud()
    const av = getAvPlay()
    if (av) {
      let disposed = false
      try {
        av.open(stream.url)
        av.setDisplayRect(0, 0, window.innerWidth || 1920, window.innerHeight || 1080)
        av.setDisplayMethod?.('PLAYER_DISPLAY_MODE_LETTER_BOX')
        av.setListener({
          onbufferingstart: () => { if (!disposed) setLoading(true) },
          onbufferingcomplete: () => { if (!disposed) setLoading(false) },
          oncurrentplaytime: (ms: unknown) => { if (!disposed && typeof ms === 'number') setCurrentMs(ms) },
          onstreamcompleted: () => { if (!disposed) { const dur = durationRef.current || av.getDuration() || 0; saveNow(dur, dur); onClose() } },
          onerror: () => { if (!disposed) { setError('Não foi possível reproduzir este vídeo na TV.'); setLoading(false) } },
        })
        av.prepareAsync(() => {
          if (disposed) return
          const dur = av.getDuration() || 0
          setDurationMs(dur)
          if (!stream.live && stream.position > 5000 && stream.position < dur * 0.95) {
            av.seekTo(stream.position)
          }
          av.play()
          setPlaying(true)
          setLoading(false)
        }, () => {
          if (!disposed) { setError('Não foi possível abrir o stream.'); setLoading(false) }
        })
      } catch {
        setError('Erro ao iniciar o player da TV.')
        setLoading(false)
      }
      const saveTimer = window.setInterval(() => {
        try {
          const pos = av.getCurrentTime()
          const dur = av.getDuration()
          setCurrentMs(pos)
          setDurationMs(dur)
          saveNow(pos, dur)
        } catch { /* Ignora leitura durante transição. */ }
      }, 15_000)
      return () => {
        disposed = true
        window.clearInterval(saveTimer)
        try { av.stop(); av.close() } catch { /* Ignora erro ao fechar. */ }
      }
    }

    // HTML5 fallback (emulador/navegador)
    const video = videoRef.current
    if (!video) return
    const onMeta = () => {
      setDurationMs((video.duration || 0) * 1000)
      if (!stream.live && stream.position > 5000 && video.duration && stream.position < video.duration * 950) {
        video.currentTime = stream.position / 1000
      }
      void video.play().then(() => { setPlaying(true); setLoading(false) }).catch(() => setLoading(false))
    }
    const onTime = () => setCurrentMs(video.currentTime * 1000)
    const onEnded = () => { const dur = (video.duration || 0) * 1000; saveNow(dur, dur); onClose() }
    const onErr = () => { setError('Formato não suportado no navegador (use na TV Samsung com AVPlay).'); setLoading(false) }
    video.addEventListener('loadedmetadata', onMeta)
    video.addEventListener('timeupdate', onTime)
    video.addEventListener('ended', onEnded)
    video.addEventListener('error', onErr)
    const saveTimer = window.setInterval(() => saveNow(video.currentTime * 1000, (video.duration || 0) * 1000), 15_000)
    return () => {
      window.clearInterval(saveTimer)
      video.removeEventListener('loadedmetadata', onMeta)
      video.removeEventListener('timeupdate', onTime)
      video.removeEventListener('ended', onEnded)
      video.removeEventListener('error', onErr)
    }
  }, [stream])

  const togglePlay = useCallback(() => {
    showHud()
    const av = getAvPlay()
    if (av) {
      try {
        if (playing) { av.pause(); setPlaying(false) }
        else { av.play(); setPlaying(true) }
      } catch { /* Ignora. */ }
      return
    }
    const video = videoRef.current
    if (!video) return
    if (video.paused) { void video.play(); setPlaying(true) }
    else { video.pause(); setPlaying(false) }
  }, [playing, showHud])

  const seekBy = useCallback((deltaMs: number) => {
    if (stream.live) return
    showHud()
    const av = getAvPlay()
    if (av) {
      try {
        const next = Math.max(0, Math.min(durationMs || Infinity, currentMs + deltaMs))
        av.seekTo(next)
        setCurrentMs(next)
      } catch { /* Ignora. */ }
      return
    }
    const video = videoRef.current
    if (!video) return
    video.currentTime = Math.max(0, video.currentTime + deltaMs / 1000)
  }, [currentMs, durationMs, showHud, stream.live])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      showHud()
      if (e.key === 'Escape' || e.key === 'Backspace' || e.keyCode === 10009) {
        e.preventDefault()
        closePlayer()
      } else if (error) {
        return
      } else if (e.key === ' ' || e.key === 'Enter' || e.keyCode === 10252) {
        e.preventDefault()
        togglePlay()
      } else if (e.keyCode === 415) {
        if (!playing) togglePlay()
      } else if (e.keyCode === 19) {
        if (playing) togglePlay()
      } else if (e.key === 'ArrowLeft' || e.keyCode === 412) {
        seekBy(-10_000)
      } else if (e.key === 'ArrowRight' || e.keyCode === 417) {
        seekBy(10_000)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [closePlayer, error, playing, seekBy, showHud, togglePlay])

  const pct = durationMs > 0 ? Math.min(100, Math.max(0, (currentMs / durationMs) * 100)) : 0

  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 100, background: usingAvPlay ? 'transparent' : '#000' }} onMouseMove={showHud}>
      {!usingAvPlay && <video ref={videoRef} src={stream.url} style={{ width: '100%', height: '100%', objectFit: 'contain' }} playsInline />}
      {loading && !error && (
        <div style={{ position: 'fixed', inset: 0, display: 'grid', placeItems: 'center', pointerEvents: 'none' }}>
          <div style={{ padding: '16px 26px', borderRadius: 20, background: '#111017e0', color: '#f5f2fa', textAlign: 'center' }}>
            <div style={{ fontSize: 13, color: '#a69fb5', marginBottom: 4 }}>Carregando mídia…</div>
            <div style={{ fontSize: 18, fontWeight: 700 }}>{stream.title}</div>
          </div>
        </div>
      )}
      {error && (
        <div style={{ position: 'fixed', inset: 0, display: 'grid', placeItems: 'center', background: '#09090be0' }}>
          <div style={{ padding: 28, borderRadius: 20, background: '#171422', color: '#f5f2fa', textAlign: 'center', maxWidth: 460 }}>
            <p style={{ marginBottom: 16 }}>{error}</p>
            <button className="primary-button" onClick={closePlayer} autoFocus><ArrowLeft size={18} /> Voltar</button>
          </div>
        </div>
      )}
      {hudVisible && !error && (
        <div style={{ position: 'fixed', inset: 0, display: 'flex', flexDirection: 'column', justifyContent: 'space-between', padding: 28, pointerEvents: 'none',
          background: 'linear-gradient(180deg, rgba(8,7,11,.86) 0%, transparent 25%, transparent 72%, rgba(8,7,11,.9) 100%)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 16, pointerEvents: 'auto' }}>
            <button className="quiet-button" onClick={closePlayer}><ArrowLeft size={18} /> Voltar</button>
            <h2 style={{ fontSize: 20, fontWeight: 700, color: '#fff', margin: 0 }}>{stream.title}</h2>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, pointerEvents: 'auto' }}>
            {!stream.live && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
                <div style={{ flex: 1, height: 5, borderRadius: 999, background: '#ffffff28', overflow: 'hidden' }}>
                  <div style={{ width: `${pct}%`, height: '100%', background: '#b897ff' }} />
                </div>
                <span style={{ fontSize: 13, color: '#d6d0e0', fontVariantNumeric: 'tabular-nums' }}>
                  {formatMs(currentMs)} / {formatMs(durationMs)}
                </span>
              </div>
            )}
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <button className="primary-button" onClick={togglePlay}>
                {playing ? <Pause size={18} /> : <Play size={18} fill="currentColor" />} {playing ? 'Pausar' : 'Continuar'}
              </button>
              {!stream.live && <>
                <button className="quiet-button" onClick={() => seekBy(-10_000)}><RotateCcw size={16} /> 10s</button>
                <button className="quiet-button" onClick={() => seekBy(10_000)}><RotateCw size={16} /> 10s</button>
              </>}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
