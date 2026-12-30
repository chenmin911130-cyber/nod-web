import { lazy, Suspense, useEffect } from 'react'
import { sitePathFromLocation, wantsNativeReturn } from '../native'
import Landing from '../landing/Landing'
import AdminPage from './Admin'
import { ConsentPage, PrivacyPage, SupportPage, TermsPage } from './Legal'

const ClerkChrome = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.ClerkChrome })))
const NativeGoogleHopPage = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.NativeGoogleHopPage })))
const SSOCallbackPage = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.SSOCallbackPage })))

const BLANK_HOP = <div style={{ minHeight: '100dvh', background: '#0a0a0c' }} />

function RedirectToEnglish({ path }: { path: string }) {
  useEffect(() => {
    const sub = path.replace(/^\/zh\/?/, '').split('/')[0]
    const target = ['privacy', 'support', 'terms', 'consent'].includes(sub) ? `/${sub}` : '/'
    window.location.replace(target)
  }, [path])
  return BLANK_HOP
}

export default function Site({ clerkEnabled = false }: { clerkEnabled?: boolean }) {
  const path = sitePathFromLocation()
  const isNativeGoogleHop = (path === '/login' && wantsNativeReturn()) || path === '/sso-callback'

  const page =
    path === '/zh' || path.startsWith('/zh/') ? (
      <RedirectToEnglish path={path} />
    ) : path === '/login' && wantsNativeReturn() ? (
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
      <Landing />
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
