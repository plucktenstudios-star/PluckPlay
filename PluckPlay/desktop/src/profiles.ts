export interface ProfileAvatar {
  id: string
  label: string
  bg: string
  accent: string
  emoji: string
}

export interface Profile {
  id: string
  name: string
  avatar: string
}

export interface CloudWatchItem {
  key: string
  title: string
  kind: 'film' | 'series'
  poster?: string
  progress: number
  resumeLabel?: string
  updated: number
}

export interface CloudFavoriteItem {
  key: string
  title: string
  kind: 'film' | 'series'
  poster?: string
}

export interface ProfileCloudState {
  favorites: CloudFavoriteItem[]
  watching: CloudWatchItem[]
}

export function mediaSyncKey(kind: string, title: string): string {
  const norm = (title || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
  return `${kind}:${norm}`
}

export const AVATARS: ProfileAvatar[] = [
  { id: 'violet', label: 'Violeta', bg: 'linear-gradient(135deg, #9868ff, #5b28c9)', accent: '#e7dbff', emoji: '🎬' },
  { id: 'indigo', label: 'Índigo', bg: 'linear-gradient(135deg, #6366f1, #3730a3)', accent: '#e0e7ff', emoji: '🍿' },
  { id: 'cyan', label: 'Ciano', bg: 'linear-gradient(135deg, #06b6d4, #0e7490)', accent: '#cffafe', emoji: '🚀' },
  { id: 'emerald', label: 'Esmeralda', bg: 'linear-gradient(135deg, #10b981, #047857)', accent: '#d1fae5', emoji: '🎧' },
  { id: 'rose', label: 'Rosa', bg: 'linear-gradient(135deg, #f43f5e, #be123c)', accent: '#ffe4e6', emoji: '✨' },
  { id: 'amber', label: 'Âmbar', bg: 'linear-gradient(135deg, #f59e0b, #b45309)', accent: '#fef3c7', emoji: '⚡' },
  { id: 'fuchsia', label: 'Magenta', bg: 'linear-gradient(135deg, #d946ef, #86198f)', accent: '#fae8ff', emoji: '🎮' },
  { id: 'slate', label: 'Obsidiana', bg: 'linear-gradient(135deg, #475569, #1e293b)', accent: '#e2e8f0', emoji: '🌙' },
]

export const MAX_PROFILES = 4

export function avatarById(id: string): ProfileAvatar {
  return AVATARS.find(item => item.id === id) ?? AVATARS[0]
}

const SUPABASE_ORIGIN = 'https://owslvysogpudchvhrafh.supabase.co'

function storageKey(email: string) {
  return `pluckplay-profiles:${(email || 'local').toLowerCase()}`
}

function sanitizeProfiles(list: unknown): Profile[] {
  if (!Array.isArray(list)) return []
  return list
    .slice(0, MAX_PROFILES)
    .filter((p): p is Profile => Boolean(p && typeof p.id === 'string' && typeof p.name === 'string' && typeof p.avatar === 'string' && p.name.trim()))
    .map(p => ({ id: p.id, name: p.name.trim().slice(0, 24), avatar: p.avatar }))
}

export function loadProfiles(email: string): Profile[] {
  try {
    const raw = localStorage.getItem(storageKey(email))
    if (raw) return sanitizeProfiles(JSON.parse(raw))
  } catch { /* Ignora cache inválido. */ }
  return []
}

export function saveProfiles(email: string, profiles: Profile[]) {
  try {
    localStorage.setItem(storageKey(email), JSON.stringify(sanitizeProfiles(profiles)))
  } catch { /* Ignora erro de disco. */ }
}

export async function fetchCloudProfiles(accessToken: string, apikey: string, email: string): Promise<Profile[] | null> {
  if (!accessToken || !apikey) return null
  try {
    const response = await fetch(`${SUPABASE_ORIGIN}/auth/v1/user`, {
      method: 'GET',
      headers: {
        apikey,
        Authorization: `Bearer ${accessToken}`,
      },
    })
    if (!response.ok) return null
    const data = await response.json() as { user_metadata?: { pluckplay_profiles?: unknown } }
    const raw = data?.user_metadata?.pluckplay_profiles
    if (!Array.isArray(raw)) return []
    const cloud = sanitizeProfiles(raw)
    saveProfiles(email, cloud)
    return cloud
  } catch {
    return null
  }
}

export async function saveCloudProfiles(accessToken: string, apikey: string, email: string, profiles: Profile[]): Promise<boolean> {
  const clean = sanitizeProfiles(profiles)
  saveProfiles(email, clean)
  if (!accessToken || !apikey) return false
  try {
    const response = await fetch(`${SUPABASE_ORIGIN}/auth/v1/user`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        apikey,
        Authorization: `Bearer ${accessToken}`,
      },
      body: JSON.stringify({ data: { pluckplay_profiles: clean } }),
    })
    return response.ok
  } catch {
    return false
  }
}

function stateStorageKey(email: string, profileId: string) {
  return `pluckplay-state:${(email || 'local').toLowerCase()}:${profileId}`
}

export function loadLocalProfileState(email: string, profileId: string): ProfileCloudState {
  try {
    const raw = localStorage.getItem(stateStorageKey(email, profileId))
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<ProfileCloudState>
      return {
        favorites: Array.isArray(parsed.favorites) ? parsed.favorites.slice(0, 30) : [],
        watching: Array.isArray(parsed.watching) ? parsed.watching.slice(0, 10) : [],
      }
    }
  } catch { /* Ignora cache inválido. */ }
  return { favorites: [], watching: [] }
}

export function saveLocalProfileState(email: string, profileId: string, state: ProfileCloudState) {
  try {
    localStorage.setItem(stateStorageKey(email, profileId), JSON.stringify({
      favorites: state.favorites.slice(0, 30),
      watching: state.watching.slice(0, 10),
    }))
  } catch { /* Ignora erro de disco. */ }
}

export async function fetchCloudProfileState(
  accessToken: string,
  apikey: string,
  email: string,
  profileId: string,
): Promise<ProfileCloudState | null> {
  if (!accessToken || !apikey || !profileId) return null
  try {
    const response = await fetch(`${SUPABASE_ORIGIN}/auth/v1/user`, {
      method: 'GET',
      headers: { apikey, Authorization: `Bearer ${accessToken}` },
    })
    if (!response.ok) return null
    const data = await response.json() as { user_metadata?: { pluckplay_state?: Record<string, ProfileCloudState> } }
    const raw = data?.user_metadata?.pluckplay_state?.[profileId]
    const clean: ProfileCloudState = {
      favorites: Array.isArray(raw?.favorites) ? raw.favorites.slice(0, 30) : [],
      watching: Array.isArray(raw?.watching) ? raw.watching.slice(0, 10) : [],
    }
    saveLocalProfileState(email, profileId, clean)
    return clean
  } catch {
    return null
  }
}

let stateWriteQueue: Promise<unknown> = Promise.resolve()

export function saveCloudProfileState(
  accessToken: string,
  apikey: string,
  email: string,
  profileId: string,
  state: ProfileCloudState,
): Promise<boolean> {
  const clean: ProfileCloudState = {
    favorites: state.favorites.slice(0, 30),
    watching: state.watching.slice(0, 10),
  }
  saveLocalProfileState(email, profileId, clean)
  if (!accessToken || !apikey || !profileId) return Promise.resolve(false)
  const run = async (): Promise<boolean> => {
    try {
      const getRes = await fetch(`${SUPABASE_ORIGIN}/auth/v1/user`, {
        method: 'GET',
        headers: { apikey, Authorization: `Bearer ${accessToken}` },
      })
      if (!getRes.ok) return false
      const existing = ((await getRes.json()) as { user_metadata?: { pluckplay_state?: Record<string, ProfileCloudState> } })?.user_metadata?.pluckplay_state ?? {}
      const nextMap = { ...existing, [profileId]: clean }
      const response = await fetch(`${SUPABASE_ORIGIN}/auth/v1/user`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          apikey,
          Authorization: `Bearer ${accessToken}`,
        },
        body: JSON.stringify({ data: { pluckplay_state: nextMap } }),
      })
      return response.ok
    } catch {
      return false
    }
  }
  const next = stateWriteQueue.then(run, run)
  stateWriteQueue = next.catch(() => false)
  return next
}
