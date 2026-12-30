import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { SITE_ORIGIN, siteUrl } from '../siteOrigin'
import { applySeo } from './track'
import { Icon } from './AdminIcons'
import { AdminContext, adminApi, errorText, Head, Pending, rememberToken, RequestError, Seg, storedToken, useResource } from './AdminUI'
import { dates, limit, loginError, usd, userName, type Overview, type User } from './adminModel'
import { Dashboard, Recordings } from './AdminUsage'
import { Users, Sessions, FeedbackList, defaultFilters } from './AdminLists'
import { UserDetail } from './AdminDetail'
import './Admin.css'

const tabs = { overview: 'Overview', users: 'Users', sessions: 'Sessions', recordings: 'Recordings', feedback: 'Feedback', settings: 'Settings' }
type Tab = keyof typeof tabs
const pages = Object.keys(tabs) as Tab[]
const logoutError = 'Couldn’t clear the server cookie. Reconnect and retry sign out.'

function readRoute(): { page: Tab | 'user-detail'; arg: string } {
  const [key, arg = ''] = location.hash.slice(1).split('/')
  const page = key === 'user-detail' && /^[\w-]+$/.test(arg) ? key : pages.find(t => t === key) || 'overview'
  return { page, arg }
}

export default function AdminPage() {
  const [state, setState] = useState<'checking' | 'in' | 'out' | 'leaving'>('checking')
  const [message, setMessage] = useState('')
  useEffect(() => {
    applySeo({ title: 'Admin · NodPilot', description: 'NodPilot admin.', url: siteUrl('/admin'), lang: 'en',
      image: `${SITE_ORIGIN}/og.png`, robots: 'noindex,nofollow' })
  }, [])

  const signedIn = useCallback(() => setState('in'), [])
  const unavailable = useCallback((error: string) => {
    setMessage(error)
    setState('out')
  }, [])
  const expire = useCallback(() => {
    const hadToken = !!storedToken()
    rememberToken('')
    setMessage(state === 'in' || hadToken ? 'Your session expired. Sign in again.' : '')
    setState('out')
  }, [state])
  async function signOut() {
    setState('leaving')
    rememberToken('')
    history.replaceState(null, '', location.pathname + location.search)
    try {
      await adminApi('/logout', { method: 'POST' })
      setMessage('')
    } catch {
      setMessage(logoutError)
    }
    setState('out')
  }
  return <div className="nod-admin">
    {state === 'leaving' ? <div role="status" className="empty">Signing out…</div>
      : state === 'out' ? <Login message={message} signedIn={signedIn} retryLogout={signOut}/>
      : <Console unavailable={unavailable} checking={state === 'checking'} signedIn={signedIn} expire={expire} signOut={signOut}/>}
  </div>
}

function Login({ message, signedIn, retryLogout }: { message: string; signedIn: () => void; retryLogout: () => void }) {
  useEffect(() => { document.title = 'Sign in · NodPilot Admin' }, [])
  const [error, setError] = useState(message)
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  async function submit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    const token = input.current!.value.trim()
    if (!token) {
      input.current!.focus()
      return setError('Enter the admin token.')
    }
    setBusy(true)
    setError('')
    try {
      await adminApi('/login', { method: 'POST', body: JSON.stringify({ token }) })
      rememberToken(token)
      history.replaceState(null, '', '#overview')
      signedIn()
    } catch (ex) {
      setError(loginError(ex instanceof RequestError ? ex.status : undefined))
      setBusy(false)
    }
  }
  return <main className="login"><form onSubmit={submit} noValidate>
    <span className="mark"/><h1>Admin console</h1><p className="lede">Users, usage and feedback for NodPilot.</p>
    <label htmlFor="tok">Admin token</label><div className="pw">
      <input className="field" id="tok" type={visible ? 'text' : 'password'} ref={input} autoComplete="current-password"
        autoCapitalize="off" spellCheck={false} placeholder="Enter token" aria-describedby="tokerr" aria-invalid={!!error}
        disabled={busy} onInput={() => setError('')}/>
      <button type="button" className="icon-btn" aria-label={visible ? 'Hide token' : 'Show token'} aria-pressed={visible}
        onClick={() => setVisible(!visible)}><Icon name="eye"/></button></div>
    <p className="err" id="tokerr" role="alert">{error}</p>
    {message === logoutError && <button type="button" className="btn wide" disabled={busy} onClick={retryLogout}>Retry sign out</button>}
    <button className="btn gold wide" disabled={busy}>{busy ? 'Signing in…' : 'Open console'}</button>
  </form></main>
}

type ConsoleProps = { unavailable: (error: string) => void; checking: boolean; signedIn: () => void; expire: () => void; signOut: () => void }
function Console(props: ConsoleProps) {
  const [revision, setRevision] = useState(0)
  const [utc, setUtc] = useState(false)
  const [notice, setNotice] = useState('')
  const format = useMemo(() => dates(utc), [utc])
  const timer = useRef<number>()
  const active = useRef(true)
  const onExpire = useRef(props.expire)
  onExpire.current = props.expire
  useEffect(() => {
    active.current = true
    return () => { active.current = false; clearTimeout(timer.current) }
  }, [])
  const expire = useCallback(() => { if (active.current) onExpire.current() }, [])
  function toast(message: string) {
    if (!active.current) return
    clearTimeout(timer.current)
    setNotice(message)
    timer.current = window.setTimeout(() => setNotice(''), 2400)
  }
  return <AdminContext.Provider value={{ revision, expire, toast, dates: format }}>
    <Shell {...props} expire={expire} utc={utc} setUtc={setUtc} refresh={() => setRevision(r => r + 1)}/>
    <div className={'toast' + (notice ? ' on' : '')} role="status">{notice}</div>
  </AdminContext.Provider>
}

function Shell({ checking, signedIn, unavailable, expire, signOut, utc, setUtc, refresh }: ConsoleProps & {
  utc: boolean; setUtc: (v: boolean) => void; refresh: () => void
}) {
  const [route, setRoute] = useState(readRoute)
  const { page, arg } = route
  const tab = page === 'user-detail' ? 'users' : page
  const [back, setBack] = useState({ href: '#users', label: 'Users' })
  const [filters, setFilters] = useState(defaultFilters)
  const [stuck, setStuck] = useState(false)
  const overview = useResource<Overview>('/overview')
  const o = overview.data
  const needsNames = ['overview', 'sessions', 'recordings', 'feedback'].includes(page)
  const names = useResource<{ users: User[] }>(o && needsNames ? '/users' : '')
  const people = new Map(names.data?.users.map(u => [u.id, userName(u)]))
  useEffect(() => {
    if (!checking) return
    if (o) signedIn()
    else if (overview.error) unavailable(overview.error)
  }, [o, overview.error, checking, signedIn, unavailable])
  useEffect(() => {
    if (page !== 'overview' || overview.busy) return
    const timer = window.setTimeout(overview.retry, 15000)
    return () => clearTimeout(timer)
  }, [page, overview.busy])
  useEffect(() => {
    function navigate() {
      const next = readRoute()
      if (next.page === 'user-detail' && page !== 'user-detail') {
        setBack({ href: '#' + page + (arg ? '/' + arg : ''), label: tabs[page] })
      }
      if (next.page !== page) overview.retry()
      setRoute(next)
      if (!(next.page === 'feedback' && page === 'feedback' && innerWidth >= 900)) window.scrollTo(0, 0)
    }
    const scroll = () => setStuck(scrollY > 6)
    window.addEventListener('hashchange', navigate)
    window.addEventListener('scroll', scroll, { passive: true })
    return () => { window.removeEventListener('hashchange', navigate); window.removeEventListener('scroll', scroll) }
  }, [route])
  useEffect(() => {
    document.title = `${tabs[tab]} · NodPilot Admin`
    document.querySelector<HTMLElement>('.nod-admin main h1')?.focus({ preventScroll: true })
  }, [page, checking])

  if (!o && checking) return <main className="login"><div role="status">Checking session…</div></main>
  const nav = (key: Tab) => <a key={key} href={'#' + key} aria-current={key === tab ? 'page' : undefined}>
    <Icon name={key}/><span>{tabs[key]}</span></a>
  const word = <span className="word" role="img" aria-label="NodPilot"><span aria-hidden="true">NodP<i>ı</i>lot</span></span>
  const links = pages.slice(0, 5).map(nav)
  const refreshButton = (mobile: boolean) => <button aria-label="Refresh" disabled={overview.busy} onClick={refresh}
    className={(mobile ? 'icon-btn' : 'btn only-wide') + (overview.busy ? ' spin' : '')}><Icon name="refresh"/>{!mobile && 'Refresh'}</button>
  function content(data: Overview) {
    const props = { filters, setFilters, people, overview: data }
    switch (page) {
      case 'overview': return <Dashboard {...props} refresh={refreshButton(false)}/>
      case 'users': return <Users {...props}/>
      case 'user-detail': return <UserDetail key={arg} id={arg} overview={data} back={back}
        deleted={() => { history.replaceState(null, '', '#users'); setRoute(readRoute()); refresh(); window.scrollTo(0, 0) }}/>
      case 'sessions': return <Sessions {...props}/>
      case 'recordings': return <Recordings {...props} arg={arg}/>
      case 'feedback': return <FeedbackList {...props} arg={arg}/>
      case 'settings': return <Settings overview={data} utc={utc} setUtc={setUtc} signOut={signOut} expire={expire}/>
    }
  }
  return <div className="app">
    <aside className="side"><div className="admin-brand"><span className="mark"/><div>{word}<small>Admin</small></div></div>
      <nav aria-label="Main">{links}</nav><div className="grow"/><nav aria-label="System">{nav('settings')}</nav>
      <button className="out" onClick={signOut}><Icon name="out"/>Sign out</button></aside>
    <div><header className={'top' + (stuck ? ' stuck' : '')}><span className="mark"/><div className="id">{word}</div>
      {refreshButton(true)}<a className="icon-btn" href="#settings" aria-label="Settings" aria-current={tab === 'settings' ? 'page' : undefined}><Icon name="settings"/></a></header>
      <main>{names.error && <Pending result={names}/>}{o ? content(o) : <Pending result={overview}/>}</main></div>
    <nav className="tabs" aria-label="Main">{links}</nav>
  </div>
}

function Settings({ overview: o, utc, setUtc, signOut, expire }: {
  overview: Overview; utc: boolean; setUtc: (v: boolean) => void; signOut: () => void; expire: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [path, setPath] = useState<string | null>()
  const off = o.quota_disabled
  async function backup() {
    setBusy(true)
    setError('')
    setPath(undefined)
    try {
      const result = await adminApi<{ path: string | null }>('/backup', { method: 'POST' })
      setPath(result.path)
    } catch (e) {
      if (e instanceof RequestError && e.status === 401) return expire()
      setError(errorText(e))
    } finally { setBusy(false) }
  }
  return <>
    <Head title="Settings">Limits are set on the server and shown here for reference.</Head>
    <div className="stg"><div><section className="card pad" style={{ paddingBlock: 6 }}>
      <div className="set"><div><b>Usage limits</b><p>{off ? 'Nobody is limited, and custom limits are ignored.' : 'Users stop when they reach a limit.'}</p></div>
        <span className={'admin-tag ' + (off ? 'gold' : 'ok')}>{off ? 'Off' : 'On'}</span></div>
      <div className="set"><div><b>Daily transcription</b><p>For each user, reset at their midnight</p></div>
        <span className="num nw">{off ? 'No limit' : limit(o.daily_stt_seconds)}</span></div>
      <div className="set"><div><b>Daily budget, all users</b><p>{off ? 'For reference only while limits are off' : 'New sessions stop for everyone once it’s spent'}</p></div>
        <span className="num nw">{usd(o.global_daily_budget_usd)}</span></div></section>
      <section className="card pad sec" style={{ paddingBlock: 6, marginTop: 14 }}>
        <div className="set col"><b>Backup</b><p>Save a snapshot of the database on the server.</p>
          <button className="btn" disabled={busy} onClick={backup}>{busy ? 'Backing up…' : 'Run backup'}</button>
          {error && <p className="err" role="alert">{error}</p>}
          {path && <p className="okline" role="status">Saved to <span className="admin-mono">{path}</span></p>}
          {path === null && <p className="warnline" role="status">No backup file was made. The server only backs up SQLite databases, so check your database host for backups.</p>}
        </div><div className="set col"><b>Show times in</b>
          <Seg label="Show times in" options={['This device', 'UTC']} value={utc ? 'UTC' : 'This device'} change={s => setUtc(s === 'UTC')}/>
          <p style={{ marginTop: 10 }}>It’s {dates(utc).full(new Date().toISOString())}. Overview totals always follow UTC.</p></div>
      </section></div>
      <section style={{ marginTop: 20 }}><button className="btn wide" onClick={signOut}><Icon name="out"/>Sign out</button></section>
    </div></>
}
