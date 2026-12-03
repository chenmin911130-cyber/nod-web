import { NATIVE_AUTH_SCHEME, maybeReturnToNativeApp } from './native'
import {
  NATIVE_RETURN_ENDPOINT,
  nativeReturnHref,
  nativeReturnHopPath,
  planNativeReturn,
} from './nativeReturn'

function eq<T>(got: T, want: T, label: string) {
  if (got !== want) throw new Error(`${label}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`)
}

async function flush() {
  for (let i = 0; i < 50; i++) await Promise.resolve()
}

type FakeAnchor = {
  id: string
  tagName: string
  href: string
  textContent: string
  style: { cssText: string }
}

function fakeDocument() {
  const nodes: FakeAnchor[] = []
  return {
    nodes,
    body: {
      appendChild(node: FakeAnchor) {
        nodes.push(node)
      },
    },
    getElementById(id: string) {
      return nodes.find((node) => node.id === id) ?? null
    },
    createElement(tag: string): FakeAnchor {
      return { id: '', tagName: tag.toUpperCase(), href: '', textContent: '', style: { cssText: '' } }
    },
  }
}

// Acceptance 1: the fallback link is the unchanged app contract.
eq(nativeReturnHref('tok-1'), 'nodpilot://auth?token=tok-1', 'fallback uses the nodpilot:// auth contract')
eq(NATIVE_AUTH_SCHEME, 'nodpilot', 'fallback scheme is the one tokenFromAppUrl parses')
eq(nativeReturnHref('a b&c=d'), 'nodpilot://auth?token=a%20b%26c%3Dd', 'token is URL encoded')
eq(nativeReturnHref(''), '', 'no token means no fallback link')
eq(nativeReturnHref('   '), '', 'a blank token is no token')

// Acceptance 4: the automatic hop is same-origin HTTPS with no token in the URL.
eq(NATIVE_RETURN_ENDPOINT, '/api/auth/native-return', 'hop lives on our own origin')
eq(nativeReturnHopPath(), '/api/auth/native-return', 'hop path has no query string')
eq(nativeReturnHopPath().includes('?'), false, 'hop path carries no query')
eq(nativeReturnHopPath().includes('token'), false, 'hop path never carries the token')
eq(nativeReturnHopPath().includes('nodpilot://'), false, 'the script hop is never the custom scheme')

// Acceptance 2: intent + token always plans a painted fallback and an auto hop.
const intent = { token: 'tok-1', wantsNativeReturn: true }
eq(planNativeReturn(intent).showFallback, true, 'intent + token shows the fallback')
eq(planNativeReturn(intent).href, 'nodpilot://auth?token=tok-1', 'planned href is the custom scheme')
eq(planNativeReturn(intent).autoReturn, true, 'intent + token starts the automatic hop')

// The already-signed-in fast path must not be skipped: the plan takes no `me`.
const signedInBoot = { me: { id: 'u1', email: 'a@b.c' }, ...intent }
eq(planNativeReturn(signedInBoot).showFallback, true, 'an existing /api/me still paints the fallback')
eq(planNativeReturn(signedInBoot).autoReturn, true, 'an existing /api/me still starts the hop')

// Acceptance 3: no intent or no token means no fallback and no automatic hop.
const noIntent = planNativeReturn({ token: 'tok-1', wantsNativeReturn: false })
eq(noIntent.showFallback, false, 'no intent does not show the fallback')
eq(noIntent.href, '', 'no intent has no href')
eq(noIntent.autoReturn, false, 'no intent does not auto-return')
const noToken = planNativeReturn({ token: '', wantsNativeReturn: true })
eq(noToken.showFallback, false, 'no token does not show the fallback')
eq(noToken.href, '', 'no token has no href')
eq(noToken.autoReturn, false, 'no token does not auto-return')

// Acceptance 4 (end to end of the helper): the fallback paints first, then the
// automatic navigation is the same-origin HTTPS endpoint — never nodpilot://.
{
  const globals = globalThis as unknown as Record<string, unknown>
  const saved = { location: globals.location, fetch: globals.fetch, document: globals.document }
  const hops: string[] = []
  const posts: Array<{ url: string; method: string }> = []
  const doc = fakeDocument()
  globals.location = {
    search: '?native_return=1',
    pathname: '/login',
    protocol: 'https:',
    host: 'nodpilot.com',
    replace(url: string) {
      hops.push(url)
    },
  }
  globals.fetch = async (input: string, init?: { method?: string }) => {
    posts.push({ url: String(input), method: String(init?.method || 'GET') })
    return { ok: true, status: 200 }
  }
  globals.document = doc

  eq(maybeReturnToNativeApp('tok-1'), true, 'intent + token takes over the page')
  eq(doc.nodes.length, 1, 'the fallback link is in the document before anything async')
  eq(doc.nodes[0].id, 'nod-native-return-fallback', 'fallback link has a stable id')
  eq(doc.nodes[0].href, 'nodpilot://auth?token=tok-1', 'fallback link keeps the custom-scheme token')
  eq(doc.nodes[0].textContent, 'Back to the app', 'fallback link is labelled for the user')
  eq(hops.length, 0, 'nothing navigates before the arm POST answers')

  await flush()
  eq(posts.length, 1, 'exactly one arm POST')
  eq(posts[0].url, nativeReturnHopPath(), 'arm POST is the same-origin endpoint with no query')
  eq(posts[0].method, 'POST', 'arm request must POST')
  eq(hops.length, 1, 'exactly one automatic navigation')
  eq(hops[0], nativeReturnHopPath(), 'automatic hop is the same-origin endpoint')
  eq(hops[0].includes('token'), false, 'no token in the automatic hop URL')
  eq(hops[0].startsWith('nodpilot://'), false, 'the script never navigates to the custom scheme')

  globals.location = saved.location
  globals.fetch = saved.fetch
  globals.document = saved.document
}

// A blocked or failed arm keeps the user on the painted fallback instead of
// bouncing them through a hop that cannot carry the token.
{
  const globals = globalThis as unknown as Record<string, unknown>
  const saved = { location: globals.location, fetch: globals.fetch, document: globals.document }
  const hops: string[] = []
  globals.location = {
    search: '?native_return=1',
    pathname: '/login',
    protocol: 'https:',
    host: 'nodpilot.com',
    replace(url: string) {
      hops.push(url)
    },
  }
  globals.fetch = async () => {
    throw new Error('offline')
  }
  globals.document = fakeDocument()

  eq(maybeReturnToNativeApp('tok-2'), true, 'a failed arm still leaves the fallback on screen')
  await flush()
  eq(hops.length, 0, 'no hop when the cookie could not be armed')

  globals.location = saved.location
  globals.fetch = saved.fetch
  globals.document = saved.document
}

// No native-return intent means the page boots normally.
{
  const globals = globalThis as unknown as Record<string, unknown>
  const saved = { location: globals.location, fetch: globals.fetch, document: globals.document }
  const hops: string[] = []
  const posts: string[] = []
  const doc = fakeDocument()
  globals.location = {
    search: '',
    pathname: '/login',
    protocol: 'https:',
    host: 'nodpilot.com',
    replace(url: string) {
      hops.push(url)
    },
  }
  globals.fetch = async (input: string) => {
    posts.push(String(input))
    return { ok: true, status: 200 }
  }
  globals.document = doc

  eq(maybeReturnToNativeApp('tok-3'), false, 'no intent does not take over the page')
  await flush()
  eq(posts.length, 0, 'no arm POST without intent')
  eq(hops.length, 0, 'no navigation without intent')
  eq(doc.nodes.length, 0, 'no fallback link without intent')

  globals.location = saved.location
  globals.fetch = saved.fetch
  globals.document = saved.document
}

console.log('nativeReturn.test.ts: ok')
