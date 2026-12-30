import {
  calendar, clock, dates, limit, loginError, money, quotaImpact, quotaMinutes, sessionState, timestamp, type Detail,
} from './site/adminModel'

let checks = 0
function eq(actual: unknown, expected: unknown, label: string) {
  if (!Object.is(actual, expected)) throw new Error(`${label}: expected ${expected}, got ${actual}`)
  checks++
}

eq(sessionState({ discarded: true, ended_at: '2026-01-01' }), 'Discarded', 'discarded beats ended')
eq(sessionState({ discarded: true, ended_at: null }), 'Discarded', 'discarded without end')
eq(sessionState({ discarded: false, ended_at: null }), 'Not closed', 'no per-session live inference')
eq(sessionState({ discarded: false, ended_at: '2026-01-01' }), 'Ended', 'closed')
eq(clock(3599.9), '1:00:00', 'round across hour')
eq(clock(222), '3:42', 'timer')
eq(money(0.0064), '$0.0064', 'small cost')
eq(money(0), '$0.00', 'zero cost')
eq(limit(5100), '85 min', 'configured daily limit')
const instant = Date.parse('2026-12-30T23:45:00Z')
eq(timestamp('2026-12-30T23:45:00.000000'), instant, 'SQLite UTC timestamp')
eq(timestamp('2026-12-31T12:45:00+13:00'), instant, 'respect explicit offset')
eq(dates(true).day(instant), '2026-12-30', 'group UTC day')
eq(dates(true).time('2026-12-31T12:45:00+13:00'), '23:45', 'UTC display')
const day = (day: string) => ({ day, stt_seconds: 0, llm_tokens: 0, cost_usd: 0 })
const points = calendar([day('2026-01-02'), day('2025-12-31')], '2026-01-03')
eq(points.length, 4, 'fill missing dates through today')
eq(points[0].record?.cost_usd, 0, 'zero is a record')
eq(points[1].record, undefined, 'missing record')
eq(points[3].day, '2026-01-03', 'include missing today')
eq(calendar([], '2026-01-03').length, 0, 'new database')

const usage: Detail['usage'] = {
  ok: true, reason: '', plan: 'pro', plan_name: 'Pro', quota_disabled: false, stt_seconds: 1200, stt_limit: 3600,
  daily_stt_seconds: 90, daily_stt_limit: 5100, llm_tokens: 0, llm_limit: 1000, sessions: 0, session_limit: 10,
  daily_cost_usd: 0, daily_cost_limit: 1,
}
eq(quotaMinutes('1,5'), 1.5, 'decimal comma')
for (const invalid of ['', '-1', 'Infinity', '1e999', '0x10', 'many']) eq(quotaMinutes(invalid), NaN, 'invalid custom minutes')
eq(quotaImpact(0, 3600, usage).hot, true, 'zero blocks immediately')
eq(quotaImpact(20, 3600, usage).hot, true, 'exactly exhausted')
eq(quotaImpact(null, 600, usage).hot, true, 'reset to exhausted plan')
eq(quotaImpact(null, 3600, usage).hot, false, 'reset to higher plan')
eq(quotaImpact(25, 3600, usage).text.includes('85 min'), true, 'daily limit from server')
eq(quotaImpact(0, 3600, { ...usage, quota_disabled: true }).hot, false, 'disabled ignores cap')
eq(loginError(401).includes('Wrong'), true, 'wrong token')
eq(loginError(429).includes('10 minutes'), true, 'rate limit')
eq(loginError(503).includes('disabled'), true, 'disabled')
eq(loginError().includes('connection'), true, 'network')
console.log(`Admin model: ${checks} checks passed`)
