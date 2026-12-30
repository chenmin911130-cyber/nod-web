import { localeFromSitePath } from './siteLocale'

function eq<T>(got: T, want: T, label: string) {
  if (got !== want) throw new Error(`${label}: got ${String(got)}, want ${String(want)}`)
}

eq(localeFromSitePath('/'), 'en', 'English landing')
eq(localeFromSitePath('/zh'), 'en', 'legacy /zh resolves to English')
eq(localeFromSitePath('/privacy'), 'en', 'legal pages stay English')
console.log('siteLocale tests passed')
