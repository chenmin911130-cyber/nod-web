import { useContext, useRef, useState, type ReactNode } from 'react'
import { Chart } from './AdminChart'
import { Icon, type IconName } from './AdminIcons'
import { AdminContext, Empty, Figure, Head, Info, Pending, Seg, Track, useResource } from './AdminUI'
import { calendar, clock, compact, dayLabel, duration, limit, money, plural, round1, usd, userLink, utcDay,
  type Feedback, type RecordingDay, type RecordingUser, type Overview } from './adminModel'
import type { ListProps } from './AdminLists'

const minuteAxis = (v: number) => v ? v + ' min' : '0'
const minutes = (v: number) => duration(v * 60)
function Daily({ days }: Pick<Overview, 'days'>) {
  const today = utcDay()
  const [day, setDay] = useState('')
  const [metric, setMetric] = useState('Est. cost')
  const [table, setTable] = useState(false)
  const cost = metric === 'Est. cost', stt = metric === 'Minutes'
  const points = calendar(days, today).map(({ day, record }) => ({
    day, missing: !record, caption: dayLabel(day, true) + (day === today ? ', today so far' : ''),
    value: !record ? 0 : cost ? record.cost_usd : stt ? record.stt_seconds / 60 : record.llm_tokens,
  }))
  return <section className="sec card pad"><div className="sec-h"><h2>Daily usage</h2>
    {!!days.length && <button className="link" aria-pressed={table} onClick={() => setTable(!table)}>Show {table ? 'chart' : 'table'}</button>}</div>
    {!days.length ? <Empty title="No usage yet"/> : <>
      {table ? <table><thead><tr><th>UTC day</th><th>Est. cost</th><th>Minutes</th><th>Tokens</th></tr></thead>
        <tbody>{days.map(d => <tr key={d.day}><td>{dayLabel(d.day)}</td><td>{money(d.cost_usd)}</td>
          <td>{round1(d.stt_seconds / 60)}</td><td>{compact(d.llm_tokens)}</td></tr>)}</tbody></table>
        : <><Seg label="Metric" options={['Est. cost', 'Minutes', 'Tokens']} value={metric} change={setMetric}/>
          <div style={{ marginTop: 20 }}><Chart points={points} selected={day || today} select={setDay}
            label={'Daily ' + (cost ? 'estimated cost' : stt ? 'metered minutes' : 'AI tokens')}
            format={cost ? money : stt ? minutes : n => n.toLocaleString('en-US')}
            axis={cost ? v => !v ? '$0' : '$' + Number(v.toPrecision(4)) : stt ? minuteAxis : compact}/></div></>}
      <p className="note">The latest {days.length} UTC {days.length === 1 ? 'day with a record' : 'days that have a record'}. {table ? 'Days without one are left out.' : 'A hollow dot is a day without one.'}</p>
    </>}
  </section>
}

export function Dashboard({ overview: o, refresh, people, setFilters }: ListProps & { refresh: ReactNode }) {
  const { dates } = useContext(AdminContext)
  const feedback = useResource<{ feedback: Feedback[] }>('/feedback')
  const latest = feedback.data?.feedback[0]
  const [all, setAll] = useState(false)
  const today = utcDay(), tokens = o.days.find(d => d.day === today)?.llm_tokens ?? 0
  const trouble = [o.errors_1h && plural(o.errors_1h, 'error'), o.quota_blocks_1h && plural(o.quota_blocks_1h, 'quota block'),
    o.ws_rejected_1h && plural(o.ws_rejected_1h, 'rejected connection')].filter(Boolean)
  const pct = o.global_daily_budget_usd > 0 ? o.cost_usd_today / o.global_daily_budget_usd * 100 : null
  const timer = clock(o.stt_seconds_today)
  const vitals: [number, string][] = [[o.live_ws, 'Connected'], [o.live_listening, 'Listening'], [o.live_generating, 'Generating'],
    [o.errors_1h, 'Errors, 1 h'], [o.quota_blocks_1h, 'Quota blocks, 1 h'], [o.ws_rejected_1h, 'Rejected, 1 h']]
  function row(href: string, icon: IconName, title: string, sub: string, count?: number) {
    return <li><a className="row" href={href} onClick={() => {
      if (icon === 'consent') setFilters(f => ({ ...f, uq: '', uf: 'No consent' }))
    }}><Icon name={icon} className="lead"/><div className="g"><b>{title}</b><span>{sub}</span></div>
      {count != null && <span className="v num">{count}</span>}<Icon name="right"/></a></li>
  }
  return <>
    <div className="head with"><div><div className={'state' + (o.live_ws ? ' live' : '')}><span className="admin-dot"/>
      <h1 tabIndex={-1}>{o.live_ws ? `${o.live_ws} connected now` : trouble.length ? 'Needs a look' : 'All quiet'}</h1></div>
      <p className="lede">{o.live_ws ? `${o.live_listening} listening, ${o.live_generating} generating. ` : 'Nobody is connected right now. '}
        {trouble.length ? trouble.join(' and ') + ' in the last hour.' : 'No errors in the last hour.'}</p></div>{refresh}</div>
    <div className="ov"><div className="l">
      <section className="card admin-hero" aria-label="Today"><div className="t"><span>Metered today</span><span>{dayLabel(today)}, UTC day</span></div>
        <div className={'big' + (timer.length > 6 ? ' long' : '')} aria-label={duration(o.stt_seconds_today)}>{timer}</div>
        <p className="sub">{timer.split(':').length === 3 ? 'Hours, minutes and seconds' : 'Minutes and seconds'} of live transcription and app recordings</p>
        <div className="trio"><Figure value={money(o.cost_usd_today)}>est. cost{pct != null && `, ${pct < 1 ? 'under 1' : Math.round(pct)}%`}<br/>
          {pct != null && 'of '}{usd(o.global_daily_budget_usd)} budget</Figure>
          <Figure value={o.users}>users,<br/>{o.signups_today} new today</Figure><Figure value={compact(tokens)}>AI tokens<br/>today</Figure></div></section>
      <section className="card vitals" aria-label="Live and last hour">{vitals.map(([v, label], i) => <div key={label}>
        <b className={!v ? 'z' : i >= 3 ? 'bad' : ''}>{v}</b><span>{label}</span></div>)}</section>
      <Daily days={o.days}/>
    </div><div className="r">
      <section className="sec"><h2>Worth a look</h2><ul className="card rows">
        {row('#users', 'consent', 'No recording consent', 'Haven’t agreed to recording yet', o.no_consent)}
        {row('#feedback', 'feedback', 'Feedback', latest ? `Latest ${dates.ago(latest.created_at)}` : o.feedback ? 'All time' : 'Nothing yet', o.feedback)}
        {row('#sessions', 'sessions', 'Sessions with no end time', 'Includes discarded ones. Not a live count.', o.open_sessions)}
        {row('#settings', 'gauge', `Usage limits are ${o.quota_disabled ? 'off' : 'on'}`, o.quota_disabled ? 'Nobody is being limited' : `${limit(o.daily_stt_seconds)} a day for each user`)}
      </ul>{feedback.error && <Pending result={feedback}/>}</section>
      <section className="sec"><div className="sec-h"><div><h2>Highest cost</h2><p className="sub">All time, by user</p></div>
        {o.top_users.length > 5 && <button className="link" onClick={() => setAll(!all)}>Show {all ? 5 : o.top_users.length}</button>}</div>
        {!o.top_users.length ? <Empty title="No usage yet"/> : <ul className="card rows">{o.top_users.slice(0, all ? undefined : 5).map(x =>
          <li key={x.user_id}><a className="row" style={{ minHeight: 54 }} href={userLink(x.user_id)}>
            <div className="g trunc">{people.get(x.user_id) || x.user_id}</div><span className="v num">{money(x.cost_usd)}</span><Icon name="right"/></a></li>)}</ul>}
      </section></div></div>
  </>
}

function DayPanel({ day: d, people }: { day: RecordingDay; people: Map<string, string> }) {
  const result = useResource<{ users: RecordingUser[] }>(`/recording-usage?day=${d.day}`)
  const users = result.data?.users
  const today = utcDay()
  return <><div className="pad" style={{ paddingBottom: d.users ? 4 : 20 }}>
    <h2>{new Date(d.day + 'T00:00:00Z').toLocaleDateString('en-US', { timeZone: 'UTC', weekday: 'long', month: 'long', day: 'numeric' })}</h2>
    <p className="sub">{d.users ? `${duration(d.seconds)} from ${plural(d.users, 'user')}` : 'No recordings'}
      {d.day > today ? '. This day has already started for users ahead of UTC.' : d.day === today ? '. Still counting.' : ''}</p>
    {users && users.length < d.users && <p className="note">Showing {users.length} of {d.users} users.</p>}</div>
    {!users ? <Pending result={result}/> : <ul className="rows">{users.map(u => <li key={u.user_id}>
      <a className="row" href={userLink(u.user_id)}><div className="g">
        <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12 }}><b className="trunc">{people.get(u.user_id) || u.email || u.user_id}</b>
          <span className="v num">{duration(u.seconds)}</span></div>
        {u.limit_seconds != null && <Track value={u.seconds} max={u.limit_seconds}/>}
        <span>{plural(u.recordings, 'recording')}{u.limit_seconds != null && (u.at_limit ? <span style={{ color: 'var(--rec-tx)' }}>, daily limit reached</span> : `, ${limit(u.limit_seconds)} daily limit`)}</span>
      </div><Icon name="right"/></a></li>)}</ul>}
  </>
}

export function Recordings({ overview, people, filters, setFilters, arg }: ListProps & { arg: string }) {
  const { span, recordingDay } = filters
  const result = useResource<{ days: RecordingDay[] }>(`/recording-usage?days=${span}`)
  const panel = useRef<HTMLElement>(null)
  const days = result.data?.days || [], today = utcDay()
  const used = days.filter(d => d.recordings), hidden = days.length - used.length
  const day = days.find(d => d.day === (recordingDay || arg)) || used.find(d => d.day <= today) || days[0]
  const select = (recordingDay: string) => setFilters(f => ({ ...f, recordingDay }))
  const sum = (key: 'seconds' | 'recordings' | 'users_at_limit') => days.reduce((n, d) => n + d[key], 0)
  return <>
    <Head title="Recordings">Minutes recorded in the app and charged to each user’s daily allowance. Days follow each user’s own time zone, so they won’t match the UTC totals on Overview.</Head>
    {overview.quota_disabled && <Info>Usage limits are off, so new recordings aren’t being logged. Only earlier ones appear here.</Info>}
    <div className="tools" style={{ maxWidth: 460 }}><Seg label="Range" options={['7 days', '14 days', '30 days', '90 days']}
      value={`${span} days`} change={s => setFilters(f => ({ ...f, span: parseInt(s) }))}/></div>
    {!result.data ? <Pending result={result}/> : !day ? <Empty title="No recordings">Try a longer range.</Empty> :
      <div className="rec"><section className="card pad chart-card" aria-label="Chart">
        <Chart points={days.slice().reverse().map(d => ({ day: d.day, value: d.seconds / 60, flag: d.users_at_limit > 0,
          caption: `${dayLabel(d.day, true)}, ${plural(d.recordings, 'recording')}` }))} selected={day.day} select={select}
          format={minutes} axis={minuteAxis} label="Recorded minutes by day"/>
        <p className="note">{duration(sum('seconds'))} across {plural(sum('recordings'), 'recording')}.
          {sum('users_at_limit') > 0 && ' A red marker means someone reached the daily limit from recordings alone.'}</p></section>
        <section className="card sel-day" aria-live="polite" ref={panel}><DayPanel day={day} people={people}/></section>
        <section className="sec days"><h2>By day</h2>{!used.length ? <Empty title="No recordings">Try a longer range.</Empty> :
          <ul className="card rows">{used.map(d => <li key={d.day}><button className="row" aria-pressed={day.day === d.day} onClick={() => {
            select(d.day)
            if (innerWidth < 900) panel.current?.scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
          }}><div className="g"><b>{dayLabel(d.day, true)} {d.day > today && <span className="admin-tag gold">Ahead of UTC</span>}</b>
            <span>{plural(d.recordings, 'recording')}, {plural(d.users, 'user')}{d.users_at_limit > 0 && <span style={{ color: 'var(--rec-tx)' }}>, {d.users_at_limit} at limit</span>}</span></div>
            <span className="v num">{duration(d.seconds)}</span><Icon name="right"/></button></li>)}</ul>}
          {hidden > 0 && <p className="note">{plural(hidden, 'day')} without recordings {hidden === 1 ? 'is' : 'are'} hidden.</p>}</section>
      </div>}
  </>
}
