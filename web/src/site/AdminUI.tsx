import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { Icon } from './AdminIcons'
import { dates, loginError } from './adminModel'

const tokenKey = 'nod_admin'
export function storedToken() {
  try { return sessionStorage.getItem(tokenKey) }
  catch { return null } // The HttpOnly cookie also works without web storage.
}
export function rememberToken(token: string) {
  try {
    if (token) sessionStorage.setItem(tokenKey, token)
    else sessionStorage.removeItem(tokenKey)
  } catch { /* Storage disabled; rely on the server cookie. */ }
}
export class RequestError extends Error {
  constructor(readonly status?: number) {
    super(status === 401 ? 'Your session expired. Sign in again.'
      : status === 429 ? 'Too many requests. Try again later.' : loginError(status))
  }
}
export async function adminApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers()
  const token = storedToken()
  if (token && path !== '/login') headers.set('X-Admin-Token', token)
  if (init.body) headers.set('Content-Type', 'application/json')
  const res = await fetch('/api/admin' + path, { ...init, headers, credentials: 'include', cache: 'no-store' })
  if (!res.ok) throw new RequestError(res.status)
  const data = await res.json()
  if (!data?.ok) throw new RequestError(500)
  return data
}
export const errorText = (e: unknown) => e instanceof RequestError ? e.message : loginError()

export const AdminContext = createContext<{
  revision: number
  expire: () => void
  toast: (message: string) => void
  dates: ReturnType<typeof dates>
}>(null!)

type Result<T> = { path: string; data?: T; error?: string; status?: number; busy: boolean }
export function useResource<T>(path: string, delay = 0) {
  const { revision, expire } = useContext(AdminContext)
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<Result<T>>({ path, busy: true })
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    const { signal } = controller
    setResult(old => ({ path, busy: true, data: old.path === path ? old.data : undefined }))
    const timer = window.setTimeout(async () => {
      try {
        const data = await adminApi<T>(path, { signal })
        if (!signal.aborted) setResult({ path, data, busy: false })
      } catch (e) {
        if (signal.aborted) return
        const status = e instanceof RequestError ? e.status : undefined
        if (status === 401) return expire()
        setResult({ path, error: errorText(e), status, busy: false })
      }
    }, delay)
    return () => { clearTimeout(timer); controller.abort() }
  }, [path, revision, attempt, delay, expire])
  // Never render the previous account or day during a route change.
  const current: Result<T> = result.path === path ? result : { path, busy: true }
  return { ...current, retry: () => setAttempt(n => n + 1), replace: (data: T) => setResult({ path, data, busy: false }) }
}

export function Pending({ result }: { result: { error?: string; retry: () => void } }) {
  return result.error ? <div className="card empty" role="alert"><b>{result.error}</b>
    <button className="btn" onClick={result.retry}>Try again</button></div>
    : <div className="empty" role="status">Loading…</div>
}
export function Empty({ title, children, clear }: { title: string; children?: ReactNode; clear?: () => void }) {
  return <div className="card empty"><b>{title}</b>{children}
    {clear && <><br/><button className="btn" onClick={clear}>Clear filters</button></>}</div>
}
export function Head({ title, children }: { title: string; children: ReactNode }) {
  return <div className="head"><h1 tabIndex={-1}>{title}</h1><p className="lede">{children}</p></div>
}
export function Track({ value, max }: { value: number; max: number }) {
  const width = value && max ? Math.max(1.5, Math.min(100, value / max * 100)) : 0
  return <div className={'track' + (value >= max ? ' full' : '')}><i style={{ width: width + '%' }}/></div>
}
export function Info({ children, red }: { children: ReactNode; red?: boolean }) {
  return <div className={'banner' + (red ? ' red' : '')}><Icon name="info"/><div>{children}</div></div>
}
export function Seg({ label, options, value, change }: {
  label: string; options: string[]; value: string; change: (s: string) => void
}) {
  return <div className="seg" role="group" aria-label={label}>{options.map(s =>
    <button key={s} aria-pressed={s === value} onClick={() => change(s)}>{s}</button>)}</div>
}
export function Fact({ label, children, mono }: { label: string; children: ReactNode; mono?: boolean }) {
  return <div><dt>{label}</dt><dd className={mono ? 'admin-mono' : undefined}>{children}</dd></div>
}
export function Figure({ value, children }: { value: ReactNode; children: ReactNode }) {
  return <div className="fig"><b>{value}</b><span>{children}</span></div>
}
