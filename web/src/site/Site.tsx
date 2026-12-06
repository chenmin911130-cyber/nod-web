import { lazy, Suspense } from 'react'
import { sitePathFromLocation, wantsNativeReturn } from '../native'
import { localeFromSitePath } from '../siteLocale'
import Landing from '../landing/Landing'
import AdminPage from './Admin'
import { ConsentPage, PrivacyPage, SupportPage, TermsPage } from './Legal'
import '../landing/Landing.css'

const ClerkChrome = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.ClerkChrome })))
const NativeGoogleHopPage = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.NativeGoogleHopPage })))
const SSOCallbackPage = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.SSOCallbackPage })))

const BLANK_HOP = <div style={{ minHeight: '100dvh', background: '#0b0b0c' }} />

export default function Site({ clerkEnabled = false }: { clerkEnabled?: boolean }) {
  const path = sitePathFromLocation()
  const isNativeGoogleHop = (path === '/login' && wantsNativeReturn()) || path === '/sso-callback'

  const page =
    path === '/login' && wantsNativeReturn() ? (
      clerkEnabled ? (
        <Suspense fallback={BLANK_HOP}>
          <NativeGoogleHopPage />
        </Suspense>
      ) : (
        BLANK_HOP
      )
    ) : path === '/sso-callback' ? (
      clerkEnabled ? (
        <Suspense fallback={BLANK_HOP}>
          <SSOCallbackPage />
        </Suspense>
      ) : (
        BLANK_HOP
      )
    ) : path === '/privacy' ? (
      <PrivacyPage />
    ) : path === '/support' ? (
      <SupportPage />
    ) : path === '/terms' ? (
      <TermsPage />
    ) : path === '/consent' ? (
      <ConsentPage />
    ) : path === '/admin' ? (
      <AdminPage />
    ) : (
      <Landing locale={localeFromSitePath(path)} />
    )

  if (!clerkEnabled || !isNativeGoogleHop) return page
  return (
    <>
      <Suspense fallback={null}>
        <ClerkChrome />
      </Suspense>
      {page}
    </>
  )
}
