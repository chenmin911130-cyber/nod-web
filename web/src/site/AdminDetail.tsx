import { useContext, useEffect, useRef, useState } from 'react'
import { Icon } from './AdminIcons'
import { AdminContext, adminApi, Empty, errorText, Fact, Figure, Head, Info, Pending, RequestError, Track, useResource } from './AdminUI'
import { compact, duration, limit, modeName, money, plural, quotaImpact, quotaMinutes, usd, userName, type Detail, type Overview } from './adminModel'

type Sheet = 'quota' | 'reset' | 'delete'
const reasons: Record<string, string> = {
  stt: 'monthly transcription limit reached', daily_stt: 'daily transcription limit reached',
  llm: 'monthly AI token limit reached', sessions: 'monthly saved session limit reached',
  daily: 'daily cost limit reached', global: 'today’s budget for all users is used up',
}
function Meters({ usage: g }: Pick<Detail, 'usage'>) {
  function meter(label: string, value: number, max: number, a: string, b: string, note: string) {
    return <div className="meter"><div className="l"><b>{label}</b>
      <span className="num"><b>{a}</b>{!g.quota_disabled && ` of ${b}`}</span></div>
      {!g.quota_disabled && <Track value={value} max={max}/>}
      <p style={{ marginTop: g.quota_disabled ? 4 : 0 }}>{note}</p></div>
  }
  return <section className="sec card pad o1"><h2>Usage and limits</h2><div style={{ margin: '8px 0 -10px' }}>
    {meter('Transcription today', g.daily_stt_seconds, g.daily_stt_limit, duration(g.daily_stt_seconds), limit(g.daily_stt_limit),
      g.quota_disabled ? 'New app recordings aren’t logged while limits are off.' : 'Live transcription and app recordings for the user’s quota day.')}
    {meter('Transcription this month', g.stt_seconds, g.stt_limit, duration(g.stt_seconds), limit(g.stt_limit),
      'Live transcription only. Resets on the 1st, UTC.')}
    {meter('AI tokens this month', g.llm_tokens, g.llm_limit, compact(g.llm_tokens), compact(g.llm_limit), 'Input and output together.')}
    {meter('Saved sessions this month', g.sessions, g.session_limit, String(g.sessions), String(g.session_limit),
      'Sessions saved and later deleted still count.')}
    {meter('Est. cost today', g.daily_cost_usd, g.daily_cost_limit, money(g.daily_cost_usd), usd(g.daily_cost_limit), 'App recordings add no cost here.')}
  </div></section>
}

export function UserDetail({ id, overview, back, deleted }: {
  id: string; overview: Overview; back: { href: string; label: string }; deleted: () => void
}) {
  const { dates } = useContext(AdminContext)
  const result = useResource<{ user: Detail }>(`/users/${encodeURIComponent(id)}`)
  const [sheet, setSheet] = useState<Sheet>()
  const link = <a className="back" href={back.href}><Icon name="left"/>{back.label}</a>
  if (result.status === 404) return <>{link}<Head title="User not found">This account was deleted or never existed.</Head>
    <a className="btn" href="#users">See all users</a></>
  if (!result.data) return <>{link}<Pending result={result}/></>
  const u = result.data.user, g = u.usage, custom = u.stt_limit_seconds != null
  const plan = overview.plan_stt_seconds[g.plan]
  return <>{link}<div className="head"><h1 tabIndex={-1} style={{ fontSize: u.name ? undefined : 26 }}>{userName(u)}</h1>
    <p className="lede">{u.name ? u.email : 'No name'}</p></div>
    {g.quota_disabled ? <Info>Usage limits are off for everyone, so nothing below is being enforced.</Info>
      : !g.ok && <Info red>Can’t start new sessions: {reasons[g.reason] || 'usage limit reached'}.</Info>}
    <div className="ud"><div><Meters usage={g}/>
      <section className="sec o3"><h2>Saved sessions</h2>
        {!u.history.length ? <Empty title="No saved sessions">Only sessions the user chose to save appear here.</Empty> : <>
          <ul className="card rows">{u.history.map(s => <li key={s.id}><div className="row" style={{ paddingRight: 20, background: 'none' }}>
            <div className="g"><b>{modeName(s.mode)}</b><span>{dates.date(s.started_at)}, {dates.time(s.started_at)}</span></div>
            <div style={{ textAlign: 'right' }}><div className="v num">{duration(s.stt_seconds)}</div><span className="sub num">{money(s.cost_usd)}</span></div>
          </div></li>)}</ul><p className="note">Up to 30 saved sessions. What was said is never shown here.</p></>}
      </section></div><div>
      <section className="sec card pad o2"><h2>Monthly transcription limit</h2><div className="limit-now">{limit(u.stt_limit_seconds ?? plan)}</div>
        <p className="sub">{custom ? 'Custom limit for this user' : `Default for the ${g.plan_name} plan`}{g.quota_disabled && ', not enforced while limits are off'}</p>
        <div className="pair"><button className="btn gold" disabled={result.busy} onClick={() => setSheet('quota')}>Change limit</button>
          {custom && <button className="btn" disabled={result.busy} onClick={() => setSheet('reset')}>Reset</button>}</div></section>
      <section className="sec card pad o4"><h2 style={{ marginBottom: 10 }}>Account</h2><dl className="kv first">
        <Fact label="Plan">{g.plan_name}</Fact><Fact label="Recording consent"><span className={'admin-tag ' + (u.consent ? 'ok' : 'gold')}>{u.consent ? 'Given' : 'Missing'}</span></Fact>
        <Fact label="Sign-in">{u.google ? 'Google' : 'Email or Apple'}</Fact><Fact label="Joined">{dates.full(u.created_at)}</Fact>
        <Fact label="Last session">{u.last_seen ? dates.full(u.last_seen) : 'None yet'}</Fact><Fact label="User ID" mono>{u.id}</Fact></dl></section>
      <section className="sec card pad o5"><h2 style={{ marginBottom: 18 }}>Lifetime</h2><div className="life">
        <Figure value={duration(u.stt_seconds)}>live transcription</Figure><Figure value={money(u.cost_usd)}>est. cost</Figure>
        <Figure value={u.sessions}>sessions, including discarded</Figure><Figure value={compact(u.llm_tokens)}>AI tokens</Figure></div></section>
      <section className="sec o6"><button className="btn text-red wide" disabled={result.busy} onClick={() => setSheet('delete')}>Delete user</button></section>
    </div></div>
    {sheet && <UserSheet user={u} plan={plan} sheet={sheet} close={() => setSheet(undefined)} saved={result.replace} deleted={deleted}/>}
  </>
}

const presets = [['20', '20 minutes'], ['60', '1 hour'], ['120', '2 hours'], ['480', '8 hours']]
function UserSheet({ user: u, plan, sheet, close, saved, deleted }: {
  user: Detail; plan: number; sheet: Sheet; close: () => void; saved: (data: { user: Detail }) => void; deleted: () => void
}) {
  const { expire, toast } = useContext(AdminContext)
  const dialog = useRef<HTMLDialogElement>(null)
  const minutes = u.stt_limit_seconds == null ? '' : String(u.stt_limit_seconds / 60)
  const [choice, setChoice] = useState(sheet === 'reset' || !minutes ? 'default' : presets.some(([v]) => v === minutes) ? minutes : 'custom')
  const [custom, setCustom] = useState(choice === 'custom' ? minutes : '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const removing = sheet === 'delete'
  const value = choice === 'default' ? null : quotaMinutes(choice === 'custom' ? custom : choice)
  const invalid = Number.isNaN(value)
  const impact = invalid ? { hot: !!custom, text: custom ? 'Enter the number of minutes, 0 or more.' : '0 blocks live transcription completely.' }
    : quotaImpact(value, plan, u.usage)
  useEffect(() => {
    const el = dialog.current!
    el.showModal()
    return () => el.close()
  }, [])
  async function submit() {
    if (busy || (!removing && invalid)) return
    setBusy(true)
    setError('')
    const path = `/users/${encodeURIComponent(u.id)}`
    try {
      if (removing) {
        await adminApi(path, { method: 'DELETE' })
        if (!dialog.current) return
        deleted()
        toast('User deleted')
      } else {
        const result = await adminApi<{ user: Detail }>(path + '/quota', { method: 'PATCH', body: JSON.stringify({ minutes: value }) })
        if (!dialog.current) return
        saved(result)
        close()
        const cap = result.user.stt_limit_seconds
        toast(cap == null ? 'Back to plan default' : `Limit set to ${limit(cap)} a month`)
      }
    } catch (e) {
      if (e instanceof RequestError && e.status === 401) return expire()
      setError(errorText(e))
      setBusy(false)
    }
  }
  return <dialog ref={dialog} aria-labelledby="sheet-title" onCancel={e => { e.preventDefault(); if (!busy) close() }}
    onClick={e => { if (e.target === e.currentTarget && !busy) close() }}>
    <form className="sh" onSubmit={e => { e.preventDefault(); void submit() }}>
      {removing ? <><h2 id="sheet-title">Delete this user?</h2><p className="sub">{u.name && `${u.name}, `}{u.email}</p>
        <ul className="wipes"><li><Icon name="x"/>Profile details, saved sessions and stored files</li>
          <li><Icon name="x"/>All {plural(u.sessions, 'session')} and recording usage</li>
          <li className="keep"><Icon name="info"/>Feedback they sent stays, with its email address</li></ul>
        <p className="sub" style={{ marginTop: 12 }}>This can’t be undone.</p></> : <>
        <h2 id="sheet-title">Monthly limit</h2><p className="sub">{userName(u)} has used {duration(u.usage.stt_seconds)} this month.</p>
        <div className="opts" role="radiogroup" aria-label="Limit">
          {[['default', 'Plan default'], ...presets, ['custom', 'Custom']].map(([key, label]) =>
            <label key={key}><input type="radio" name="limit" value={key} checked={choice === key} disabled={busy}
              onChange={() => { setChoice(key); setError('') }}/>{label}{key === 'default' && <small>{limit(plan)}</small>}</label>)}
          {choice === 'custom' && <div className="cust"><input className="field" inputMode="decimal" autoComplete="off" autoFocus
            placeholder="Minutes" aria-label="Custom minutes" disabled={busy} value={custom} aria-invalid={invalid && !!custom}
            onChange={e => { setCustom(e.target.value); setError('') }}/></div>}
        </div><p className={'impact' + (impact.hot ? ' hot' : '')} role="status">{impact.text}</p></>}
      {error && <p className="err" role="alert">{error}</p>}
      <div className="pair"><button className="btn" type="button" disabled={busy} onClick={close}>Cancel</button>
        <button className={'btn ' + (removing ? 'red' : 'gold')} disabled={busy || (!removing && invalid)}>
          {removing ? busy ? 'Deleting…' : 'Delete user' : busy ? 'Saving…' : 'Save limit'}</button></div>
    </form></dialog>
}
