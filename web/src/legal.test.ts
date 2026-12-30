import { CONSENT_LEAD, CONSENT_USE, CONTACT_EMAIL, TERMS_SERVICE } from './legalCopy'
import { PRIVACY_POLICY, SUPPORT } from './site/content'

const privacy = PRIVACY_POLICY.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)
const support = SUPPORT.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)
const ACCOUNT_LOG_SENTENCE_EN =
  'Our servers also keep operation logs that carry your account ID. We use them only to make the app work and to troubleshoot problems, never for advertising or tracking.'

function must(haystack: string, needle: string, name: string) {
  if (!haystack.includes(needle)) throw new Error(`${name}: missing ${JSON.stringify(needle)}`)
}

function mustNot(haystack: string, needle: string, name: string) {
  if (haystack.toLowerCase().includes(needle.toLowerCase())) {
    throw new Error(`${name} must not contain ${JSON.stringify(needle)}`)
  }
}

must(privacy, 'Recordings stay on your iPhone and are never uploaded', 'privacy no audio upload')
must(privacy, 'Ollama API', 'privacy AI provider')
must(privacy, 'Delete account', 'privacy account deletion')
must(privacy, CONTACT_EMAIL, 'privacy contact email')
must(privacy, ACCOUNT_LOG_SENTENCE_EN, 'privacy account-ID operation logs')
mustNot(privacy, '中文', 'privacy English-only')

must(support, 'Reply ideas', 'support 2.3 Reply ideas')
must(support, 'Apple Watch', 'support 2.3 Watch')
must(support, CONTACT_EMAIL, 'support contact email')
mustNot(support, 'bilingual', 'support no bilingual')
mustNot(support, 'translation', 'support no translation')
mustNot(support, '中文', 'support English-only')

for (const forbidden of ['draft', 'Aria', 'OpenRouter', 'medical', 'health', 'performance guarantees', 'AssemblyAI', 'DeepSeek', 'ElevenLabs', 'Clerk']) {
  mustNot(privacy, forbidden, 'privacy')
  mustNot(support, forbidden, 'support')
}

if (/interview rehearsal/.test(TERMS_SERVICE)) throw new Error('Terms must not lead with interview rehearsal')
if (/hidden prompt in a live interview/.test(CONSENT_USE)) throw new Error('Consent must not position Nodpilot as a live-interview cheat')
if (/coming soon/.test(CONSENT_LEAD)) throw new Error('Consent must not advertise Windows desktop as part of this test')
console.log('legal.test.ts ok')
