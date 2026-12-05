import { CONSENT_LEAD, CONSENT_USE, CONTACT_EMAIL, PRIVACY_AUDIO, TERMS_SERVICE } from './legalCopy'
import { PRIVACY_POLICY } from './site/content'
import { parseMarkdown } from './site/markdown'

const privacy = PRIVACY_POLICY.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)
const audio = PRIVACY_AUDIO.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)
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

must('Last updated: 2026-12-04', 'privacy last-updated line')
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
  'Watch',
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

// The native consent sheet opens /privacy, which now renders PRIVACY_AUDIO after
// the general policy. Both halves are checked section by section.
function audioMust(needle: string, name: string) {
  if (!audio.includes(needle)) throw new Error(`Privacy audio: missing ${JSON.stringify(needle)} (${name})`)
}

function audioMustNot(needle: string) {
  if (audio.toLowerCase().includes(needle.toLowerCase())) {
    throw new Error(`Privacy audio must not contain ${JSON.stringify(needle)}`)
  }
}

audioMust('## Native meeting reports (in-app recording)', 'audio English heading')
audioMust('## 原生会议报告（应用内录音）', 'audio Chinese heading')
audioMust('Last updated: 2026-12-05', 'audio English last-updated date')
audioMust('本节更新：2026-12-05', 'audio Chinese last-updated date')

// Consent: first upload only, and refusing still allows the local-only path.
audioMust('before the first upload of a meeting', 'audio first-upload consent')
audioMust('第一次上传某场会议之前', 'audio Chinese first-upload consent')
audioMust('can still record with On device only', 'audio decline still local only')
audioMust('你仍然可以选择「只在设备上」录音', 'audio Chinese decline still local only')

// Upload, processors, hosting.
audioMust('Audio is uploaded for transcription', 'audio English upload')
audioMust('会上传音频用于转写', 'audio Chinese upload')
audioMust('AssemblyAI', 'audio AssemblyAI')
audioMust('United States by default', 'audio AssemblyAI US processing')
audioMust('默认在美国处理数据', 'audio Chinese AssemblyAI US processing')
audioMust('DeepSeek model hosted by Ollama', 'audio DeepSeek via Ollama')
audioMust('Ollama 托管的 DeepSeek 模型', 'audio Chinese DeepSeek via Ollama')
audioMust('Google Cloud Run in australia-southeast1', 'audio Cloud Run region')
audioMust('Google Cloud Run（australia-southeast1）', 'audio Chinese Cloud Run region')
audioMust('Cloudflare for delivery', 'audio Cloudflare delivery')
audioMust('Cloudflare R2', 'audio Cloudflare R2')
audioMust('cross-border processing', 'audio cross-border')
audioMust('跨境处理', 'audio Chinese cross-border')

// Local-only: device text for the report, no audio.
audioMust('On device only', 'audio local-only label')
audioMust('we receive no audio', 'audio local-only no audio')
audioMust('sends us the text lines it transcribed', 'audio local-only sends text')
audioMust('「只在设备上」', 'audio Chinese local-only label')
audioMust('我们不会收到音频', 'audio Chinese local-only no audio')
audioMust(
  '设备只把已经转写的文字发给我们用来生成报告',
  'audio Chinese local-only sends text',
)

// Both deletion caps: audio 24 h after upload, report text 7 days when unacknowledged.
audioMust('within 24 hours of upload', 'audio 24 h cap')
audioMust('上传后 24 小时内删除', 'audio Chinese 24 h cap')
audioMust('acknowledges that it has been delivered', 'audio delivery acknowledgement')
audioMust('确认已取回后删除', 'audio Chinese delivery acknowledgement')
audioMust('7 days at most', 'audio 7 day cap')
audioMust('最多保留 7 天', 'audio Chinese 7 day cap')

// Account deletion, provider copies, future providers.
audioMust('Delete account', 'audio account deletion')
audioMust('ask AssemblyAI and the model provider to delete', 'audio provider copy removal')
audioMust('要求 AssemblyAI 和模型服务商删除', 'audio Chinese provider copy removal')
audioMust('update this policy first and ask for your consent again', 'audio provider change')
audioMust('先更新本政策，并在下一次上传前重新征得你的同意', 'audio Chinese provider change')
audioMust('The sections above still describe the rest of the app', 'audio scoping to native reports')
audioMust('上面各节仍然适用于应用的其他功能', 'audio Chinese scoping to native reports')
audioMust(CONTACT_EMAIL, 'audio contact email')

for (const forbidden of [
  'draft',
  'aria',
  'watch',
  'medical',
  'health',
  '健康',
  'free public testing',
  'stays on the device only',
  'streamed to assemblyai',
  'switches to cloud transcription automatically',
  '会自动改用云端转写',
  'performance guarantees',
  'coming soon',
  'pricing',
  'price',
  'upgrade',
  'checkout',
  'subscribe',
  'subscription',
  'free trial',
  'buy now',
  '￥',
  '¥',
]) {
  audioMustNot(forbidden)
}

// The consent-linked page keeps only the contact link: no pricing, upgrade,
// checkout or signup link is rendered inside the native section.
function hrefs(blocks: ReturnType<typeof parseMarkdown>): string[] {
  return blocks.flatMap((block) => {
    const texts = block.kind === 'ul' ? block.items : [block.text]
    return texts.flatMap((text) => [...text.matchAll(/\]\(([^)]+)\)/g)].map((match) => match[1]))
  })
}

const audioBlocks = parseMarkdown(PRIVACY_AUDIO, CONTACT_EMAIL)
const audioHrefs = hrefs(audioBlocks)
if (audioHrefs.length === 0) throw new Error('Privacy audio: expected the contact link to render')
for (const href of audioHrefs) {
  if (href !== `mailto:${CONTACT_EMAIL}`) {
    throw new Error(`Privacy audio must only link to the contact email, found ${JSON.stringify(href)}`)
  }
}

// Whole /privacy render: the general policy plus the native section, bilingual.
const privacyPageBlocks = [...parseMarkdown(PRIVACY_POLICY, CONTACT_EMAIL), ...audioBlocks]
for (const href of hrefs(privacyPageBlocks)) {
  if (!href.startsWith('mailto:')) {
    throw new Error(`Privacy page must not link out to ${JSON.stringify(href)}`)
  }
}
const headings = privacyPageBlocks.filter((block) => block.kind === 'h2').map((block) => block.text)
for (const heading of ['English', '中文', 'Native meeting reports (in-app recording)', '原生会议报告（应用内录音）']) {
  if (!headings.includes(heading)) throw new Error(`Privacy page: missing heading ${JSON.stringify(heading)}`)
}

// Section-by-section: both halves carry the same sections in the same order.
const halves = PRIVACY_AUDIO.split('## 原生会议报告（应用内录音）')
if (halves.length !== 2) throw new Error('Privacy audio: expected exactly one English and one Chinese half')
const enSections = parseMarkdown(halves[0], CONTACT_EMAIL).filter((block) => block.kind !== 'h2')
const zhSections = parseMarkdown(halves[1], CONTACT_EMAIL)
if (enSections.length !== zhSections.length) {
  throw new Error(`Privacy audio: English has ${enSections.length} sections, Chinese has ${zhSections.length}`)
}
for (let i = 0; i < enSections.length; i += 1) {
  if (enSections[i].kind !== zhSections[i].kind) {
    throw new Error(`Privacy audio: section ${i + 1} has a different shape in Chinese`)
  }
}

// Other legal pages keep their copy.
if (!TERMS_SERVICE.includes('AI Listening Assistant for live transcription')) {
  throw new Error('Terms copy must stay intact')
}
if (!CONSENT_LEAD.includes('Speech is sent to AssemblyAI')) {
  throw new Error('Consent copy must stay intact')
}
