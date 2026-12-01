const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('pluck', {
  home: () => ipcRenderer.invoke('pluck:home'),
  list: query => ipcRenderer.invoke('pluck:list', query),
  genres: kind => ipcRenderer.invoke('pluck:genres', kind),
  detail: id => ipcRenderer.invoke('pluck:detail', id),
  episodes: (id, season, offset) => ipcRenderer.invoke('pluck:episodes', id, season, offset),
  favorite: id => ipcRenderer.invoke('pluck:favorite', id),
  play: id => ipcRenderer.invoke('pluck:play', id),
  importPlaylist: () => ipcRenderer.invoke('pluck:import'),
  importUrl: address => ipcRenderer.invoke('pluck:importUrl', address),
  sync: () => ipcRenderer.invoke('pluck:sync'),
  playbackSettings: () => ipcRenderer.invoke('pluck:playbackSettings'),
  chooseVlc: () => ipcRenderer.invoke('pluck:chooseVlc'),
  setTmdb: secret => ipcRenderer.invoke('pluck:setTmdb', secret),
  showLibrary: () => ipcRenderer.invoke('pluck:showLibrary'),
  showDemo: () => ipcRenderer.invoke('pluck:showDemo'),
})
