export const APP_STORE_URL = 'https://apps.apple.com/app/id6811684789'

export const SITE_META = {
  title: 'NodPilot: AI Meeting Notes — iPhone & Apple Watch',
  description:
    'Record a meeting or lecture on iPhone or Apple Watch, follow live captions, get Reply ideas during the conversation, and read an automatic report when you stop. Requires iOS 26.',
} as const

export const REPORT_PARTS = [
  {
    id: 'summary',
    label: 'Summary',
    desc: 'What happened, in a few lines.',
    top: '19%',
    height: '12%',
  },
  {
    id: 'decisions',
    label: 'Decisions',
    desc: 'What everyone agreed on.',
    top: '32%',
    height: '9.4%',
  },
  {
    id: 'actions',
    label: 'Action items',
    desc: 'What happens next, who has it, and when it’s due.',
    top: '41.7%',
    height: '14.7%',
  },
] as const
