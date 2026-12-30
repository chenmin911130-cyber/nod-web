export type Day = { day: string; cost_usd: number; stt_seconds: number; llm_tokens: number }
export type Overview = {
  users: number
  signups_today: number
  no_consent: number
  open_sessions: number
  live_ws: number
  live_listening: number
  live_generating: number
  errors_1h: number
  quota_blocks_1h: number
  ws_rejected_1h: number
  feedback: number
  stt_seconds_today: number
  cost_usd_today: number
  days: Day[]
  top_users: { user_id: string; cost_usd: number }[]
  quota_disabled: boolean
  global_daily_budget_usd: number
  daily_stt_seconds: number
  plan_stt_seconds: Record<string, number>
}

export type User = {
  id: string
  email: string
  name: string
  consent: boolean
  google: boolean
  created_at: string
  stt_seconds: number
  llm_tokens: number
  cost_usd: number
  sessions: number
  last_seen: string | null
  stt_limit_seconds: number | null
}

type Saved = { id: string; mode: string; started_at: string; stt_seconds: number; cost_usd: number }
export type Detail = User & {
  usage: {
    ok: boolean; reason: string; quota_disabled: boolean; plan: string; plan_name: string
    stt_seconds: number; stt_limit: number; daily_stt_seconds: number; daily_stt_limit: number
    llm_tokens: number; llm_limit: number; sessions: number; session_limit: number
    daily_cost_usd: number; daily_cost_limit: number
  }
  history: Saved[]
}
export type Session = Saved & {
  user_id: string; email: string; ended_at: string | null; llm_tokens: number; discarded: boolean
}
export type Feedback = { id: string; user_id: string; email: string; message: string; created_at: string }
export type RecordingDay = {
  day: string; recordings: number; seconds: number; users: number; users_at_limit: number
}
export type RecordingUser = {
  user_id: string; email: string; recordings: number; seconds: number; limit_seconds: number | null; at_limit: boolean
}

export const sessionState = (s: Pick<Session, 'discarded' | 'ended_at'>) =>
  s.discarded ? 'Discarded' : s.ended_at ? 'Ended' : 'Not closed'
const modes: Record<string, string> = { interview: 'Live Q&A', meeting: 'Meeting', translate: 'Translate', lecture: 'Lecture' }
export const modeName = (mode: string) => modes[mode] || mode || 'Session'
export const userName = (user: User) => user.name || user.email || user.id
export const userLink = (id: string) => `#user-detail/${encodeURIComponent(id)}`
export const plural = (n: number, noun: string) => `${n.toLocaleString('en-US')} ${noun}${n === 1 ? '' : 's'}`
export const round1 = (v: number) => Math.round(v * 10) / 10
export const money = (v: number) => v > 0 && v < 0.0001 ? '<$0.0001' : '$' + v.toFixed(!v || v >= 1 ? 2 : v < 0.1 ? 4 : 3)
export const usd = (v: number) => Number.isInteger(v) ? '$' + v : money(v)
export const compact = (n: number) => n < 1e4 ? n.toLocaleString('en-US') : n < 1e6 ? round1(n / 1e3) + 'K' : round1(n / 1e6) + 'M'
export const limit = (s: number) => s > 0 && s < 60 ? `${s} s` : s <= 2 * 3600 ? `${round1(s / 60)} min` : `${round1(s / 3600)} h`
export const duration = (s: number) => s > 0 && s < 60 ? `${Math.round(s)} s` : limit(s)
const pad = (n: number) => String(n).padStart(2, '0')
export function clock(seconds: number) {
  const s = Math.round(seconds), h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60)
  return `${h ? h + ':' + pad(m) : m}:${pad(s % 60)}`
}

// SQLite timestamps may lack an offset. The server stores them in UTC.
export function timestamp(t: string) {
  return Date.parse(/(Z|[+-]\d\d:\d\d)$/i.test(t) ? t : t + 'Z')
}
export const utcDay = (ms = Date.now()) => new Date(ms).toISOString().slice(0, 10)
export const dayLabel = (day: string, long = false) => new Date(day + 'T00:00:00Z').toLocaleDateString('en-US', {
  timeZone: 'UTC', month: 'short', day: 'numeric', weekday: long ? 'short' : undefined,
})
export function dates(utc: boolean) {
  const options = { timeZone: utc ? 'UTC' : undefined, hourCycle: 'h23' } as const
  const date = new Intl.DateTimeFormat('en-US', { ...options, month: 'short', day: 'numeric' })
  const time = new Intl.DateTimeFormat('en-US', { ...options, hour: '2-digit', minute: '2-digit' })
  const full = new Intl.DateTimeFormat('en-US', { ...options, month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' })
  return {
    date: (t: string) => date.format(timestamp(t)),
    time: (t: string) => time.format(timestamp(t)),
    full: (t: string) => full.format(timestamp(t)),
    day: (t: number) => {
      const d = new Date(t)
      return utc ? utcDay(t) : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
    },
    ago(t: string) {
      const m = (Date.now() - timestamp(t)) / 60000
      if (m < 60) return `${Math.max(1, Math.round(m))} min ago`
      if (m < 1440) return `${Math.round(m / 60)} h ago`
      return m < 43200 ? `${Math.round(m / 1440)} d ago` : date.format(timestamp(t))
    },
  }
}

export function calendar(days: Day[], today: string) {
  if (!days.length) return []
  const byDay = new Map(days.map(d => [d.day, d]))
  const points = []
  const end = Date.parse(today > days[0].day ? today : days[0].day)
  for (let t = Date.parse(days[days.length - 1].day); t <= end; t += 86400000) {
    const day = utcDay(t)
    points.push({ day, record: byDay.get(day) })
  }
  return points
}

export function quotaMinutes(input: string) {
  const value = input.trim().replace(',', '.')
  const n = Number(value)
  return /^(?:\d+\.?\d*|\.\d+)$/.test(value) && n * 60 <= 2147483647 ? n : NaN
}

export function quotaImpact(minutes: number | null, plan: number, usage: Detail['usage']) {
  if (usage.quota_disabled) return { hot: false, text: 'Limits are off on the server. This will be saved but not enforced until they’re on.' }
  // Match Python round() at half-second boundaries.
  const raw = minutes == null ? plan : minutes * 60
  const seconds = raw % 2 === 0.5 ? Math.floor(raw) : Math.round(raw)
  if (!seconds) return { hot: true, text: 'This blocks new sessions right away.' }
  if (seconds <= usage.stt_seconds) return { hot: true, text: 'Already used up. This blocks new sessions until the 1st.' }
  return { hot: false, text: `The daily limit of ${limit(usage.daily_stt_limit)} still applies. App recordings don’t count toward this one.` }
}

export function loginError(status?: number) {
  switch (status) {
    case 401: return 'Wrong admin token. Try again.'
    case 429: return 'Too many attempts. The limit is 5 tries in 10 minutes.'
    case 503: return 'Admin access is disabled on this server.'
    case undefined: return 'Can’t reach the server. Check your connection and try again.'
    default: return `Request failed (${status}). Try again.`
  }
}
