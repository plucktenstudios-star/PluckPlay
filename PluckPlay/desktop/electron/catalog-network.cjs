const { ipcMain, net } = require('electron')

const origin = 'https://owslvysogpudchvhrafh.supabase.co'
const routes = /^\/(?:rest\/v1\/pluckplay_(?:titles|episodes|categories)|functions\/v1\/pluckplay-catalog\/(?:status|metadata\/[a-f0-9]{40}))$/

function attachCatalog(window, config) {
  const key = config?.publishableKey
  if (typeof key !== 'string' || !/^sb_publishable_[A-Za-z0-9_-]{15,100}$/.test(key))
    throw new Error('Configuração pública do catálogo inválida.')
  ipcMain.handle('pluck:catalogRequest', async (event, route) => {
    if (event.sender !== window.webContents || event.senderFrame !== window.webContents.mainFrame ||
      typeof route !== 'string' || route.length > 1800 || !route.startsWith('/')) throw new Error('Consulta inválida.')
    const url = new URL(origin + route)
    if (url.origin !== origin || url.hash || !routes.test(url.pathname)) throw new Error('Consulta inválida.')
    const response = await net.fetch(url.href, { headers: { apikey: key, Accept: 'application/json' },
      redirect: 'error', credentials: 'omit', signal: AbortSignal.timeout(12000) })
    if (!response.ok || !response.body) throw new Error('Catálogo temporariamente indisponível.')
    const chunks = []
    let total = 0
    for await (const chunk of response.body) {
      total += chunk.byteLength
      if (total > 512 * 1024) throw new Error('Página muito grande.')
      chunks.push(chunk)
    }
    return JSON.parse(Buffer.concat(chunks, total).toString('utf8'))
  })
  window.once('closed', () => ipcMain.removeHandler('pluck:catalogRequest'))
}

module.exports = { attachCatalog }
