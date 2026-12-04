const SUPABASE_ORIGIN = 'https://owslvysogpudchvhrafh.supabase.co'
const STORAGE_KEY = 'pluckplay-auth-session'

export interface AuthSession {
  accessToken: string
  refreshToken: string
  expiresAt: number
  email: string
}

export function loadSession(): AuthSession | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<AuthSession>
    if (parsed.accessToken && parsed.refreshToken && parsed.email) {
      return {
        accessToken: parsed.accessToken,
        refreshToken: parsed.refreshToken,
        expiresAt: Number(parsed.expiresAt ?? 0),
        email: parsed.email,
      }
    }
  } catch { /* Sessão inválida é ignorada. */ }
  return null
}

export function saveSession(session: AuthSession) {
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(session)) } catch { /* Ignora erro de disco. */ }
}

export function clearSession() {
  try { localStorage.removeItem(STORAGE_KEY) } catch { /* Ignora erro de disco. */ }
}

async function tokenRequest(grantType: 'password' | 'refresh_token', body: Record<string, string>, apikey: string, fallbackEmail = ''): Promise<AuthSession> {
  let response: Response
  try {
    response = await fetch(`${SUPABASE_ORIGIN}/auth/v1/token?grant_type=${grantType}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        apikey,
      },
      body: JSON.stringify(body),
    })
  } catch {
    throw new Error('Não foi possível conectar ao servidor.')
  }
  const data = await response.json().catch(() => ({})) as {
    access_token?: string
    refresh_token?: string
    expires_in?: number
    user?: { email?: string }
    error_description?: string
    msg?: string
  }
  if (!response.ok || !data.access_token || !data.refresh_token) {
    const raw = (data.error_description || data.msg || '').toLowerCase()
    if (raw.includes('invalid login') || raw.includes('invalid_credentials')) {
      throw new Error('E-mail ou senha incorretos.')
    }
    if (raw.includes('email not confirmed')) {
      throw new Error('Confirme o e-mail da conta no Supabase antes de entrar.')
    }
    throw new Error('Não foi possível entrar agora. Confira seus dados.')
  }
  const session: AuthSession = {
    accessToken: data.access_token,
    refreshToken: data.refresh_token,
    expiresAt: Date.now() + (data.expires_in ?? 3600) * 1000,
    email: data.user?.email || body.email || fallbackEmail,
  }
  saveSession(session)
  return session
}

export function loginWithPassword(email: string, password: string, apikey: string): Promise<AuthSession> {
  return tokenRequest('password', { email: email.trim(), password }, apikey, email.trim())
}

let refreshInFlight: Promise<AuthSession | null> | null = null

export async function refreshSession(session: AuthSession, apikey: string): Promise<AuthSession | null> {
  const latest = loadSession()
  const current = latest && latest.email === session.email && latest.expiresAt > session.expiresAt ? latest : session
  if (current.expiresAt > Date.now() + 60_000) return current
  if (refreshInFlight) return refreshInFlight
  refreshInFlight = (async () => {
    try {
      return await tokenRequest('refresh_token', { refresh_token: current.refreshToken }, apikey, current.email)
    } catch (error) {
      if (error instanceof Error && error.message === 'Não foi possível conectar ao servidor.') {
        return current.expiresAt > Date.now() ? current : null
      }
      clearSession()
      return null
    } finally {
      refreshInFlight = null
    }
  })()
  return refreshInFlight
}

export async function fetchRemoteCatalogUrl(accessToken: string, apikey: string): Promise<string> {
  if (!accessToken || !apikey) return ''
  try {
    const response = await fetch(`${SUPABASE_ORIGIN}/rest/v1/pluckplay_config?key=eq.catalog_url&select=value&limit=1`, {
      headers: {
        Accept: 'application/json',
        apikey,
        Authorization: `Bearer ${accessToken}`,
      },
    })
    if (!response.ok) return ''
    const rows = await response.json() as Array<{ value?: string }>
    const url = rows?.[0]?.value?.trim() || ''
    return /^https?:\/\//i.test(url) ? url : ''
  } catch {
    return ''
  }
}
