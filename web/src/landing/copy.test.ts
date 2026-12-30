import { APP_STORE_URL, REPORT_PARTS, SITE_META } from './copy'

function assert(cond: boolean, msg: string) {
  if (!cond) throw new Error(msg)
}

assert(APP_STORE_URL === 'https://apps.apple.com/app/id6811684789', 'App Store URL matches NodPilot')
assert(SITE_META.title.includes('NodPilot: AI Meeting Notes'), 'Title includes product name')
assert(!/bilingual|translat|中文/i.test(SITE_META.title + ' ' + SITE_META.description), 'No bilingual/translation/Chinese in metadata')
assert(REPORT_PARTS.length === 3, 'Three report highlight parts')
console.log('landing copy tests passed')
