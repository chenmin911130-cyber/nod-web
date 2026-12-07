import { useEffect, useRef, type ReactNode } from 'react'
import { applySeo, track } from './track'
import './Site.css'
import { PRODUCT_NAME } from '../brand'
import { CONSENT_LEAD, CONSENT_USE, CONTACT_EMAIL, TERMS_SERVICE } from '../legalCopy'
import { PRIVACY_POLICY, SUPPORT } from './content'
import Markdown from './markdown'
import { SITE_ORIGIN, siteUrl } from '../siteOrigin'
import NodMark, { NodWordmark } from './NodMark'

/** Bilingual copy is split by `## English` / `## 中文` headings; give them anchors. */
const SECTION_ANCHORS: Record<string, string> = {
  english: 'section-en',
  '中文': 'section-zh',
}

function Shell({
  title,
  path,
  description,
  eyebrow = 'LEGAL',
  contact,
  children,
}: {
  title: string
  path: string
  description: string
  eyebrow?: string
  contact?: string
  children: ReactNode
}) {
  const bodyRef = useRef<HTMLDivElement>(null)
  const bilingual = path === '/privacy' || path === '/support'

  useEffect(() => {
    applySeo({
      title: `${title} — ${PRODUCT_NAME}`,
      description,
      url: siteUrl(path),
      lang: 'en',
      image: `${SITE_ORIGIN}/og.png`,
      robots: 'index,follow',
    })
  }, [description, path, title])

  useEffect(() => {
    const headings = bodyRef.current?.querySelectorAll('h2')
    if (!headings) return
    headings.forEach((heading) => {
      const anchor = SECTION_ANCHORS[(heading.textContent ?? '').trim().toLowerCase()]
      if (anchor) heading.id = anchor
    })
  }, [path, title])

  return (
    <div className="nod-site-page">
      <header className="site-header">
        <div className="shell header-inner">
          <a className="brand" href="/" aria-label="NodPilot">
            <NodMark size={30} />
            <NodWordmark size={21} />
          </a>
          <nav className="header-actions" aria-label="Primary">
            <a href="/" className={path === '/' ? 'active' : undefined}>
              Home
            </a>
            <a href="/support" className={path === '/support' ? 'active' : undefined}>
              Support
            </a>
            <a href="/privacy" className={path === '/privacy' ? 'active' : undefined}>
              Privacy
            </a>
            <a className="lang-pill" href="/zh">
              中文
            </a>
          </nav>
        </div>
      </header>
      <div className="site-wrap">
        <div className="site-card legal-body">
          <div className="legal-head">
            <div className="nod-eyebrow-pill">
              <span className="nod-live-dot" aria-hidden="true" />
              <span>{eyebrow}</span>
            </div>
            <h1>{title}</h1>
            <p className="legal-lead">{description}</p>
            {bilingual ? (
              <div className="legal-lang-bar">
                <a className="legal-jump-pill" href="#section-en">
                  EN
                </a>
                <a className="legal-jump-pill" href="#section-zh">
                  中文
                </a>
                {contact ? (
                  <a className="legal-jump-pill legal-jump-pill-contact" href={`mailto:${contact}`}>
                    {contact}
                  </a>
                ) : null}
              </div>
            ) : null}
          </div>
          <div className="legal-sections" ref={bodyRef}>
            {children}
          </div>
        </div>
      </div>
      <footer className="shell nod-footer">
        <div className="nod-footer-brand">
          <NodMark size={22} />
          <NodWordmark size={16} />
        </div>
        <div className="nod-footer-links">
          <a href="/">Home</a>
          <a href="/support">Support</a>
          <a href="/privacy">Privacy</a>
          <a href="/terms">Terms</a>
        </div>
      </footer>
    </div>
  )
}

export function PrivacyPage() {
  useEffect(() => {
    track('open_privacy')
  }, [])
  return (
    <Shell
      title="Privacy Policy"
      path="/privacy"
      description="How the NodPilot app handles audio, text, and saved content."
    >
      <Markdown source={PRIVACY_POLICY} contactEmail={CONTACT_EMAIL} />
    </Shell>
  )
}

export function SupportPage() {
  return (
    <Shell
      title="Support"
      path="/support"
      description="Get help with NodPilot and read the answers to common questions."
      eyebrow="SUPPORT"
      contact={CONTACT_EMAIL}
    >
      <Markdown source={SUPPORT} contactEmail={CONTACT_EMAIL} />
    </Shell>
  )
}

export function TermsPage() {
  return (
    <Shell
      title="Terms of Service"
      path="/terms"
      description="Terms for using NodPilot during free public testing."
    >
      <p>Last updated: 5 September 2026.</p>
      <h2>The service</h2>
      <p>
        {TERMS_SERVICE}
      </p>
      <h2>Your responsibilities</h2>
      <ul>
        <li>You must have the right to record or transcribe the room you are in. Many places require consent from everyone present.</li>
        <li>
          AI Listening Assistant is for listening, notes, captions, and drafting a spoken answer in the room you are in. You are
          responsible for accuracy and for following the rules of that room.
        </li>
        <li>Do not use Nodpilot to break the law, harass people, or overload the service.</li>
      </ul>
      <h2>Access during testing</h2>
      <p>
        Nodpilot is currently free to use. There is no subscription checkout on the site and no paid plan for sale. We may still pause
        listening or generation if usage is unusually high. If we later offer paid plans, we will say so before you pay.
      </p>
      <h2>Limits</h2>
      <p>
        We may pause or stop a session when usage is unusually high or a global budget is reached. The service is provided as-is
        during early access, without a guaranteed uptime commitment.
      </p>
      <h2>Termination</h2>
      <p>You may delete your account at any time. We may suspend accounts that abuse quota or harm other users.</p>
      <h2>Contact</h2>
      <p>
        Questions about these terms: <a href="mailto:hello@nodpilot.com">hello@nodpilot.com</a>.
      </p>
    </Shell>
  )
}

export function ConsentPage() {
  return (
    <Shell
      title="Recording consent"
      path="/consent"
      description="What you confirm before NodPilot starts the microphone."
    >
      <p>{CONSENT_LEAD}</p>
      <h2>Before you start recording</h2>
      <ul>
        <li>This confirmation appears the first time you enable the microphone.</li>
        <li>Tell participants you are using a transcription tool, if the law or the room requires it.</li>
        <li>{CONSENT_USE}</li>
        <li>You can withdraw by signing out and deleting your account. That does not erase provider logs they already hold.</li>
      </ul>
      <p>
        Confirming the in-app prompt before the microphone turns on is your recorded consent for that processing.
      </p>
    </Shell>
  )
}
