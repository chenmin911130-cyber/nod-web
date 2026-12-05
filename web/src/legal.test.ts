import { CONSENT_LEAD, CONSENT_USE, CONTACT_EMAIL, TERMS_SERVICE } from './legalCopy'
import { PRIVACY_POLICY } from './site/content'

const privacy = PRIVACY_POLICY.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)
const ACCOUNT_LOG_SENTENCE_EN =
  'Our servers also keep operation logs that carry your account ID. We use them only to make the app work and to troubleshoot problems, never for advertising or tracking.'
const ACCOUNT_LOG_SENTENCE_ZH =
  '我们的服务器还会保留带有你账号 ID 的运行/操作日志，仅用于让应用正常运行和排查问题，绝不用于广告或跟踪。'

function must(needle: string, name: string) {
  if (!privacy.includes(needle)) throw new Error(`Privacy: missing ${JSON.stringify(needle)}`)
}

function mustNot(needle: string) {
  if (privacy.toLowerCase().includes(needle.toLowerCase())) {
    throw new Error(`Privacy must not contain ${JSON.stringify(needle)}`)
  }
}

must('Last updated: 2026-12-06', 'privacy last-updated line')
must('Recordings stay on your iPhone and are never uploaded', 'privacy 2.0 no audio upload')
must('录音只保存在你的 iPhone 上，不会上传', 'privacy Chinese 2.0 no audio upload')
must('Apple Watch recordings go straight from your Apple Watch to your iPhone', 'privacy 2.0 Watch transfer')
must(
  'audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection',
  'privacy Listen cloud transcription',
)
must('whole session', 'privacy Listen cloud for the whole session')
must('the Auto-detect choice in the Translate From picker', 'privacy Translate Auto-detect label')
must(
  'the next session you start in that language uses AssemblyAI',
  'privacy mid-session failure routing',
)
must('AssemblyAI', 'privacy cloud transcription provider')
must('Ollama', 'privacy language-model provider')
must('DeepSeek', 'privacy fallback language-model provider')
must('ElevenLabs', 'privacy text-to-speech provider')
must('Clerk', 'privacy web sign-in provider')
must('uses the microphone only after you tap Start', 'privacy microphone start')
must('under 13', 'privacy children')
must('30 days', 'privacy retention')
must('Delete account', 'privacy account deletion')
must('Limits', 'privacy limits section')
must(
  'does not promise that audio or text is confined to the device',
  'privacy limits cloud fallback',
)
must('不承诺音频或文字只保留在设备上', 'privacy Chinese limits cloud fallback')
must(CONTACT_EMAIL, 'privacy contact email')
must('本政策', 'privacy Chinese policy wording')
must('说明', 'privacy Chinese limits heading')
must('「听写」里没有语言选择', 'privacy Chinese Listen cloud transcription')
must('整场会话都走云端', 'privacy Chinese Listen cloud for the whole session')
must('「翻译」只有在以下条件全部成立时才在本机转写', 'privacy Chinese Translate conditions')
must('删除账号', 'privacy Chinese account deletion')
must('13 岁', 'privacy Chinese children')
must('输入要翻译的文字', 'privacy typed translation')
must('not saved to History', 'privacy typed translation retention')
must(ACCOUNT_LOG_SENTENCE_EN, 'privacy account-ID operation logs')
must(ACCOUNT_LOG_SENTENCE_ZH, 'privacy Chinese account-ID operation logs')
for (const sentence of [ACCOUNT_LOG_SENTENCE_EN, ACCOUNT_LOG_SENTENCE_ZH]) {
  if (/\d/.test(sentence)) throw new Error(`Privacy account-log sentence must not contain digits: ${sentence}`)
  if (/days?|天/i.test(sentence)) {
    throw new Error(`Privacy account-log sentence must not state a retention period: ${sentence}`)
  }
}

for (const forbidden of [
  'draft',
  '本草案',
  'Aria',
  'OpenRouter',
  'Live Activity',
  'Keep recording',
  'medical',
  'free public testing',
  'stays on the device only',
  'streamed to AssemblyAI',
  'Listen (dictation)',
  'Listen（听写）',
  'Listen 里没有语言选择',
  'delete stored history from Account',
  '账户页删除已存储的历史',
  'transcription runs on the device by default',
  '转写默认在本机完成',
  'switches to cloud transcription automatically',
  '会自动改用云端转写',
  'health',
  '健康',
  'performance guarantees',
]) {
  mustNot(forbidden)
}

if (/interview rehearsal/.test(TERMS_SERVICE)) {
  throw new Error('Terms must not lead with interview rehearsal')
}

if (/hidden prompt in a live interview/.test(CONSENT_USE)) {
  throw new Error('Consent must not position Nodpilot as a live-interview cheat')
}

if (/coming soon/.test(CONSENT_LEAD)) {
  throw new Error('Consent must not advertise Windows desktop as part of this test')
}
