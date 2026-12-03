import { COPY, type Locale } from './copy'

function publicText(): string {
  return JSON.stringify(COPY)
}

const leaked = publicText().match(/stealth|pin-on-top|隐身/gi)
if (leaked) {
  throw new Error(`public landing copy must not advertise desktop stealth: ${leaked.join(', ')}`)
}

const crossWeek = publicText().match(/pricing last week|上周我们怎么决定定价|ask about them later|再继续问/gi)
if (crossWeek) {
  throw new Error(`landing must not claim cross-session Ask: ${crossWeek.join(', ')}`)
}

if ('sitPresentation' in COPY.en || 'sitPresentation' in COPY.zh) {
  throw new Error('Presentation is not a product scene; map talks onto Lecture copy')
}

for (const loc of ['en', 'zh'] as Locale[]) {
  const mem = COPY[loc].memP
  if (!/30/.test(mem)) {
    throw new Error(`${loc} Memory copy must say History is 30 days: ${mem}`)
  }
  if (/Interviewer|面试官/.test(COPY[loc].demoInterviewer)) {
    throw new Error(`${loc} Live Q&A demo must not frame an interviewer`)
  }
}

if (COPY.en.proof5.toLowerCase().includes('memory') && !COPY.en.proof5.toLowerCase().includes('30')) {
  throw new Error(`proof chip must not advertise searchable Memory: ${COPY.en.proof5}`)
}

const forbidden = ['Keep recording', '保留录音', '勾 Keep recording']
for (const loc of ['en', 'zh'] as Locale[]) {
  const text = JSON.stringify(COPY[loc])
  for (const bad of forbidden) {
    if (text.includes(bad)) {
      throw new Error(`${loc} landing copy must not name the old checkbox: ${bad}`)
    }
  }
}

if (!COPY.en.faq3P.includes('Continue session') || !COPY.en.faq3P.includes('nothing is saved until you tap Save')) {
  throw new Error(`en FAQ must describe Continue session truthfully: ${COPY.en.faq3P}`)
}
if (!COPY.zh.faq3P.includes('继续会话') || !COPY.zh.faq3P.includes('不点「保存」就什么都不保存')) {
  throw new Error(`zh FAQ must describe Continue session truthfully: ${COPY.zh.faq3P}`)
}

const staleAssemblyOnly = [
  'Speech is sent to AssemblyAI for transcription and to DeepSeek',
  '语音会送到 AssemblyAI 转写，文本到 DeepSeek',
]
for (const loc of ['en', 'zh'] as Locale[]) {
  const text = JSON.stringify(COPY[loc])
  for (const bad of staleAssemblyOnly) {
    if (text.includes(bad)) {
      throw new Error(`${loc} landing copy must not claim all speech goes to AssemblyAI: ${bad}`)
    }
  }
}

const enAudio = [
  'on the device by default',
  'AssemblyAI',
  'Auto (automatic language detection)',
  'mixed Chinese and English',
  'web app transcribes in the cloud',
  'language model',
]
for (const want of enAudio) {
  if (!COPY.en.faq3P.includes(want)) {
    throw new Error(`en FAQ must say where audio goes: missing ${want} — ${COPY.en.faq3P}`)
  }
}

const zhAudio = ['默认在本机', 'AssemblyAI', '自动识别语言', '中英文混说', '网页版', '语言模型']
for (const want of zhAudio) {
  if (!COPY.zh.faq3P.includes(want)) {
    throw new Error(`zh FAQ must say where audio goes: missing ${want} — ${COPY.zh.faq3P}`)
  }
}
