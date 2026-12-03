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

function storageKey(email: string) {
  return `pluckplay-profiles:${(email || 'local').toLowerCase()}`
}

export function loadProfiles(email: string): Profile[] {
  try {
    const raw = localStorage.getItem(storageKey(email))
    if (raw) {
      const parsed = JSON.parse(raw)
      if (Array.isArray(parsed) && parsed.length > 0) {
        return parsed.slice(0, MAX_PROFILES).filter(p => p && typeof p.id === 'string' && typeof p.name === 'string')
      }
    }
  } catch { /* Ignora cache inválido. */ }
  const fallbackName = email && email.includes('@') ? email.split('@')[0].slice(0, 18) : 'Principal'
  const initial: Profile[] = [{ id: 'p1', name: fallbackName || 'Principal', avatar: 'violet' }]
  saveProfiles(email, initial)
  return initial
}

export function saveProfiles(email: string, profiles: Profile[]) {
  try {
    localStorage.setItem(storageKey(email), JSON.stringify(profiles.slice(0, MAX_PROFILES)))
  } catch { /* Ignora erro de disco. */ }
}
