import { Fragment, useContext, useState, type Dispatch, type SetStateAction } from 'react'
import { Icon } from './AdminIcons'
import { AdminContext, Empty, Fact, Head, Pending, useResource } from './AdminUI'
import { compact, dayLabel, duration, limit, modeName, money, plural, sessionState, timestamp, userLink, userName, utcDay,
  type Feedback, type Overview, type Session, type User } from './adminModel'

export const defaultFilters = {
  uq: '', uf: 'All', us: 'Newest', ascending: false,
  sq: '', sf: 'All', ss: 'Newest', fq: '', ff: 'All', span: 14, recordingDay: '',
}
export type ListProps = {
  filters: typeof defaultFilters
  setFilters: Dispatch<SetStateAction<typeof defaultFilters>>
  people: Map<string, string>
  overview: Overview
}

type Filters<T> = Record<string, (row: T) => boolean>
function Tools<T>({ query, search, placeholder, sort, base, choices, filter, choose }: {
  query: string; search: (s: string) => void; placeholder: string
  sort?: { label: string; options: string[]; value: string; change: (s: string) => void }
  base?: T[]; choices: Filters<T>; filter: string; choose: (s: string) => void
}) {
  return <div className="tools"><div className="line"><div className="search"><Icon name="search"/>
    <input type="search" value={query} placeholder={placeholder} aria-label={placeholder} autoComplete="off" autoCapitalize="off"
      spellCheck={false} enterKeyHint="search" onChange={e => search(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}/></div>
    {sort && <div className="select"><select aria-label={sort.label} value={sort.value} onChange={e => sort.change(e.target.value)}>
      {sort.options.map(s => <option key={s}>{s}</option>)}</select><Icon name="down"/></div>}</div>
    {base && <div className="chips" role="group" aria-label="Filter">{Object.entries(choices).map(([key, match]) =>
      <button className="chip" key={key} aria-pressed={filter === key} onClick={() => choose(key)}>{key}<em>{base.filter(match).length}</em></button>)}</div>}
  </div>
}

const userFilters: Filters<User> = {
  All: () => true, 'No consent': u => !u.consent, 'No sessions': u => !u.last_seen,
  'Custom limit': u => u.stt_limit_seconds != null, Google: u => u.google,
}
const userSort: Record<string, (u: User) => number | string> = {
  Newest: u => timestamp(u.created_at), 'Last session': u => u.last_seen ? timestamp(u.last_seen) : 0,
  'Most minutes': u => u.stt_seconds, 'Highest cost': u => u.cost_usd, 'Most sessions': u => u.sessions,
  Name: u => userName(u).toLowerCase(),
}
export function Users({ overview, filters: f, setFilters }: ListProps) {
  const { dates } = useContext(AdminContext)
  const result = useResource<{ users: User[] }>(`/users?q=${encodeURIComponent(f.uq.trim())}`, f.uq ? 250 : 0)
  const base = result.data?.users
  const rows = base?.filter(userFilters[f.uf]).sort((a, b) => {
    const key = userSort[f.us], x = key(a), y = key(b)
    return (x < y ? -1 : x > y ? 1 : 0) * (f.ascending ? 1 : -1)
  })
  const sort = (us: string) => setFilters({ ...f, us, ascending: f.us === us ? !f.ascending : us === 'Name' })
  const header = (s: string, label: string) => <button aria-pressed={f.us === s} className={f.ascending ? 'asc' : ''} onClick={() => sort(s)}>
    {label}<Icon name="down"/></button>
  return <><Head title="Users">{plural(overview.users, 'account')}. Minutes, cost and sessions are lifetime totals for live transcription.</Head>
    <Tools query={f.uq} search={uq => setFilters({ ...f, uq })} placeholder="Name or email" base={base} choices={userFilters}
      filter={f.uf} choose={uf => setFilters({ ...f, uf })} sort={{ label: 'Sort users', options: Object.keys(userSort), value: f.us, change: sort }}/>
    {!rows ? <Pending result={result}/> : !rows.length ? <Empty title="No matching users" clear={() => setFilters({ ...f, uq: '', uf: 'All' })}>
      Try another name, email or filter.</Empty> : <><div className="card"><div className="lhead">
        {header('Name', 'User')}{header('Last session', 'Last session')}{header('Most minutes', 'Minutes')}{header('Highest cost', 'Est. cost')}
        {header('Most sessions', 'Sessions')}<span className="sub" style={{ fontSize: 13 }}>Monthly limit</span></div>
        <ul className="rows">{rows.map(u => <li key={u.id}><a className="urow" href={userLink(u.id)}>
          <div className="who"><b>{userName(u)}</b><span>{u.name ? u.email : 'No name'}
            {!u.consent && <span className="admin-tag gold only-wide" style={{ marginLeft: 8 }}>No consent</span>}</span></div>
          <div className="seen">{u.last_seen ? dates.ago(u.last_seen) : 'No sessions'}</div>
          <div className="m">{duration(u.stt_seconds)}</div><div className="m">{money(u.cost_usd)}</div><div className="m">{u.sessions}</div>
          <div className="m">{u.stt_limit_seconds == null ? 'Plan default' : limit(u.stt_limit_seconds)}</div><Icon name="right" className="chev"/>
          {(u.last_seen || !u.consent || u.stt_limit_seconds != null) && <div className="mini num">
            {u.last_seen && <><span>{duration(u.stt_seconds)}</span><span>{money(u.cost_usd)}</span><span>{plural(u.sessions, 'session')}</span></>}
            {!u.consent && <span className="admin-tag gold">No consent</span>}{u.stt_limit_seconds != null && <span className="admin-tag">Limit {limit(u.stt_limit_seconds)}</span>}</div>}
        </a></li>)}</ul></div><p className="note">Showing {rows.length} of {overview.users}. This list holds the 80 newest matches at most.</p></>}
  </>
}

const sessionFilters: Filters<Session> = {
  All: () => true, Discarded: s => sessionState(s) === 'Discarded', Ended: s => sessionState(s) === 'Ended',
  'Not closed': s => sessionState(s) === 'Not closed',
}
const sessionSort: Record<string, (s: Session) => number> = {
  Newest: s => timestamp(s.started_at), Longest: s => s.stt_seconds, 'Highest cost': s => s.cost_usd,
}
function SessionRow({ session: s, name, newest }: { session: Session; name: string; newest: boolean }) {
  const [open, setOpen] = useState(false)
  const { dates } = useContext(AdminContext)
  const when = newest ? dates.time(s.started_at) : dates.date(s.started_at)
  const state = sessionState(s)
  const [color, explanation] = {
    Discarded: ['hollow', 'Not retained in saved history.'], Ended: ['ok', 'Closed normally.'],
    'Not closed': ['gold', 'No end time. It may be in progress, or the connection dropped before it was closed.'],
  }[state]
  return <li><button className="srow num" aria-expanded={open} onClick={() => setOpen(!open)}>
    <span className="a trunc">{name}</span><span className="d">{duration(s.stt_seconds)}</span>
    <span className="b2 md">{modeName(s.mode)}<span className="only-m">, {when}</span></span><span className={'st admin-tag ' + color}>{state}</span>
    <span className="b2 tm only-d">{when}</span><span className="b2 tk only-d">{compact(s.llm_tokens)} tok</span>
    <span className="b2 c only-d">{money(s.cost_usd)}</span><Icon name="down" className="cv only-d"/></button>
    {open && <div className="xp"><p className="sub" style={{ margin: '2px 0 10px' }}>{explanation}</p><dl className="kv">
      <Fact label="Started">{dates.full(s.started_at)}</Fact><Fact label="Ended">{s.ended_at ? dates.full(s.ended_at) : 'Not recorded'}</Fact>
      <Fact label="Transcribed">{duration(s.stt_seconds)}</Fact><Fact label="AI tokens">{s.llm_tokens.toLocaleString('en-US')}</Fact>
      <Fact label="Est. cost">{money(s.cost_usd)}</Fact><Fact label="Session ID" mono>{s.id}</Fact></dl>
      <a className="link" href={userLink(s.user_id)}>Open user<Icon name="right"/></a></div>}</li>
}
export function Sessions({ overview: o, filters: f, setFilters, people }: ListProps) {
  const { dates } = useContext(AdminContext)
  const result = useResource<{ sessions: Session[] }>('/sessions')
  const name = (s: Session) => people.get(s.user_id) || s.email || s.user_id
  const q = f.sq.trim().toLowerCase(), key = sessionSort[f.ss], newest = f.ss === 'Newest'
  const base = result.data?.sessions.filter(s => `${name(s)} ${s.email} ${modeName(s.mode)} ${s.mode}`.toLowerCase().includes(q))
  const rows = base?.filter(sessionFilters[f.sf]).sort((a, b) => key(b) - key(a))
  const today = dates.day(Date.now()), yesterday = utcDay(Date.parse(today) - 86400000)
  const groups = new Map<string, Session[]>()
  for (const s of rows || []) {
    const group = newest ? dates.day(timestamp(s.started_at)) : f.ss + ' first'
    if (!groups.has(group)) groups.set(group, [])
    groups.get(group)!.push(s)
  }
  return <><Head title="Sessions">The latest 60. Duration, tokens and cost only; audio and text are never shown.</Head>
    <section className="card pad" style={{ marginBottom: 20, paddingBlock: 18 }}>
      <div className={'state' + (o.live_ws ? ' live' : '')} style={{ alignItems: 'flex-start' }}><span className="admin-dot" style={{ marginTop: 7 }}/>
        <div><b>{o.live_ws ? `${o.live_ws} connected, ${o.live_listening} listening` : 'No live sessions'}</b>
          <p className="sub">From the server’s live counter. {o.open_sessions} records have no end time, but that doesn’t make them live.</p></div></div></section>
    <Tools query={f.sq} search={sq => setFilters({ ...f, sq })} placeholder="User or type" base={base} choices={sessionFilters}
      filter={f.sf} choose={sf => setFilters({ ...f, sf })} sort={{ label: 'Sort sessions', options: Object.keys(sessionSort), value: f.ss, change: ss => setFilters({ ...f, ss }) }}/>
    {!rows ? <Pending result={result}/> : !rows.length ? <Empty title="No matching sessions" clear={() => setFilters({ ...f, sq: '', sf: 'All' })}>
      Only the latest 60 are searched.</Empty> : <>{[...groups].map(([d, items]) => <Fragment key={d}>
        <h2 className="day">{!newest ? d : d === today ? 'Today' : d === yesterday ? 'Yesterday' : dayLabel(d, true)}</h2>
        <ul className="card rows">{items.map(s => <SessionRow key={s.id} session={s} name={name(s)} newest={newest}/>)}</ul></Fragment>)}
        <p className="note">{rows.length} of the latest 60 sessions. Older ones aren’t loaded.</p></>}
  </>
}

const feedbackFilters: Filters<Feedback> = { All: () => true, 'Has email': x => !!x.email, Anonymous: x => !x.email }
export function FeedbackList({ arg, people, filters: f, setFilters, overview }: ListProps & { arg: string }) {
  const { dates, toast } = useContext(AdminContext)
  const result = useResource<{ feedback: Feedback[] }>('/feedback')
  const who = (x: Feedback) => people.get(x.user_id) || x.email || 'Anonymous'
  const q = f.fq.trim().toLowerCase()
  const base = result.data?.feedback.filter(x => `${x.message} ${x.email} ${who(x)}`.toLowerCase().includes(q))
  const rows = base?.filter(feedbackFilters[f.ff])
  const item = rows?.find(x => x.id === arg) || rows?.[0]
  async function copy(email: string) {
    try { await navigator.clipboard.writeText(email); toast('Email copied') }
    catch { toast('Couldn’t copy. Press and hold the address instead.') }
  }
  return <><Head title="Feedback">{plural(overview.feedback, 'message')} from the app and website.</Head>
    {!rows ? <Pending result={result}/> : <div className={'fb' + (arg && item ? ' open' : '')}><div className="lst">
      <Tools query={f.fq} search={fq => setFilters({ ...f, fq })} placeholder="Message or sender" base={base} choices={feedbackFilters}
        filter={f.ff} choose={ff => setFilters({ ...f, ff })}/>
      {!rows.length ? <Empty title="No matching feedback" clear={() => setFilters({ ...f, fq: '', ff: 'All' })}>Try other words or another filter.</Empty>
        : <><ul className="card rows" style={{ overflow: 'hidden' }}>{rows.map(x => <li key={x.id}>
          <a className="frow" href={'#feedback/' + encodeURIComponent(x.id)} aria-current={x === item}><p>{x.message}</p>
            <span><span className="trunc" style={{ margin: 0, display: 'block' }}>{who(x)}</span><span className="nw" style={{ margin: 0 }}>{dates.date(x.created_at)}</span></span></a></li>)}</ul>
          <p className="note">Newest first, 80 at most.</p></>}
    </div>{item && <div className="det"><a className="back" href="#feedback"><Icon name="left"/>All feedback</a>
      <article className="card pad"><p className="msg">{item.message}</p><dl className="kv">
        <Fact label="From">{who(item)}</Fact><Fact label="Email">{item.email || 'Not given'}</Fact><Fact label="Sent">{dates.full(item.created_at)}</Fact></dl>
        {!item.email && <p className="note">No email was given, so there’s no way to reply.</p>}
        {(item.email || item.user_id) && <div className="pair">{item.email && <button className="btn gold" onClick={() => copy(item.email)}><Icon name="copy"/>Copy email</button>}
          {item.user_id && <a className="btn" href={userLink(item.user_id)}>Open user</a>}</div>}
      </article></div>}</div>}
  </>
}
