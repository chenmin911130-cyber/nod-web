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

const staleDefaultOnDevice = [
  'on the device by default',
  'switches to cloud transcription automatically',
  '默认在本机',
  '会自动改用云端',
  '任意语言',
  'Any language',
]
for (const bad of staleDefaultOnDevice) {
  if (COPY.en.faq3P.includes(bad) || COPY.zh.faq3P.includes(bad)) {
    throw new Error(`FAQ must not claim iPhone transcribes on-device by default: ${bad}`)
  }
}
for (const oldLead of [
  'On iPhone, transcription runs on the device by default',
  'iPhone 上，转写默认在本机完成',
]) {
  if (COPY.en.faq3P.includes(oldLead) || COPY.zh.faq3P.includes(oldLead)) {
    throw new Error(`en/zh FAQ must not keep the old #388 lead-in: ${oldLead}`)
  }
}

const enAudio = [
  'audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection',
  'whole session',
  'AssemblyAI',
  'specific From language instead of Auto',
  'Auto-detect',
  'language pack is installed',
  'web app transcribes in the cloud',
  'language model',
]
for (const want of enAudio) {
  if (!COPY.en.faq3P.includes(want)) {
    throw new Error(`en FAQ must say where audio goes: missing ${want} — ${COPY.en.faq3P}`)
  }
}

const zhAudio = [
  '「听写」使用自动语言识别，所以音频会送到 AssemblyAI 进行云端转写',
  '整场会话都走云端',
  'AssemblyAI',
  '「翻译」只有在「从」里选了具体语言',
  '「自动识别」',
  '语言包已安装',
  '网页版',
  '语言模型',
]
for (const want of zhAudio) {
  if (!COPY.zh.faq3P.includes(want)) {
    throw new Error(`zh FAQ must say where audio goes: missing ${want} — ${COPY.zh.faq3P}`)
  }
}

for (const staleLead of [
  'Listen (dictation) always sends',
  'Listen（听写）的音频总是送到云端',
]) {
  if (COPY.en.faq3P.includes(staleLead) || COPY.zh.faq3P.includes(staleLead)) {
    throw new Error(`FAQ must not keep the first-commit Listen lead: ${staleLead}`)
  }
}

for (const latinLabel of ['Listen', 'Translate', 'From']) {
  if (COPY.zh.faq3P.includes(latinLabel)) {
    throw new Error(`zh FAQ must use「听写」/「翻译」/「从」, not ${latinLabel}`)
  }
}

if (!COPY.en.faq3P.includes('delete a saved session in History')) {
  throw new Error(`en FAQ must say a saved session is deleted in History: ${COPY.en.faq3P}`)
}
if (!COPY.zh.faq3P.includes('在「历史」里删除已保存的会话')) {
  throw new Error(`zh FAQ must say a saved session is deleted in「历史」: ${COPY.zh.faq3P}`)
}
for (const staleDeletion of [
  'delete stored history from Account',
  '账户页删除已存储的历史',
  '账户里删除已存记录',
]) {
  if (COPY.en.faq3P.includes(staleDeletion) || COPY.zh.faq3P.includes(staleDeletion)) {
    throw new Error(`FAQ must not delete saved sessions from Account: ${staleDeletion}`)
  }
}
