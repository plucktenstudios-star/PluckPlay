const { dialog, ipcMain } = require('electron')
const { spawn } = require('node:child_process')
const { existsSync, readFileSync } = require('node:fs')
const path = require('node:path')
const { createInterface } = require('node:readline')

function connect(app, window, root, verifyPlayer = false, publicConfig = null) {
  const packages = path.resolve(root, '..', '..', '.release-work', 'python-tools')
  const runtime = app.isPackaged
    ? path.join(process.resourcesPath, 'backend', 'PluckPlayBackend.exe')
    : process.env.PLUCKPLAY_PYTHON || 'python'
  const startArgs = app.isPackaged ? ['catalog'] : [path.join(root, 'service.py')]
  const playArgs = app.isPackaged ? ['player'] : [path.join(root, 'player_host.py')]
  const env = { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' }
  if (publicConfig) env.PLUCKPLAY_PUBLIC_CONFIG = publicConfig
  else delete env.PLUCKPLAY_PUBLIC_CONFIG
  if (!app.isPackaged && existsSync(packages)) env.PYTHONPATH = [packages, env.PYTHONPATH].filter(Boolean).join(path.delimiter)
  const proc = spawn(runtime, startArgs, {
    cwd: root, env, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'],
  })
  let id = 0
  let closed = false
  const active = new Map()
  const lines = createInterface({ input: proc.stdout })

  function finish(error) {
    closed = true
    for (const value of active.values()) {
      clearTimeout(value.timer)
      value.reject(error)
    }
    active.clear()
  }

  lines.on('line', line => {
    let message
    try { message = JSON.parse(line) } catch { return }
    const request = active.get(message.id)
    if (!request) return
    active.delete(message.id)
    clearTimeout(request.timer)
    if (message.error) request.reject(new Error(message.error))
    else request.resolve(message.value)
  })
  proc.on('error', () => finish(new Error('O serviço do catálogo não abriu.')))
  proc.on('exit', () => finish(new Error('O serviço do catálogo foi encerrado.')))
  proc.stdin.on('error', () => finish(new Error('Falha na conexão com o catálogo.')))
  let activePlayer = null
  function stopPlayer() {
    if (activePlayer && !activePlayer.killed) {
      try { activePlayer.kill() } catch {}
    }
    activePlayer = null
  }
  app.once('before-quit', () => {
    stopPlayer()
    proc.stdin.end()
  })

  function call(operation, args = []) {
    return new Promise((resolve, reject) => {
      if (closed) { reject(new Error('Catálogo indisponível.')); return }
      const number = ++id
      const timeout = ['importPlaylist', 'sync', 'bootstrap'].includes(operation) ? 240_000 : 90_000
      const timer = setTimeout(() => {
        active.delete(number)
        reject(new Error('O catálogo demorou para responder.'))
      }, timeout)
      active.set(number, { resolve, reject, timer })
      proc.stdin.write(JSON.stringify({ id: number, operation, args }) + '\n')
    })
  }

  function native(action, vlcDirectory) {
    const playerEnv = vlcDirectory ? { ...env, VLC_PLUGIN_PATH: path.join(vlcDirectory, 'plugins') } : env
    stopPlayer()
    return new Promise((resolve, reject) => {
      const args = [...playArgs, action]
      if (verifyPlayer) args.push('--verify-native')
      const player = spawn(runtime, args, { cwd: root, env: playerEnv, windowsHide: true, stdio: verifyPlayer ? 'inherit' : 'ignore' })
      activePlayer = player
      player.once('exit', () => { if (activePlayer === player) activePlayer = null })
      player.once('error', () => {
        if (activePlayer === player) activePlayer = null
        reject(new Error('Não foi possível abrir o player nativo.'))
      })
      if (verifyPlayer) player.once('exit', code => code === 0 ? resolve() : reject(new Error('O vídeo de teste não foi reproduzido.')))
      else player.once('spawn', resolve)
    })
  }

  function handler(name, implementation) {
    ipcMain.handle('pluck:' + name, (event, ...args) => {
      if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame)
        throw new Error('Janela inválida.')
      return implementation(...args)
    })
  }

  for (const name of ['home', 'list', 'genres', 'detail', 'episodes', 'favorite', 'enrichTitle'])
    handler(name, (...args) => call(name, args))
  handler('play', async reference => {
    const action = await call('play', [reference])
    const { vlcDirectory } = await call('playbackSettings')
    return native(action, vlcDirectory)
  })
  if (publicConfig) {
    handler('bootstrap', () => call('bootstrap'))
    return
  }
  for (const name of ['sync', 'playbackSettings', 'setTmdb']) handler(name, (...args) => call(name, args))
  handler('supabaseKey', () => {
    const file = path.join(root, 'tmdb-proxy.json')
    if (!existsSync(file)) return ''
    try { return JSON.parse(readFileSync(file, 'utf8')).publishableKey || '' } catch { return '' }
  })
  handler('showLibrary', () => window.loadFile(path.join(root, 'dist', 'index.html')))
  handler('showDemo', () => window.loadFile(path.join(root, 'dist', 'index.html'), { query: { demo: '1' } }))
  handler('chooseVlc', async () => {
    const chosen = await dialog.showOpenDialog(window, {
      title: 'Selecionar vlc.exe', properties: ['openFile'],
      filters: [{ name: 'Executável do VLC', extensions: ['exe'] }],
    })
    return chosen.canceled ? null : call('setVlc', [chosen.filePaths[0]])
  })
  handler('importUrl', address => call('importPlaylist', [address, 'url']))
  handler('import', async () => {
    const chosen = await dialog.showOpenDialog(window, {
      title: 'Escolher uma playlist M3U', properties: ['openFile'],
      filters: [{ name: 'Playlists M3U', extensions: ['m3u', 'm3u8'] }],
    })
    return chosen.canceled ? null : call('importPlaylist', [chosen.filePaths[0]])
  })
}

module.exports = { connect }
