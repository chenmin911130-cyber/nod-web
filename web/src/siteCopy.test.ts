import { CONTACT_EMAIL } from './legalCopy'
import { PRIVACY_POLICY, SUPPORT } from './site/content'
import { parseMarkdown } from './site/markdown'

const support = SUPPORT.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)
const privacy = PRIVACY_POLICY.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)
const ACCOUNT_LOG_SENTENCE_EN =
  'Our servers also keep operation logs that carry your account ID. We use them only to make the app work and to troubleshoot problems, never for advertising or tracking.'
const ACCOUNT_LOG_SENTENCE_ZH =
  '我们的服务器还会保留带有你账号 ID 的运行/操作日志，仅用于让应用正常运行和排查问题，绝不用于广告或跟踪。'

function must(haystack: string, needle: string, name: string) {
  if (!haystack.includes(needle)) throw new Error(`${name}: missing ${JSON.stringify(needle)}`)
}

function mustNot(haystack: string, needle: string, name: string) {
  if (haystack.toLowerCase().includes(needle.toLowerCase())) {
    throw new Error(`${name}: must not contain ${JSON.stringify(needle)}`)
  }
}

must(SUPPORT, '{{CONTACT_EMAIL}}', 'support copy uses the contact-email token')
must(support, CONTACT_EMAIL, 'support copy renders the contact email')
must(support, 'What can I do with Nodpilot?', 'support English FAQ')
must(support, 'Nodpilot 能做什么？', 'support Chinese FAQ')
must(support, 'How do I delete my account and data?', 'support English account-deletion FAQ')
must(support, '如何删除账号和数据', 'support Chinese account-deletion FAQ')
must(support, 'stored on our servers for History', 'support server storage')
must(
  support,
  '登录后，你的笔记和保存的场次会保存在我们的服务器上，用于历史记录',
  'support Chinese server storage',
)
must(support, 'not saved to History', 'support typed-translation retention')
must(support, 'Listen has no language picker', 'support Listen cloud transcription')
must(
  support,
  'audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection',
  'support Listen cloud transcription reason',
)
must(support, 'whole session', 'support Listen cloud for the whole session')
must(support, 'the Auto-detect choice in the picker', 'support Translate Auto-detect label')
must(
  support,
  '「听写」使用自动语言识别，所以音频会送到 AssemblyAI 进行云端转写',
  'support Chinese Listen cloud transcription reason',
)
must(support, '「翻译」只有在「从」里选了具体语言', 'support Chinese Translate conditions')
must(
  support,
  'Translate transcribes on the device only when',
  'support Translate on-device conditions',
)
must(
  support,
  'A mid-session on-device failure does not switch that session to the cloud',
  'support mid-session failure routing',
)
must(support, '30 days', 'support retention')
must(support, 'AssemblyAI', 'support cloud fallback')
must(support, '[privacy policy](/privacy)', 'support links to privacy')
must(support, CONTACT_EMAIL, 'support account-deletion contact')
if (/logs/i.test(support) || support.includes('日志')) {
  throw new Error('support copy must not mention logs')
}

for (const forbidden of [
  'Watch',
  'Live Activity',
  'push notification',
  'medical',
  'health-related',
  '健康相关',
  'Is Nodpilot for health-related use',
  'health',
  '健康',
  'performance guarantees',
  'Keep recording',
  'OpenRouter',
  'Windows',
  'Zoom',
  'Teams',
  'accuracy',
  'draft',
  'on the device by default',
  'Listen (dictation)',
  'Listen（听写）',
  'Listen 里没有语言选择',
  'delete stored history from Account',
  '账户里删除已存记录',
  'switches to cloud transcription automatically',
  '会自动改用云端',
  '默认都在本机',
]) {
  mustNot(support, forbidden, 'support copy')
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
  'Listen (dictation)',
  'Listen（听写）',
  'Listen 里没有语言选择',
  'delete stored history from Account',
  '账户里删除已存记录',
  'transcription runs on the device by default',
  '转写默认在本机完成',
  'switches to cloud transcription automatically',
  '会自动改用云端转写',
  'health',
  '健康',
  'performance guarantees',
]) {
  mustNot(privacy, forbidden, 'privacy copy')
}

must(privacy, 'Last updated: 2026-12-06', 'privacy last-updated line')
// P2-QUOTA-SERVER R1-2: 2.0 records on the iPhone only; the Apple Watch app is real
// and goes through the phone, so the policy must say both.
must(
  privacy,
  'Recordings stay on your iPhone and are never uploaded',
  'privacy 2.0 no-upload sentence',
)
must(
  privacy,
  '录音只保存在你的 iPhone 上，不会上传',
  'privacy Chinese 2.0 no-upload sentence',
)
must(privacy, 'Apple Watch recordings go straight from your Apple Watch to your iPhone', 'privacy Watch recordings route')
must(privacy, 'Apple Watch 上的录音通过 Apple 的手表连接直接传到你的 iPhone', 'privacy Chinese Watch recordings route')
must(privacy, 'Listen has no language picker', 'privacy Listen cloud transcription')
must(
  privacy,
  'audio in Listen is sent to AssemblyAI for cloud transcription, because Listen uses automatic language detection',
  'privacy Listen cloud transcription reason',
)
must(privacy, 'whole session', 'privacy Listen cloud for the whole session')
must(privacy, '「听写」里没有语言选择', 'privacy Chinese Listen cloud transcription')
must(privacy, '整场会话都走云端', 'privacy Chinese Listen cloud for the whole session')
must(
  privacy,
  'the Auto-detect choice in the Translate From picker',
  'privacy Translate Auto-detect label',
)
must(
  privacy,
  'Translate transcribes on the device only when all of these hold',
  'privacy Translate on-device conditions',
)
must(privacy, 'Third-party services we use', 'privacy providers section')
must(privacy, 'Where your data is stored and how long', 'privacy storage section')
must(privacy, 'Deleting your account and data', 'privacy deletion section')
must(privacy, 'Data we collect, no selling, no tracking', 'privacy data-collection section')
must(privacy, 'Children', 'privacy children section')
must(privacy, 'Limits', 'privacy limits section')
must(
  privacy,
  'does not promise that audio or text is confined to the device',
  'privacy limits cloud fallback',
)
must(privacy, '不承诺音频或文字只保留在设备上', 'privacy Chinese limits cloud fallback')
must(privacy, CONTACT_EMAIL, 'privacy contact email')
must(privacy, ACCOUNT_LOG_SENTENCE_EN, 'privacy account-ID operation logs')
must(privacy, ACCOUNT_LOG_SENTENCE_ZH, 'privacy Chinese account-ID operation logs')
for (const sentence of [ACCOUNT_LOG_SENTENCE_EN, ACCOUNT_LOG_SENTENCE_ZH]) {
  if (/\d/.test(sentence)) throw new Error(`Privacy account-log sentence must not contain digits: ${sentence}`)
  if (/days?|天/i.test(sentence)) {
    throw new Error(`Privacy account-log sentence must not state a retention period: ${sentence}`)
  }
}

const blocks = parseMarkdown(SUPPORT, CONTACT_EMAIL)
const paragraphs = blocks.filter((block) => block.kind === 'p')
if (paragraphs.length === 0) throw new Error('support markdown must render paragraphs')
if (!blocks.some((block) => block.kind === 'h2' && block.text === 'English')) {
  throw new Error('support markdown must render the English heading')
}
if (!blocks.some((block) => block.kind === 'h2' && block.text === '中文')) {
  throw new Error('support markdown must render the Chinese heading')
}
const flat = paragraphs.map((block) => (block.kind === 'p' ? block.text : '')).join('\n')
must(flat, CONTACT_EMAIL, 'rendered support paragraphs')

const privacyBlocks = parseMarkdown(PRIVACY_POLICY, CONTACT_EMAIL)
if (!privacyBlocks.some((block) => block.kind === 'ul' && block.items.length > 0)) {
  throw new Error('privacy markdown must render the provider and retention lists')
}
