/** Native return over HTTPS.
 *
 *  `ASWebAuthenticationSession` often misses a script `location.replace('nodpilot://…')`
 *  that runs after an async Clerk exchange. The page therefore follows a same-origin
 *  HTTPS hop that the server answers with `302 Location: nodpilot://auth?token=…`.
 *
 *  Cloud Run logs every request URL, so the token never appears in the hop's path or
 *  query: the arm POST stores it in a 60-second, path-scoped httpOnly cookie and the
 *  302 GET reads it back. Only the final custom-scheme `Location` header carries it.
 *
 *  This module is pure (no DOM, no network) so the boot plan stays unit-testable.
 */

/** Same-origin HTTPS hop. No query string, no token — see the module comment. */
export const NATIVE_RETURN_ENDPOINT = '/api/auth/native-return'

/** The app contract, unchanged: `nodpilot://auth?token=<jwt>` is the final callback. */
const NATIVE_RETURN_SCHEME = 'nodpilot'

/** The automatic hop target: same-origin, no search, no token in the path. */
export function nativeReturnHopPath(): string {
  return NATIVE_RETURN_ENDPOINT
}

/** The custom-scheme fallback link the user can always tap. Empty token → no link. */
export function nativeReturnHref(token: string): string {
  const value = (token || '').trim()
  if (!value) return ''
  return `${NATIVE_RETURN_SCHEME}://auth?token=${encodeURIComponent(value)}`
}

export type NativeReturnPlan = {
  /** A visible "Back to the app" link must be in the document. */
  showFallback: boolean
  /** The custom-scheme link target; only this URL may carry the token. */
  href: string
  /** Start the same-origin HTTPS hop as soon as the fallback is on screen. */
  autoReturn: boolean
}

/** Deliberately independent of `/api/me`: the already-signed-in fast path must still
 *  paint the fallback, otherwise a blocked script redirect leaves a blank sheet. */
export function planNativeReturn(input: { token: string; wantsNativeReturn: boolean }): NativeReturnPlan {
  const href = input.wantsNativeReturn ? nativeReturnHref(input.token) : ''
  if (!href) return { showFallback: false, href: '', autoReturn: false }
  return { showFallback: true, href, autoReturn: true }
}
