import { Capacitor } from '@capacitor/core'
import { SITE_ORIGIN } from './siteOrigin'
import { nativeReturnHopPath, planNativeReturn, type NativeReturnPlan } from './nativeReturn'

export const NATIVE_API_ORIGIN = 'https://nodpilot.com'
export const NATIVE_AUTH_SCHEME = 'nodpilot'

export function isNativeApp(): boolean {
  try {
    return Capacitor.isNativePlatform()
  } catch {
    return false
  }
}

export function isAndroidApp(): boolean {
  try {
    return Capacitor.getPlatform() === 'android'
  } catch {
    return false
  }
}

/** Marketing version plus iOS build, e.g. `1.0 (12)`. */
export function formatAppBuild(version: string, build: string): string {
  const v = version.trim()
  const b = build.trim()
  if (!b) return v
  if (!v || v === b) return b
  return `${v} (${b})`
}

export async function readNativeAppBuild(): Promise<string> {
  if (!isNativeApp()) return ''
  try {
    const { App } = await import('@capacitor/app')
    const info = await App.getInfo()
    return formatAppBuild(info.version || '', info.build || '')
  } catch {
    return ''
  }
}

export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  const prefix = isNativeApp() ? NATIVE_API_ORIGIN : ''
  return `${prefix}${path.startsWith('/') ? path : `/${path}`}`
}

export function wsUrl(): string {
  if (isNativeApp()) return `${NATIVE_API_ORIGIN.replace(/^http/, 'ws')}/ws`
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${location.host}/ws`
}

const DEFAULT_NEXT_PATH = '/app'

/** Same-origin path after sign-in. Rejects `https://…`, `//evil`, and `/\evil`. */
export function safeNextPath(raw: string | null | undefined, fallback = DEFAULT_NEXT_PATH): string {
  const value = (raw || '').trim()
  if (!value.startsWith('/') || value.startsWith('//') || value.startsWith('/\\') || value.includes('\\')) {
    return fallback
  }
  try {
    const url = new URL(value, SITE_ORIGIN)
    if (url.origin !== SITE_ORIGIN || url.username || url.password) return fallback
    const path = `${url.pathname}${url.search}${url.hash}`
    if (!path.startsWith('/') || path.startsWith('//')) return fallback
    return path
  } catch {
    return fallback
  }
}

/** Map a site path (`/login?next=/app`) onto the bundled HTML files. */
export function appHref(path: string): string {
  if (!isNativeApp()) return path
  let url: URL
  try {
    url = new URL(path, 'https://nodpilot.com')
  } catch {
    return './app.html'
  }
  const pathname = url.pathname.replace(/\/+$/, '') || '/'
  if (pathname === '/app' || pathname.startsWith('/app/')) {
    return `./app.html${url.search}${url.hash}`
  }
  const view = pathname === '/' ? '' : pathname.replace(/^\//, '')
  const query = new URLSearchParams(url.search)
  if (view) query.set('view', view)
  const qs = query.toString()
  return `./index.html${qs ? `?${qs}` : ''}${url.hash}`
}

export function nativeGo(path: string, replace = false): void {
  const href = appHref(safeNextPath(path))
  if (replace) location.replace(href)
  else location.assign(href)
}

export function sitePathFromLocation(): string {
  const queryView = new URLSearchParams(location.search).get('view')
  if (queryView) {
    const clean = queryView.replace(/^\/+/, '')
    return clean ? `/${clean}` : '/'
  }
  const path = location.pathname.replace(/\/+$/, '') || '/'
  if (path.endsWith('/index.html') || path.endsWith('/app.html')) return '/'
  return path
}

export function tokenFromAppUrl(url: string): string {
  try {
    const parsed = new URL(url)
    const scheme = parsed.protocol.replace(/:$/, '')
    if (scheme !== NATIVE_AUTH_SCHEME) return ''
    const host = (parsed.hostname || parsed.host || '').replace(/\/+$/, '')
    const path = parsed.pathname.replace(/^\/+/, '')
    if (host !== 'auth' && path !== 'auth') return ''
    return parsed.searchParams.get('token') || ''
  } catch {
    return ''
  }
}

const NATIVE_RETURN_KEY = 'nod_native_return'

export function rememberNativeReturn(): void {
  try {
    if (new URLSearchParams(location.search).get('native_return') === '1') {
      sessionStorage.setItem(NATIVE_RETURN_KEY, '1')
    }
  } catch {
    /* private mode */
  }
}

export function wantsNativeReturn(): boolean {
  rememberNativeReturn()
  try {
    if (new URLSearchParams(location.search).get('native_return') === '1') return true
    return sessionStorage.getItem(NATIVE_RETURN_KEY) === '1'
  } catch {
    return false
  }
}

const NATIVE_RETURN_FALLBACK_ID = 'nod-native-return-fallback'

/** Plan from the live page: intent flag plus the token already on this device. */
export function nativeReturnPlan(token: string): NativeReturnPlan {
  return planNativeReturn({ token, wantsNativeReturn: wantsNativeReturn() })
}

/** Paint the custom-scheme fallback. It must exist before any navigation: if iOS keeps
 *  the sheet open, this link is the only way back into the app. Idempotent. */
export function paintNativeReturnFallback(href: string): void {
  if (!href || typeof document === 'undefined' || !document.body) return
  const existing = document.getElementById(NATIVE_RETURN_FALLBACK_ID)
  if (existing) {
    if (existing.tagName === 'A') (existing as HTMLAnchorElement).href = href
    return
  }
  const link = document.createElement('a')
  link.id = NATIVE_RETURN_FALLBACK_ID
  link.href = href
  link.textContent = 'Back to the app'
  link.style.cssText = [
    'position:fixed',
    'left:50%',
    'bottom:28px',
    'transform:translateX(-50%)',
    'z-index:2147483000',
    'padding:14px 22px',
    'border-radius:999px',
    'background:#00d2ff',
    'color:#080b10',
    'font:600 16px/1.2 system-ui,-apple-system,sans-serif',
    'text-decoration:none',
    'box-shadow:0 8px 24px rgba(0,0,0,0.45)',
  ].join(';')
  document.body.appendChild(link)
}

/** Arm the path-scoped cookie, then follow the same-origin HTTPS hop. The token travels
 *  in that cookie only — never in this URL — so no request line can leak it. */
async function startNativeReturnHop(): Promise<void> {
  try {
    const res = await fetch(apiUrl(nativeReturnHopPath()), {
      method: 'POST',
      credentials: 'include',
      headers: { Accept: 'application/json' },
    })
    if (!res.ok) return
  } catch {
    /* keep the painted fallback instead of hopping without a cookie */
    return
  }
  try {
    // Only a successful arm burns the intent: a reload can retry a blocked one.
    sessionStorage.removeItem(NATIVE_RETURN_KEY)
  } catch {
    /* private mode */
  }
  location.replace(nativeReturnHopPath())
}

/** Paint the fallback, then start the automatic HTTPS hop. */
export function startNativeReturn(plan: NativeReturnPlan): void {
  if (!plan.showFallback) return
  paintNativeReturnFallback(plan.href)
  void startNativeReturnHop()
}

export function maybeReturnToNativeApp(token: string): boolean {
  const plan = nativeReturnPlan(token)
  if (!plan.autoReturn) return false
  startNativeReturn(plan)
  return true
}

function onNativeLinkClick(event: MouseEvent): void {
  const target = event.target
  if (!(target instanceof Element)) return
  const anchor = target.closest('a')
  if (!anchor) return
  const href = anchor.getAttribute('href')
  if (!href || href.startsWith('#') || href.startsWith('mailto:') || href.startsWith('tel:')) return
  if (/^https?:\/\//i.test(href) || href.startsWith('//')) return
  event.preventDefault()
  nativeGo(href)
}

async function listenForAuthReturn(): Promise<void> {
  const { App } = await import('@capacitor/app')
  const apply = async (url: string) => {
    const token = tokenFromAppUrl(url)
    if (!token) return
    const { setToken } = await import('./auth')
    setToken(token)
    try {
      const { Browser } = await import('@capacitor/browser')
      await Browser.close()
    } catch {
      /* browser sheet may already be gone */
    }
    nativeGo('/app', true)
  }
  App.addListener('appUrlOpen', ({ url }) => apply(url))
  const launch = await App.getLaunchUrl()
  if (launch?.url) apply(launch.url)
}

export function installNativeShell(): void {
  if (!isNativeApp()) return
  document.documentElement.classList.add('nod-native', 'nod-phone')
  document.addEventListener('click', onNativeLinkClick)
  void listenForAuthReturn()
  void import('./keyboardInset').then(({ installKeyboardInset }) => {
    installKeyboardInset()
  })
  void import('@capacitor/status-bar').then(({ StatusBar, Style }) => {
    void StatusBar.setStyle({ style: Style.Dark })
  }).catch(() => undefined)
  void import('@capacitor/keyboard').then(async ({ Keyboard, KeyboardResize }) => {
    await Keyboard.setAccessoryBarVisible({ isVisible: false })
    await Keyboard.setScroll({ isDisabled: true })
    await Keyboard.setResizeMode({ mode: KeyboardResize.Native })
  }).catch(() => undefined)
}
