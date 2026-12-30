import { useEffect, type ReactNode } from 'react'
import { applySeo, track } from './track'
import './Site.css'
import { PRODUCT_NAME } from '../brand'
import { CONSENT_LEAD, CONSENT_USE, CONTACT_EMAIL, TERMS_SERVICE } from '../legalCopy'
import { PRIVACY_POLICY, SUPPORT } from './content'
import Markdown from './markdown'
import { SITE_ORIGIN, siteUrl } from '../siteOrigin'
import NodMark, { NodWordmark } from './NodMark'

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

  return (
    <div className="nod-site-page">
      <header className="site-header">
        <div className="shell header-inner">
          <a className="brand" href="/" aria-label="NodPilot">
            <NodMark size={30} />
            <NodWordmark size={21} />
          </a>
          <nav className="header-actions" aria-label="Primary">
            <a href="/" className={path === "/" ? "active" : undefined}>Home</a>
            <a href="/support" className={path === "/support" ? "active" : undefined}>Support</a>
            <a href="/privacy" className={path === "/privacy" ? "active" : undefined}>Privacy</a>
          </nav>
        </div>
      </header>
      <div className="shell site-wrap">
        <div className="site-card legal-card">
          <div className="legal-head">
            <div className="nod-eyebrow-pill">
              <span className="dot" />
              <span>{eyebrow}</span>
            </div>
            <h1>{title}</h1>
            <p className="legal-lead">{description}</p>
            {contact ? (
              <div className="legal-lang-bar">
                <a className="legal-jump-pill legal-jump-pill-contact" href={`mailto:${contact}`}>
                  {contact}
                </a>
              </div>
            ) : null}
          </div>
          <div className="legal-sections">{children}</div>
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
    <Shell title="Privacy Policy" path="/privacy" description="How the NodPilot app handles audio, text, and saved content.">
      <Markdown source={PRIVACY_POLICY} contactEmail={CONTACT_EMAIL} />
    </Shell>
  )
}

export function SupportPage() {
  return (
    <Shell title="Support" path="/support" description="Get help with NodPilot and read the answers to common questions." eyebrow="SUPPORT" contact={CONTACT_EMAIL}>
      <Markdown source={SUPPORT} contactEmail={CONTACT_EMAIL} />
    </Shell>
  )
}

export function TermsPage() {
  return (
    <Shell title="Terms of Service" path="/terms" description="Terms for using NodPilot.">
      <section>
        <h2>Service</h2>
        <p>{TERMS_SERVICE}</p>
      </section>
      <section>
        <h2>Your responsibility</h2>
        <p>You are responsible for following the laws and meeting rules where you record or transcribe a conversation, including telling other people when notice or consent is required.</p>
      </section>
      <section>
        <h2>Accounts</h2>
        <p>Keep your sign-in details secure. Do not abuse the service, attempt to bypass rate limits, or use it to break the law.</p>
      </section>
      <section>
        <h2>Contact</h2>
        <p>Questions about these terms: <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>.</p>
      </section>
    </Shell>
  )
}

export function ConsentPage() {
  return (
    <Shell title="Recording & transcription notice" path="/consent" description="How microphone audio and transcripts are handled when you use NodPilot.">
      <section>
        <h2>What happens when you listen</h2>
        <p>{CONSENT_LEAD}</p>
      </section>
      <section>
        <h2>Notice to others</h2>
        <p>{CONSENT_USE}</p>
      </section>
    </Shell>
  )
}
