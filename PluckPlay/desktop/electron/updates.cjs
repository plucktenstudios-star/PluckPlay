const { app, dialog, ipcMain, net, shell } = require('electron')
const { spawn } = require('node:child_process')
const { createHash } = require('node:crypto')
const fs = require('node:fs/promises')
const { constants: fsConstants, createReadStream, createWriteStream, existsSync } = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { Readable } = require('node:stream')
const { pipeline } = require('node:stream/promises')

const repository = 'plucktenstudios-star/PluckPlay-Releases'
const api = `https://api.github.com/repos/${repository}/releases?per_page=15`
const download = `https://github.com/${repository}/releases/download/`
const versionPattern = /^(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-preview\.(\d{1,6}))?$/
const filenamePattern = /^PluckPlay-(.+?)(-Publico)?-Windows-x64(?:-Setup\.exe|\.zip)$/
const day = 86_400_000

function parseVersion(value) {
  const parts = versionPattern.exec(value)
  return parts ? [Number(parts[1]), Number(parts[2]), Number(parts[3]), parts[4] ? Number(parts[4]) : Infinity] : null
}

function compare(a, b) {
  for (let index = 0; index < a.length; index++) {
    if (a[index] !== b[index]) return a[index] > b[index] ? 1 : -1
  }
  return 0
}

function selectUpdate(releases, installed, publicMode) {
  const current = parseVersion(installed)
  if (!current || !Array.isArray(releases)) throw new Error('Formato de versão inválido.')
  let newest = current
  let selected = null
  for (const release of releases) {
    const tag = release?.tag_name
    if (release?.draft || typeof tag !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(tag)) continue
    if (!Array.isArray(release.assets)) continue
    for (const asset of release.assets) {
      if (asset?.state !== 'uploaded' || typeof asset.name !== 'string') continue
      const match = filenamePattern.exec(asset.name)
      if (!match || Boolean(match[2]) !== publicMode) continue
      const version = parseVersion(match[1])
      const url = `${download}${tag}/${asset.name}`
      if (!version || compare(version, current) <= 0 || asset.browser_download_url !== url) continue
      const order = compare(version, newest)
      const isSetup = asset.name.endsWith('-Setup.exe')
      const selectedIsSetup = Boolean(selected?.url.endsWith('-Setup.exe'))
      if (order < 0 || (order === 0 && (!isSetup || selectedIsSetup))) continue
      newest = version
      const shaName = asset.name.replace(/\.(?:exe|zip)$/, '.sha256')
      const shaAsset = release.assets.find(item => item?.state === 'uploaded' && item?.name === shaName && item?.browser_download_url === `${download}${tag}/${shaName}`)
      selected = { version: match[1], url, sha256Url: shaAsset ? shaAsset.browser_download_url : null }
    }
  }
  return selected
}

async function listReleases() {
  const response = await net.fetch(api, {
    headers: { Accept: 'application/vnd.github+json' }, credentials: 'omit', redirect: 'error',
    signal: AbortSignal.timeout(9000),
  })
  if (!response.ok || !response.body) throw new Error('A lista de versões está temporariamente indisponível.')
  const chunks = []
  let bytes = 0
  for await (const chunk of response.body) {
    bytes += chunk.length
    if (bytes > 1048576) throw new Error('A lista de versões ultrapassou o tamanho esperado.')
    chunks.push(chunk)
  }
  return JSON.parse(Buffer.concat(chunks, bytes).toString('utf8'))
}

function runCommand(command, args) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { windowsHide: true, stdio: 'ignore' })
    child.once('error', reject)
    child.once('exit', code => code === 0 ? resolve() : reject(new Error(`${command} falhou (${code}).`)))
  })
}

async function downloadAndApply(window, update) {
  const isInstaller = update.url.endsWith('-Setup.exe')
  const exe = app.getPath('exe')
  const installDir = path.dirname(exe)
  if (!isInstaller) {
    try {
      await fs.access(installDir, fsConstants.W_OK)
    } catch {
      await shell.openExternal(update.url)
      return
    }
  }

  const workDir = await fs.mkdtemp(path.join(os.tmpdir(), 'pluckplay-update-'))
  const archive = path.join(workDir, isInstaller ? 'PluckPlay-Setup.exe' : 'update.zip')
  const stage = path.join(workDir, 'stage')
  const baseTitle = window.isDestroyed() ? 'PluckPlay' : window.getTitle()

  try {
    const response = await net.fetch(update.url, {
      headers: { Accept: 'application/octet-stream' }, credentials: 'omit', redirect: 'follow',
      signal: AbortSignal.timeout(10 * 60_000),
    })
    if (!response.ok || !response.body) throw new Error('Não foi possível baixar a atualização.')
    const maxDownloadBytes = 450 * 1024 * 1024
    const total = Number(response.headers.get('content-length') || 0)
    if (total > maxDownloadBytes) throw new Error('O arquivo de atualização ultrapassou o tamanho permitido.')
    let received = 0
    const hasher = createHash('sha256')
    const reader = Readable.fromWeb(response.body)
    reader.on('data', chunk => {
      received += chunk.length
      if (received > maxDownloadBytes) {
        reader.destroy(new Error('O arquivo de atualização ultrapassou o tamanho permitido.'))
        return
      }
      hasher.update(chunk)
      if (!window.isDestroyed() && total > 0) {
        const fraction = Math.min(1, received / total)
        window.setProgressBar(fraction)
        window.setTitle(`${baseTitle} — Baixando atualização (${Math.round(fraction * 100)}%)`)
      }
    })
    await pipeline(reader, createWriteStream(archive))

    if (update.sha256Url) {
      const shaResponse = await net.fetch(update.sha256Url, {
        headers: { Accept: 'text/plain' }, credentials: 'omit', redirect: 'follow',
        signal: AbortSignal.timeout(15_000),
      })
      if (!shaResponse.ok) throw new Error('Não foi possível verificar a integridade da atualização.')
      const expectedMatch = /\b([a-f0-9]{64})\b/i.exec(await shaResponse.text())
      const actualHash = hasher.digest('hex')
      if (!expectedMatch || expectedMatch[1].toLowerCase() !== actualHash) {
        throw new Error('Falha na verificação SHA-256 do arquivo de atualização.')
      }
    }

    if (isInstaller) {
      if (!window.isDestroyed()) {
        window.setProgressBar(-1)
        window.destroy()
      }
      const installer = spawn(archive, [
        '/SILENT', '/CLOSEAPPLICATIONS', '/RESTARTAPPLICATIONS', '/NORESTART', `/DIR=${installDir}`,
      ], { detached: true, stdio: 'ignore' })
      installer.unref()
      app.exit(0)
      return
    }

    if (!window.isDestroyed()) {
      window.setProgressBar(2)
      window.setTitle(`${baseTitle} — Preparando atualização…`)
    }
    await fs.mkdir(stage, { recursive: true })
    const escapePs = value => value.replaceAll("'", "''")
    await runCommand('powershell.exe', [
      '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-Command',
      `Add-Type -AssemblyName System.IO.Compression.FileSystem; [System.IO.Compression.ZipFile]::ExtractToDirectory('${escapePs(archive)}', '${escapePs(stage)}')`,
    ])
    const extracted = path.join(stage, 'PluckPlay')
    if (!existsSync(path.join(extracted, 'PluckPlay.exe'))) {
      throw new Error('O pacote de atualização está incompleto.')
    }

    const script = path.join(workDir, 'apply.ps1')
    await fs.writeFile(script, [
      `$pidToWait = ${process.pid}`,
      `$dir = '${escapePs(installDir)}'`,
      'try { Wait-Process -Id $pidToWait -Timeout 12 -ErrorAction SilentlyContinue } catch {}',
      'Start-Sleep -Milliseconds 500',
      'Get-Process -Name PluckPlay,PluckPlayBackend -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($dir, [System.StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force -ErrorAction SilentlyContinue',
      'Start-Sleep -Milliseconds 300',
      `& robocopy '${escapePs(extracted)}' $dir /E /R:5 /W:1 /NP /NFL /NDL | Out-Null`,
      `Start-Process -FilePath '${escapePs(exe)}'`,
      `Remove-Item -LiteralPath '${escapePs(workDir)}' -Recurse -Force -ErrorAction SilentlyContinue`,
    ].join('\r\n'), 'utf8')

    if (!window.isDestroyed()) {
      window.setProgressBar(-1)
      window.destroy()
    }
    const updater = spawn('powershell.exe', ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', script], {
      detached: true, windowsHide: true, stdio: 'ignore',
    })
    updater.unref()
    app.exit(0)
  } catch (error) {
    if (!window.isDestroyed()) {
      window.setProgressBar(-1)
      window.setTitle(baseTitle)
    }
    await fs.rm(workDir, { recursive: true, force: true }).catch(() => {})
    throw error
  }
}

function attachUpdates(window, installed, publicMode) {
  let checking = false
  let updating = false
  let lastChecked = 0
  async function check(manual) {
    if (checking || updating || (!manual && Date.now() - lastChecked < day)) return
    checking = true
    try {
      const update = selectUpdate(await listReleases(), installed, publicMode)
      lastChecked = Date.now()
      if (window.isDestroyed()) return
      if (update) {
        const result = await dialog.showMessageBox(window, {
          type: 'info', title: 'PluckPlay', message: 'Atualização disponível',
          detail: `A versão ${update.version} está pronta. O PluckPlay vai baixar e atualizar automaticamente, mantendo suas playlists, favoritos e histórico.`,
          buttons: ['Atualizar agora', 'Mais tarde'], defaultId: 0, cancelId: 1, noLink: true,
        })
        if (result.response === 0) {
          updating = true
          try {
            await downloadAndApply(window, update)
          } catch {
            if (!window.isDestroyed()) {
              const fallback = await dialog.showMessageBox(window, {
                type: 'warning', title: 'PluckPlay',
                message: 'Não foi possível atualizar automaticamente.',
                detail: 'Deseja abrir o navegador para baixar a nova versão manualmente?',
                buttons: ['Abrir navegador', 'Fechar'], defaultId: 0, cancelId: 1, noLink: true,
              })
              if (fallback.response === 0) await shell.openExternal(update.url)
            }
          } finally {
            updating = false
          }
        }
      } else if (manual) {
        await dialog.showMessageBox(window, { type: 'info', title: 'PluckPlay', message: 'Você já tem a versão mais recente.' })
      }
    } catch {
      if (manual && !window.isDestroyed()) await dialog.showMessageBox(window, {
        type: 'warning', title: 'PluckPlay', message: 'Não foi possível consultar as versões agora.',
      })
    } finally {
      checking = false
    }
  }
  ipcMain.handle('pluck:checkUpdates', event => {
    if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame)
      throw new Error('Janela inválida.')
    return check(true)
  })
  window.once('closed', () => ipcMain.removeHandler('pluck:checkUpdates'))
  window.webContents.once('did-finish-load', () => void check(false))
}

module.exports = { attachUpdates, selectUpdate }
