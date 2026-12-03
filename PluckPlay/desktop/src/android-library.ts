import { demonstration, type Library, type TitleMetadata } from './library'

export interface AndroidBridge {
  playDemo(): void
  checkUpdates?: () => void
  hasCatalog?: () => boolean
  catalogRequest?: (id: number, path: string) => void
  hasLocalLibrary?: () => boolean
  supabaseKey?: () => string
  version?: () => string
  isLiteMode?: () => boolean
  call?: (id: number, operation: string, args: string) => void
  importUrl?: (id: number, address: string) => void
  pickPlaylist?: (id: number) => void
  sync?: (id: number) => void
  play?: (id: number, reference: string) => void
  startQrImport?: () => string
  stopQrImport?: () => void
}

export type LocalAndroidLibrary = Library & {
  clear: () => Promise<string>
  enrichTitle: (id: string, full: boolean) => Promise<TitleMetadata>
}

export function androidLocalLibrary(bridge: AndroidBridge): LocalAndroidLibrary {
  let sequence = 0
  const pending = new Map<number, { resolve: (value: unknown) => void; reject: (reason?: unknown) => void }>()

  window.addEventListener('pluckplay:local', event => {
    const { id, body, error } = (event as CustomEvent<{ id: number; body: string | null; error: string | null }>).detail
    const entry = pending.get(id)
    if (!entry) return
    pending.delete(id)
    if (error) {
      entry.reject(new Error(error))
      return
    }
    try {
      entry.resolve(body === null ? null : JSON.parse(body))
    } catch (failure) {
      entry.reject(failure)
    }
  })

  function invoke<T>(dispatch: (id: number) => void, timeoutMs = 20_000): Promise<T> {
    return new Promise<T>((resolve, reject) => {
      const id = ++sequence
      const timer = window.setTimeout(() => {
        pending.delete(id)
        reject(new Error('A operação demorou para responder.'))
      }, timeoutMs)
      pending.set(id, {
        resolve: value => { window.clearTimeout(timer); resolve(value as T) },
        reject: reason => { window.clearTimeout(timer); reject(reason) },
      })
      try {
        dispatch(id)
      } catch (failure) {
        window.clearTimeout(timer)
        pending.delete(id)
        reject(failure)
      }
    })
  }

  const call = <T>(operation: string, args: unknown[] = []) =>
    invoke<T>(id => bridge.call?.(id, operation, JSON.stringify(args)))

  return {
    ...demonstration,
    home: () => call('home'),
    list: query => call('list', [query]),
    genres: kind => call('genres', [kind ?? null]),
    detail: id => call('detail', [id]),
    episodes: (id, season, offset) => call('episodes', [id, season, offset]),
    favorite: id => call('favorite', [id]),
    play: id => invoke<void>(idNumber => bridge.play?.(idNumber, id)),
    importPlaylist: () => invoke<string | null>(id => bridge.pickPlaylist?.(id), 300_000),
    importUrl: address => invoke<string>(id => bridge.importUrl?.(id, address), 300_000),
    sync: () => invoke<string>(id => bridge.sync?.(id), 300_000),
    playbackSettings: () => call('playbackSettings'),
    setTmdb: secret => call('setTmdb', [secret]),
    enrichTitle: (id, full) => call('enrichTitle', [id, full]),
    clear: () => call<string>('clear'),
  }
}
