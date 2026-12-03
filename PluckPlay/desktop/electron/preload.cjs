const { contextBridge, ipcRenderer } = require('electron')

const publicMode = process.argv.includes('--pluckplay-publico')
const paged = process.argv.includes('--pluckplay-paged')
const library = {
  publicMode,
  home: () => ipcRenderer.invoke('pluck:home'),
  list: query => ipcRenderer.invoke('pluck:list', query),
  genres: kind => ipcRenderer.invoke('pluck:genres', kind),
  detail: id => ipcRenderer.invoke('pluck:detail', id),
  enrichTitle: (id, full) => ipcRenderer.invoke('pluck:enrichTitle', id, full),
  episodes: (id, season, offset) => ipcRenderer.invoke('pluck:episodes', id, season, offset),
  favorite: id => ipcRenderer.invoke('pluck:favorite', id),
  play: id => ipcRenderer.invoke('pluck:play', id),
}

if (process.argv.includes('--pluckplay-updates')) library.checkUpdates = () => ipcRenderer.invoke('pluck:checkUpdates')

if (publicMode) library.bootstrap = () => ipcRenderer.invoke('pluck:bootstrap')
else Object.assign(library, {
  importPlaylist: () => ipcRenderer.invoke('pluck:import'),
  importUrl: address => ipcRenderer.invoke('pluck:importUrl', address),
  sync: () => ipcRenderer.invoke('pluck:sync'),
  playbackSettings: () => ipcRenderer.invoke('pluck:playbackSettings'),
  chooseVlc: () => ipcRenderer.invoke('pluck:chooseVlc'),
  setTmdb: secret => ipcRenderer.invoke('pluck:setTmdb', secret),
  showLibrary: () => ipcRenderer.invoke('pluck:showLibrary'),
  showDemo: () => ipcRenderer.invoke('pluck:showDemo'),
  supabaseKey: () => ipcRenderer.invoke('pluck:supabaseKey'),
})

contextBridge.exposeInMainWorld('pluck', paged ? { publicMode: true, checkUpdates: library.checkUpdates,
  catalogRequest: route => ipcRenderer.invoke('pluck:catalogRequest', route) } : library)
