import { lazy, Suspense } from 'react'
import { sitePathFromLocation } from '../native'
import { localeFromSitePath } from '../siteLocale'
import Landing from '../landing/Landing'
import AdminPage from './Admin'
import AccountPage from './Account'
import { ForgotPage, LoginPage, ResetPage, SignupPage } from './AuthPages'
import { ConsentPage, PrivacyPage, SupportPage, TermsPage } from './Legal'
import '../landing/Landing.css'

const ClerkChrome = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.ClerkChrome })))
const SSOCallbackPage = lazy(() => import('./ClerkAuth').then((m) => ({ default: m.SSOCallbackPage })))

export default function Site({ clerkEnabled = false }: { clerkEnabled?: boolean }) {
  const path = sitePathFromLocation()
  const page =
    path === '/login' ? (
      <LoginPage clerkEnabled={clerkEnabled} />
    ) : path === '/signup' ? (
      <SignupPage clerkEnabled={clerkEnabled} />
    ) : path === '/sso-callback' ? (
      clerkEnabled ? (
        <Suspense fallback={<div className="nod-site-page" />}>
          <SSOCallbackPage />
        </Suspense>
      ) : (
        <LoginPage />
      )
    ) : path === '/forgot' ? (
      <ForgotPage />
    ) : path === '/reset' ? (
      <ResetPage />
    ) : path === '/account' ? (
      <AccountPage />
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
      <Landing locale={localeFromSitePath(path)} clerkEnabled={clerkEnabled} />
    )

  if (!clerkEnabled) return page
  return (
    <>
      <Suspense fallback={null}>
        <ClerkChrome />
      </Suspense>
      {page}
    </>
  )
}
