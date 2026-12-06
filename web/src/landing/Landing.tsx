import { useEffect } from 'react'
import { applySeo } from '../site/track'
import { SITE_ORIGIN, siteUrl } from '../siteOrigin'
import NodMark from '../site/NodMark'
import type { Locale } from './copy'
import '../site/Site.css'

const APP_ONLY_COPY = {
  en: {
    htmlLang: 'en',
    title: 'NodPilot — AI Meeting Notes for iPhone & Apple Watch',
    description:
      'Live on-device captions, Apple Watch recording, and instant AI meeting reports. Recordings stay on your iPhone and are never uploaded. Requires iOS 26 or later.',
    eyebrow: 'IPHONE & APPLE WATCH · IOS 26+',
    headline: 'Meetings into reports, right on your iPhone.',
    lead: 'NodPilot is available exclusively as an iPhone and Apple Watch app. Sign in, record with on-device live captions, and generate structured meeting reports directly inside the app.',
    bullets: [
      'On-device live captions in English, Chinese, and bilingual mode (iOS 26+)',
      'Apple Watch independent recording with automatic iPhone sync',
      'Instant AI meeting summaries, decisions, action items, and live Q&A',
      'Recordings stay on your iPhone and are never uploaded — 90 free minutes daily',
    ],
    switchLabel: '中文',
    switchHref: '/zh',
    support: 'Support',
    privacy: 'Privacy',
    terms: 'Terms',
    footerNote: 'Web sign-in and workspace are closed. Use the NodPilot iPhone app to sign in and manage your account.',
  },
  zh: {
    htmlLang: 'zh-Hans',
    title: 'NodPilot — iPhone 与 Apple Watch AI 会议纪要与实时字幕',
    description:
      '本机中英实时字幕、Apple Watch 抬腕录音、停止即出 AI 会议报告。录音只保存在你的 iPhone 上，不会上传。需要 iOS 26 或更高版本。',
    eyebrow: 'IPHONE & APPLE WATCH · IOS 26+',
    headline: '开完会，报告已经在你的 iPhone 上写好。',
    lead: 'NodPilot 现仅通过 iPhone 与 Apple Watch 客户端提供服务。账号注册、登录、实时字幕录音与 AI 会议报告均在 App 内完成。',
    bullets: [
      'iOS 26 本机实时转写与中英双语字幕，录音只保存在你的 iPhone 上，不会上传',
      'Apple Watch 独立抬腕录音，回到手机附近自动同步并生成报告',
      '停止录音即出结构化会议纪要（总结、决定、待办与要点），支持会中实时 AI 分析',
      '每位用户每天免费 90 分钟，按本地午夜重置',
    ],
    switchLabel: 'English',
    switchHref: '/',
    support: '技术支持',
    privacy: '隐私政策',
    terms: '服务条款',
    footerNote: '网页端登录与工作区已关闭，请直接在 NodPilot iPhone App 内登录和管理账户。',
  },
} as const

export default function Landing({ locale = 'en' }: { locale?: Locale; clerkEnabled?: boolean }) {
  const t = APP_ONLY_COPY[locale]

  useEffect(() => {
    applySeo({
      title: t.title,
      description: t.description,
      ogTitle: t.title,
      url: siteUrl(locale === 'zh' ? '/zh' : '/'),
      lang: t.htmlLang,
      image: `${SITE_ORIGIN}/og.png`,
      robots: 'index,follow',
    })
  }, [locale, t.description, t.htmlLang, t.title])

  return (
    <div className="nod-site-page">
      <header className="site-header">
        <div className="shell header-inner">
          <a className="brand" href={locale === 'zh' ? '/zh' : '/'}>
            <NodMark />
            NodPilot
          </a>
          <nav className="header-actions">
            <a href={t.switchHref}>{t.switchLabel}</a>
            <a href="/support">{t.support}</a>
            <a href="/privacy">{t.privacy}</a>
          </nav>
        </div>
      </header>
      <main className="site-wrap">
        <section className="site-card">
          <div className="eyebrow">{t.eyebrow}</div>
          <h1>{t.headline}</h1>
          <p>{t.lead}</p>
          <ul>
            {t.bullets.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
          <p style={{ marginTop: '1.5rem', fontSize: '0.9rem', color: '#7d98b2' }}>{t.footerNote}</p>
        </section>
      </main>
      <footer className="shell site-footer">
        <a href="/privacy">{t.privacy}</a> · <a href="/support">{t.support}</a> · <a href="/terms">{t.terms}</a> ·{' '}
        <a href="mailto:hello@nodpilot.com">hello@nodpilot.com</a>
      </footer>
    </div>
  )
}
