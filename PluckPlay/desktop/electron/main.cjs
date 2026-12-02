const { app, BrowserWindow, Menu, nativeImage } = require('electron')
const fs = require('node:fs/promises')
const { existsSync, mkdtempSync } = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const root = path.resolve(__dirname, '..')
const view = path.join(root, 'dist', 'index.html')
const profile = path.join(root, 'catalog-publico.json')
const publicConfig = app.isPackaged && existsSync(profile) ? profile : null
const pagedProfile = path.join(root, 'catalog-paged.json')
const pagedConfig = app.isPackaged && existsSync(pagedProfile) ? pagedProfile : null
const capture = process.argv.find(arg => arg.startsWith('--capture='))?.slice('--capture='.length)
const useCatalog = (app.isPackaged || process.argv.includes('--catalogo-real')) && !capture
const verifyUI = useCatalog && !publicConfig && process.argv.includes('--verificar-integracao') && process.env.PLUCKPLAY_DESKTOP_DB
const verifyPortable = app.isPackaged && !publicConfig && process.argv.includes('--verificar-portatil') && process.env.PLUCKPLAY_DESKTOP_DB
const windows = new Set()
if (capture || verifyUI || verifyPortable) app.setPath('userData', mkdtempSync(path.join(os.tmpdir(), 'pluckplay-visual-')))
else if (publicConfig || pagedConfig) app.setPath('userData', path.join(app.getPath('appData'), 'PluckPlayPublic'))

function bounded(promise, operation, timeout = 12_000) {
  let timer
  return Promise.race([promise, new Promise((_resolve, reject) => {
    timer = setTimeout(() => reject(new Error(`${operation} excedeu ${timeout / 1000} segundos.`)), timeout)
  })]).finally(() => clearTimeout(timer))
}

function makeWindow(width, height, testing = false) {
  const window = new BrowserWindow({
    width, height, useContentSize: true, enableLargerThanScreen: testing,
    minWidth: 900, minHeight: 620, show: !testing, paintWhenInitiallyHidden: true, backgroundColor: '#09090b',
    autoHideMenuBar: true,
    icon: app.isPackaged ? path.join(root, 'pluckplay.ico') : path.resolve(root, '..', 'assets', 'pluckplay.ico'),
    webPreferences: {
      contextIsolation: true, sandbox: true, nodeIntegration: false,
      backgroundThrottling: !testing,
      partition: testing ? 'visual-check' : undefined,
      preload: useCatalog ? path.join(__dirname, 'preload.cjs') : undefined,
      additionalArguments: [...(publicConfig ? ['--pluckplay-publico'] : []),
        ...(pagedConfig ? ['--pluckplay-paged'] : []),
        ...(app.isPackaged && !verifyPortable ? ['--pluckplay-updates'] : [])],
      zoomFactor: 1,
    },
  })
  windows.add(window)
  window.on('closed', () => windows.delete(window))
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  window.webContents.on('will-navigate', event => event.preventDefault())
  window.webContents.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false))
  return window
}

async function settle(window) {
  await window.webContents.executeJavaScript(`(async () => {
    const deadline = Date.now() + 8000;
    while (!document.querySelector('h1') && Date.now() < deadline)
      await new Promise(resolve => setTimeout(resolve, 30));
    if (!document.querySelector('h1')) throw new Error('Interface indisponível');
    await document.fonts.ready;
    const inView = [...document.images].filter(image => !image.closest('[inert]') && image.getClientRects().length && image.getBoundingClientRect().top <= innerHeight);
    await Promise.race([Promise.allSettled(inView.map(image => image.decode())),
      new Promise(resolve => setTimeout(resolve, 3500))]);
    await new Promise(resolve => setTimeout(resolve, 460));
    const visible = inView.filter(image => image.classList.contains('is-loaded'));
    if (visible.length < 4) throw new Error('Capas locais não carregaram');
    const hidden = document.querySelector('.retained-layer[inert]');
    if (hidden && getComputedStyle(hidden).opacity !== '0') throw new Error('Biblioteca visível por trás dos detalhes.');
  })()`)
}

async function screenshot(output, width, height, detail) {
  const window = makeWindow(width, height, true)
  const errors = []
  window.webContents.on('preload-error', (_event, file, error) => errors.push(file + ': ' + error.message))
  window.webContents.on('console-message', event => {
    if (event.level === 'error') errors.push(event.message)
  })
  try {
    await bounded(window.loadFile(view, detail ? { query: { detail } } : {}), 'Abrir tela', 35_000)
    const devtools = window.webContents.debugger
    devtools.attach('1.3')
    await bounded(devtools.sendCommand('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false }), 'Ajustar viewport')
    await bounded(settle(window), 'Carregar capas')
    if (errors.length) throw new Error(errors.join('\n'))
    const viewport = await window.webContents.executeJavaScript('({ width: innerWidth, height: innerHeight })')
    if (viewport.width !== width || viewport.height !== height) throw new Error('A janela não foi renderizada no tamanho pedido.')
    const { data } = await bounded(devtools.sendCommand('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, fromSurface: true,
      clip: { x: 0, y: 0, width, height, scale: 1 } }), 'Capturar PNG')
    const bitmap = nativeImage.createFromBuffer(Buffer.from(data, 'base64'))
    const actual = bitmap.getSize()
    if (actual.width !== width || actual.height !== height)
      throw new Error(`A captura veio em ${actual.width}x${actual.height} em vez de ${width}x${height}.`)
    await fs.writeFile(output, bitmap.toPNG())
    process.stdout.write(output + '\n')
  } finally { window.destroy() }
}

async function checkCatalogUI(window) {
  await window.webContents.executeJavaScript(`(async () => {
    const wait = async callback => {
      const deadline = Date.now() + 45000;
      while (Date.now() < deadline) {
        const value = callback();
        if (value) return value;
        await new Promise(resolve => setTimeout(resolve, 35));
      }
      throw new Error('A tela esperada não apareceu.');
    };
    if (!window.pluck) throw new Error('Ponte não carregada.');
    await wait(() => document.querySelector('.feature h1'));
    const tabs = [...document.querySelectorAll('.tabs button')];
    const films = tabs.find(button => button.textContent === 'Filmes');
    films.focus();
    films.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
    if (document.activeElement.textContent !== 'Séries') throw new Error('Navegação direcional incorreta.');
    document.activeElement.click();
    await wait(() => document.querySelector('.virtual-row .tile'));
    const grid = document.querySelector('.virtual-grid');
    if (Number(grid.dataset.renderedRows) >= 12) throw new Error('A lista não foi virtualizada.');
    const visibleTitles = [...grid.querySelectorAll('.tile')];
    const series = await window.pluck.list({ kind: 'series', limit: 60 });
    const tiles = new Map(visibleTitles.map(tile => [tile.querySelector('.tile-title').textContent, tile]));
    let item;
    for (const title of series.items.filter(title => tiles.has(title.title))) {
      const detail = await window.pluck.detail(title.id);
      if (detail.seasons.length > 1) { item = tiles.get(title.title); break; }
    }
    if (!item) throw new Error('A amostra não contém uma série com várias temporadas.');
    item.focus();
    item.click();
    const episode = await wait(() => document.querySelector('.episode-track .tile'));
    const alternate = document.querySelector('.season-select button[aria-pressed="false"]');
    if (!alternate) throw new Error('Temporadas ausentes.');
    alternate.click();
    await wait(() => alternate.getAttribute('aria-pressed') === 'true' && !episode.isConnected && document.querySelector('.episode-track .tile'));
    document.querySelector('.back-button').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await wait(() => !document.querySelector('.details') && document.activeElement === item);
    const result = await window.pluck.list({ kind: 'film', limit: 1, offset: 0 });
    if (result.items.length !== 1 || 'url' in result.items[0]) throw new Error('Resposta de catálogo inválida.');

    document.querySelector('button[aria-label="Configurações"]').click();
    const settingsButton = label => [...document.querySelectorAll('.settings-group > button')]
      .find(button => button.querySelector('strong')?.textContent === label);
    const sync = await wait(() => settingsButton('Sincronizar catálogo oficial'));
    sync.click();
    const syncResult = await wait(() => {
      const feedback = document.querySelector('.catalog-sync-feedback')?.textContent;
      return sync.getAttribute('aria-busy') === 'false' && feedback;
    });
    if (!syncResult.startsWith('Catálogo oficial atualizado') && !syncResult.startsWith('Catálogo oficial já está atualizado'))
      throw new Error('Falha na sincronização do catálogo da verificação: ' + syncResult);
    settingsButton('Player e capas').click();
    await wait(() => document.querySelector('#playback-settings input[type="password"]'));
    if (settingsButton('Player e capas').getAttribute('aria-expanded') !== 'true') throw new Error('Os ajustes abriram fora da página.');
  })()`)
}

async function checkPortable(window) {
  const run = script => window.webContents.executeJavaScript(script)
  await bounded(run(`(async () => {
    const settings = await window.pluck.playbackSettings();
    if (!settings.vlcDirectory.replaceAll(String.fromCharCode(92), '/').endsWith('/resources/backend/VLC'))
      throw new Error('LibVLC do pacote indisponível.');
    const home = await window.pluck.home();
    if (home.features.length) throw new Error('O teste portátil requer um perfil novo.');
    const until = Date.now() + 5000;
    while (!document.querySelector('.empty-home button:last-child') && Date.now() < until)
      await new Promise(resolve => setTimeout(resolve, 35));
    if (!document.querySelector('.empty-home button:last-child')) throw new Error('Entrada da demonstração indisponível.');
  })()`), 'Abrir perfil novo')
  await bounded(run("window.pluck.play('demo')"), 'Reproduzir no VLC portátil', 48_000)
  const nextPage = new Promise(resolve => window.webContents.once('did-finish-load', resolve))
  void run("document.querySelector('.empty-home button:last-child').click()").catch(() => {})
  await bounded(nextPage, 'Abrir demonstração')
  await bounded(settle(window), 'Carregar demonstração portátil')
  if (!(await run("document.querySelector('.feature h1')?.textContent.includes('Horizonte')")))
    throw new Error('A demonstração não abriu.')
}

app.whenReady().then(async () => {
  Menu.setApplicationMenu(null)
  if (capture) {
    const output = path.resolve(capture)
    await fs.mkdir(output, { recursive: true })
    for (const [width, height] of [[1280, 800], [1920, 1080]]) {
      await screenshot(path.join(output, `inicio-${width}x${height}.png`), width, height)
    }
    await screenshot(path.join(output, 'detalhe-serie-1280x800.png'), 1280, 800, 'mare')
    app.quit()
  } else {
    const window = makeWindow(1280, 800, !!(verifyUI || verifyPortable))
    if (pagedConfig) require('./catalog-network.cjs').attachCatalog(window, JSON.parse(await fs.readFile(pagedConfig, 'utf8')))
    else if (useCatalog) require('./catalog.cjs').connect(app, window, root, !!verifyPortable, publicConfig)
    if (app.isPackaged && !verifyPortable) require('./updates.cjs').attachUpdates(window, app.getVersion(), Boolean(publicConfig || pagedConfig))
    await window.loadFile(view)
    if (verifyUI) {
      await checkCatalogUI(window)
      process.stdout.write('Electron: navegação, catálogo, sincronização e ajustes na mesma janela verificados.\n')
      window.destroy()
    } else if (verifyPortable) {
      await checkPortable(window)
      process.stdout.write('Executável portátil: SQLite, LibVLC empacotado e demonstração verificados.\n')
      window.destroy()
    }
  }
}).catch(error => {
  process.stderr.write(error.stack + '\n')
  app.exit(1)
})

app.on('window-all-closed', () => { if (!capture) app.quit() })
