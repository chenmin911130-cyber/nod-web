import { useEffect, useRef, useState } from 'react'
import {
  AuthenticateWithRedirectCallback,
  GoogleOneTap,
  useAuth,
  useClerk,
  useSignIn,
} from '@clerk/clerk-react'
import { getToken, setToken } from '../auth'
import {
  CLERK_CAPTCHA_ELEMENT_ID,
  CLERK_LOAD_TIMEOUT_MS,
  googleButtonDisabled,
  googleButtonLabel,
  googleLoadError,
} from '../googleAuth'
import { apiUrl, maybeReturnToNativeApp, nativeGo, safeNextPath, wantsNativeReturn } from '../native'
import { track } from './track'
import './Site.css'

async function exchangeClerkSession(sessionToken: string) {
  const res = await fetch(apiUrl('/api/auth/clerk'), {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token: sessionToken }),
  })
  const data = (await res.json().catch(() => ({}))) as {
    token?: string
    user?: { created_at?: string | null }
    detail?: unknown
  }
  if (!res.ok || !data.token) {
    const detail = data.detail
    throw new Error(typeof detail === 'string' ? detail : 'Invalid Google session')
  }
  setToken(data.token)
  const created = data.user?.created_at ? Date.parse(data.user.created_at) : 0
  if (created && Date.now() - created < 120_000) {
    track('signup_success', { method: 'google' })
  }
}

export function ClerkChrome() {
  return (
    <>
      <ClerkSignOutGate />
      <ClerkExchange />
    </>
  )
}

export function ClerkSignOutGate() {
  const clerk = useClerk()
  const ran = useRef(false)

  useEffect(() => {
    if (ran.current) return
    if (new URLSearchParams(window.location.search).get('signout') !== '1') return
    ran.current = true
    const dest = new URLSearchParams(window.location.search).get('deleted') === '1' ? '/?deleted=1' : '/'
    void clerk.signOut({ redirectUrl: dest })
  }, [clerk])

  return null
}

export function ClerkExchange() {
  const { isLoaded, isSignedIn, getToken: getClerkToken } = useAuth()
  const clerk = useClerk()
  const ran = useRef(false)

  useEffect(() => {
    if (!isLoaded || !isSignedIn || ran.current) return
    if (new URLSearchParams(window.location.search).get('signout') === '1') return
    ran.current = true
    void (async () => {
      try {
        const sessionToken = await getClerkToken({ skipCache: true })
        if (sessionToken) await exchangeClerkSession(sessionToken)
      } catch {
        ran.current = false
        await clerk.signOut().catch(() => undefined)
        return
      }
      if (maybeReturnToNativeApp(getToken())) return
      const path = window.location.pathname.replace(/\/+$/, '') || '/'
      const view = new URLSearchParams(window.location.search).get('view')
      if (path === '/login' || path === '/signup' || path === '/sso-callback' || view === 'login' || view === 'signup' || view === 'sso-callback') {
        const next = safeNextPath(new URLSearchParams(window.location.search).get('next'))
        nativeGo(next, true)
      }
    })()
  }, [clerk, getClerkToken, isLoaded, isSignedIn])

  return null
}

export function ClerkOneTap() {
  return (
    <GoogleOneTap
      signInForceRedirectUrl="/login?next=/app"
      signUpForceRedirectUrl="/login?next=/app"
    />
  )
}

export function NativeGoogleButton() {
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const start = async () => {
    setBusy(true)
    setErr('')
    try {
      track('cta_google')
      const { Browser } = await import('@capacitor/browser')
      await Browser.open({ url: 'https://nodpilot.com/login?native_return=1' })
      setBusy(false)
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : 'Google sign-in failed')
      setBusy(false)
    }
  }

  return (
    <div className="google-auth">
      <button className="button google-btn" type="button" onClick={() => void start()} disabled={busy}>
        <GoogleMark />
        {busy ? 'Opening Google…' : 'Continue with Google'}
      </button>
      {err && <div className="site-err">{err}</div>}
    </div>
  )
}

export function GoogleButton({ next = '/app' }: { next?: string }) {
  const dest = safeNextPath(next)
  const { isLoaded, isSignedIn, getToken: getClerkToken } = useAuth()
  const clerk = useClerk()
  const { signIn } = useSignIn()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [loadFailed, setLoadFailed] = useState(false)

  useEffect(() => {
    if (isLoaded) {
      setLoadFailed(false)
      return
    }
    const timer = window.setTimeout(() => setLoadFailed(true), CLERK_LOAD_TIMEOUT_MS)
    return () => window.clearTimeout(timer)
  }, [isLoaded])

  const start = async () => {
    setBusy(true)
    setErr('')
    try {
      if (isSignedIn) {
        const sessionToken = await getClerkToken({ skipCache: true })
        if (!sessionToken) throw new Error('Google session expired. Try again.')
        await exchangeClerkSession(sessionToken)
        if (maybeReturnToNativeApp(getToken())) return
        nativeGo(dest, true)
        return
      }
      if (!signIn) {
        setBusy(false)
        return
      }
      track('cta_google')
      const complete = `/login?next=${encodeURIComponent(dest)}${wantsNativeReturn() ? '&native_return=1' : ''}`
      if (typeof signIn.authenticateWithRedirect === 'function') {
        await signIn.authenticateWithRedirect({
          strategy: 'oauth_google',
          redirectUrl: '/sso-callback',
          redirectUrlComplete: complete,
        })
        return
      }
      const sso = (signIn as { sso?: (opts: Record<string, string>) => Promise<unknown> }).sso
      if (sso) {
        await sso({
          strategy: 'oauth_google',
          redirectUrl: complete,
          redirectCallbackUrl: '/sso-callback',
        })
        return
      }
      setErr('Google sign-in is unavailable in this build')
      setBusy(false)
    } catch (ex) {
      await clerk.signOut().catch(() => undefined)
      setErr(ex instanceof Error ? ex.message : 'Google sign-in failed')
      setBusy(false)
    }
  }

  const state = { isLoaded, busy, isSignedIn: Boolean(isSignedIn), loadFailed }
  const loadErr = googleLoadError(loadFailed)

  return (
    <div className="google-auth">
      <button
        className="button google-btn"
        type="button"
        onClick={() => void start()}
        disabled={googleButtonDisabled(state)}
        aria-busy={!isLoaded && !loadFailed}
      >
        <GoogleMark />
        {googleButtonLabel(state)}
      </button>
      {isSignedIn && !err && !loadFailed && <div className="site-ok">You're already signed in with Google.</div>}
      {(err || loadErr) && <div className="site-err">{err || loadErr}</div>}
      <div id={CLERK_CAPTCHA_ELEMENT_ID} />
    </div>
  )
}

const HOP_SHELL_STYLE = {
  minHeight: '100dvh',
  background: '#0b0b0c',
  color: '#f2f2f2',
  display: 'grid',
  placeItems: 'center',
  padding: '24px',
  fontFamily: '-apple-system, BlinkMacSystemFont, "SF Pro Text", system-ui, sans-serif',
  textAlign: 'center' as const,
}

/**
 * Silent dark hop used by the iOS app's "Continue with Google" sheet
 * (`/login?native_return=1`). Never renders web sign-in chrome, email forms,
 * or web workspace links — it immediately redirects into Google OAuth and
 * returns the exchanged session token straight to `nodpilot://`.
 */
export function NativeGoogleHopPage() {
  const { isLoaded, isSignedIn, getToken: getClerkToken } = useAuth()
  const clerk = useClerk()
  const { signIn } = useSignIn()
  const started = useRef(false)
  const [err, setErr] = useState('')
  const [loadFailed, setLoadFailed] = useState(false)

  useEffect(() => {
    if (isLoaded) {
      setLoadFailed(false)
      return
    }
    const timer = window.setTimeout(() => setLoadFailed(true), CLERK_LOAD_TIMEOUT_MS)
    return () => window.clearTimeout(timer)
  }, [isLoaded])

  const launch = async () => {
    setErr('')
    try {
      if (isSignedIn) {
        const sessionToken = await getClerkToken({ skipCache: true })
        if (!sessionToken) throw new Error('Google session expired. Try again.')
        await exchangeClerkSession(sessionToken)
        maybeReturnToNativeApp(getToken())
        return
      }
      if (!signIn) return
      const complete = '/login?native_return=1'
      if (typeof signIn.authenticateWithRedirect === 'function') {
        await signIn.authenticateWithRedirect({
          strategy: 'oauth_google',
          redirectUrl: '/sso-callback',
          redirectUrlComplete: complete,
        })
        return
      }
      const sso = (signIn as { sso?: (opts: Record<string, string>) => Promise<unknown> }).sso
      if (sso) {
        await sso({
          strategy: 'oauth_google',
          redirectUrl: complete,
          redirectCallbackUrl: '/sso-callback',
        })
        return
      }
      setErr('Google sign-in is unavailable right now.')
    } catch (ex) {
      await clerk.signOut().catch(() => undefined)
      setErr(ex instanceof Error ? ex.message : 'Google sign-in failed')
    }
  }

  useEffect(() => {
    if (!isLoaded || started.current) return
    if (!isSignedIn && !signIn) return
    started.current = true
    void launch()
  }, [isLoaded, isSignedIn, signIn])

  const loadErr = googleLoadError(loadFailed)
  const message = err || loadErr

  return (
    <div style={HOP_SHELL_STYLE}>
      <div style={{ maxWidth: 320 }}>
        <p style={{ margin: 0, fontSize: 15, color: '#a1a1aa' }}>
          {message || 'Continuing with Google…'}
        </p>
        {message && (
          <button
            type="button"
            onClick={() => {
              started.current = false
              void launch()
            }}
            style={{
              marginTop: 16,
              padding: '10px 20px',
              borderRadius: 999,
              border: 'none',
              background: '#e3be7a',
              color: '#0b0b0c',
              fontWeight: 600,
              fontSize: 15,
              cursor: 'pointer',
            }}
          >
            Try again
          </button>
        )}
        <div id={CLERK_CAPTCHA_ELEMENT_ID} />
      </div>
    </div>
  )
}

export function SSOCallbackPage() {
  return (
    <div style={HOP_SHELL_STYLE}>
      <div>
        <p style={{ margin: 0, fontSize: 15, color: '#a1a1aa' }}>Finishing sign-in…</p>
        <AuthenticateWithRedirectCallback />
        <div id={CLERK_CAPTCHA_ELEMENT_ID} />
      </div>
    </div>
  )
}

function GoogleMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.3 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.1 8 3l5.7-5.7C34.2 6.1 29.4 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.5-.4-3.5z" />
      <path fill="#FF3D00" d="M6.3 14.7l6.6 4.8C14.7 16 19 12 24 12c3.1 0 5.8 1.1 8 3l5.7-5.7C34.2 6.1 29.4 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
      <path fill="#4CAF50" d="M24 44c5.2 0 10-2 13.6-5.2l-6.3-5.3C29.2 35.1 26.7 36 24 36c-5.3 0-9.7-3.3-11.3-8l-6.5 5C9.6 39.6 16.3 44 24 44z" />
      <path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-1.1 3.2-3.5 5.8-6.7 7.5l.1.1 6.3 5.3C36.9 41.5 44 36 44 24c0-1.3-.1-2.5-.4-3.5z" />
    </svg>
  )
}
