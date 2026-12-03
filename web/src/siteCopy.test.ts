import { CONTACT_EMAIL } from './legalCopy'
import { PRIVACY_POLICY, SUPPORT } from './site/content'
import { parseMarkdown } from './site/markdown'

const support = SUPPORT.split('{{CONTACT_EMAIL}}').join(CONTACT_EMAIL)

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
must(support, 'not for health-related use', 'support English health disclaimer')
must(support, '不涉及健康相关用途', 'support Chinese health disclaimer')
must(support, 'AssemblyAI', 'support cloud fallback')
must(support, '[privacy policy](/privacy)', 'support links to privacy')

for (const forbidden of [
  'Watch',
  'Live Activity',
  'push notification',
  'medical',
  '30 days',
  'Keep recording',
  'DeepSeek',
  'OpenRouter',
  'Windows',
  'Zoom',
  'Teams',
  'accuracy',
]) {
  mustNot(support, forbidden, 'support copy')
  mustNot(PRIVACY_POLICY, forbidden, 'privacy copy')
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
