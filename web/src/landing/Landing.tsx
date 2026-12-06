import { useEffect } from 'react'
import { applySeo } from '../site/track'
import { SITE_ORIGIN, siteUrl } from '../siteOrigin'
import NodMark, { NodWordmark } from '../site/NodMark'
import type { Locale } from './copy'
import '../site/Site.css'

const LANDING_COPY = {
  en: {
    htmlLang: 'en',
    title: 'NodPilot — AI Meeting Notes for iPhone & Apple Watch',
    description:
      'Live on-device bilingual captions, Apple Watch recording, and instant AI meeting reports. Recordings stay on your iPhone and are never uploaded. 120 free minutes daily. Requires iOS 26 or later.',
    eyebrow: 'iPhone & Apple Watch · iOS 26+',
    headlinePrefix: 'Meetings into reports, right on your ',
    headlineAccent: 'iPhone',
    headlineSuffix: '.',
    headlineBreak: false,
    lead: 'Live on-device bilingual captions and independent Apple Watch recording. Audio stays strictly on your iPhone, turning into structured reports the moment you stop.',
    ctaPrimary: 'Coming Soon on App Store',
    ctaSecondary: 'Explore Features',
    trust1: 'Audio stays on-device, never uploaded',
    trust2: '120 free minutes every day',
    phoneRec: 'Recording',
    phoneCC: 'CC Bilingual',
    phoneLocal: '● On-device transcription',
    reportHead: '✦ AI Meeting Report · Live',
    reportCount: '3 items',
    tagDecision: 'Decision',
    tagTodo: 'Action',
    reportItem1: 'Q3 launch window locked for this Friday',
    reportItem2: 'Complete Watch offline sync check & share report',
    tabMeeting: 'Meeting',
    tabHistory: 'Reports',
    watchState: 'Live',
    watchSync: '✓ Auto-syncs to iPhone',
    featKicker: 'DESIGNED FOR REAL MEETINGS',
    featTitle: 'Stay present in the conversation. NodPilot handles the rest.',
    features: [
      {
        tone: 'ok',
        title: 'On-Device Bilingual Live Captions',
        desc: 'Real-time English, Chinese, and bilingual transcription powered by iOS 26. Your recordings stay on your iPhone and are never uploaded.',
      },
      {
        tone: 'rec',
        title: 'Independent Apple Watch Recording',
        desc: 'Raise your wrist to record even when your phone is away. Recordings automatically sync back to iPhone to generate your report.',
      },
      {
        tone: 'gold',
        title: 'Instant Structured Meeting Reports',
        desc: 'Get summaries, key decisions, action items, and highlights right when recording ends — plus live AI Q&A during the meeting.',
      },
    ],
    quotaLabel: 'DAILY FREE QUOTA',
    quotaTitle: '120 free minutes every day',
    quotaDesc:
      'Resets automatically at your local midnight. Open NodPilot on iPhone or Apple Watch and start recording right away.',
    appOnlyLabel: 'NATIVE IOS & WATCHOS APP',
    appOnlyTitle: 'Sign in & manage your account in the app',
    appOnlyDesc:
      'NodPilot is available exclusively as an iPhone and Apple Watch app (web sign-in and workspace are closed). Use the iPhone app to sign in and manage your account.',
    switchLabel: '中文',
    switchHref: '/zh',
    support: 'Support',
    privacy: 'Privacy',
    terms: 'Terms',
  },
  zh: {
    htmlLang: 'zh-Hans',
    title: 'NodPilot — iPhone 与 Apple Watch AI 会议纪要与实时字幕',
    description:
      '本机中英实时字幕、Apple Watch 抬腕录音、停止即出 AI 会议报告。录音只保存在你的 iPhone 上，不会上传。每天免费 120 分钟。需要 iOS 26 或更高版本。',
    eyebrow: 'iPhone & Apple Watch · iOS 26+',
    headlinePrefix: '开完会，',
    headlineLine2Prefix: '报告已经在你的 ',
    headlineAccent: 'iPhone',
    headlineSuffix: ' 上写好。',
    headlineBreak: true,
    lead: 'iOS 26 本机实时中英双语字幕，搭配 Apple Watch 抬腕独立录音。录音只留在你的 iPhone 上，停录即出结构化会议纪要。',
    ctaPrimary: '在 App Store 下载（即将上线）',
    ctaSecondary: '查看核心能力',
    trust1: '录音仅存本机，永不上传',
    trust2: '每天免费 120 分钟',
    phoneRec: '录音中',
    phoneCC: 'CC 中英双语',
    phoneLocal: '● 本机实时转写',
    reportHead: '✦ AI 会议纪要 · 实时提炼',
    reportCount: '3 项',
    tagDecision: '决定',
    tagTodo: '待办',
    reportItem1: 'Q3 正式发布时间锁定为本周五',
    reportItem2: '完成 Watch 离线同步回归并输出最终报告',
    tabMeeting: '会议',
    tabHistory: '纪要',
    watchState: '听着',
    watchSync: '✓ 靠近 iPhone 自动同步',
    featKicker: 'DESIGNED FOR REAL MEETINGS',
    featTitle: '专注对话本身，剩下的交给 NodPilot',
    features: [
      {
        tone: 'ok',
        title: 'iOS 26 本机实时双语字幕',
        desc: '支持中文、英文与中英双语实时转写。所有录音文件只保存在你的 iPhone 本地，绝不上传音频到云端。',
      },
      {
        tone: 'rec',
        title: 'Apple Watch 抬腕独立录音',
        desc: '手机不在手边也能抬腕直接开录，稳定记录整场对话。回到 iPhone 附近自动静默同步并触发报告生成。',
      },
      {
        tone: 'gold',
        title: '停录即出结构化会议纪要',
        desc: '自动提炼核心总结、关键决定、待办与要点，也支持在会议进行中随时发起实时 AI 分析与问答。',
      },
    ],
    quotaLabel: 'DAILY FREE QUOTA',
    quotaTitle: '每位用户每天免费 120 分钟',
    quotaDesc: '按你所在的本地午夜时间自动重置，无需复杂配置，打开 iPhone 或 Apple Watch 即可开始记录。',
    appOnlyLabel: 'NATIVE IOS & WATCHOS APP',
    appOnlyTitle: '账号与工作区均在 App 内完成',
    appOnlyDesc:
      'NodPilot 现仅通过 iPhone 与 Apple Watch 原生客户端提供服务（网页端登录与工作区已关闭），请直接在 iPhone App 内登录和管理账户。',
    switchLabel: 'English',
    switchHref: '/',
    support: '技术支持',
    privacy: '隐私政策',
    terms: '服务条款',
  },
} as const

function FeatureGlyph({ tone }: { tone: 'ok' | 'rec' | 'gold' }) {
  if (tone === 'ok') {
    return (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
        <path d="m9 12 2 2 4-4" />
      </svg>
    )
  }
  if (tone === 'rec') {
    return (
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="6" y="6" width="12" height="12" rx="3" />
        <path d="M9 6V3h6v3" />
        <path d="M9 18v3h6v-3" />
      </svg>
    )
  }
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3l1.9 5.8L20 10.7l-5.1 3.7 1.9 5.9L12 16.8l-4.8 3.5 1.9-5.9L4 10.7l6.1-1.9L12 3z" />
    </svg>
  )
}

export default function Landing({ locale = 'en' }: { locale?: Locale; clerkEnabled?: boolean }) {
  const t = LANDING_COPY[locale]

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
    <div className="nod-site-page nod-landing-v2">
      <header className="site-header">
        <div className="shell header-inner">
          <a className="brand" href={locale === 'zh' ? '/zh' : '/'} aria-label="NodPilot">
            <NodMark size={34} />
            <NodWordmark size={21} />
          </a>
          <nav className="header-actions" aria-label="Primary">
            <a className="lang-pill" href={t.switchHref}>
              {t.switchLabel}
            </a>
            <a className="hide-xs" href="/support">
              {t.support}
            </a>
            <a href="/privacy">{t.privacy}</a>
          </nav>
        </div>
      </header>

      <main className="shell nod-main">
        <section className="nod-hero">
          <div className="nod-hero-grid">
            <div className="nod-hero-copy">
              <div className="nod-eyebrow-pill">
                <span className="nod-live-dot" aria-hidden="true" />
                <span>{t.eyebrow}</span>
              </div>

              <h1>
                {t.headlineBreak ? (
                  <>
                    {t.headlinePrefix}
                    <br />
                    {'headlineLine2Prefix' in t ? t.headlineLine2Prefix : ''}
                    <span className="nod-gold-accent">{t.headlineAccent}</span>
                    {t.headlineSuffix}
                  </>
                ) : (
                  <>
                    {t.headlinePrefix}
                    <span className="nod-gold-accent">{t.headlineAccent}</span>
                    {t.headlineSuffix}
                  </>
                )}
              </h1>

              <p className="nod-hero-lead">{t.lead}</p>

              <div className="nod-cta-row">
                <a className="nod-btn-gold" href="#quota">
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
                    <path d="M18.71 19.5c-.83 1.24-1.71 2.45-3.05 2.47-1.34.03-1.77-.79-3.29-.79-1.53 0-2 .77-3.27.82-1.31.05-2.3-1.32-3.14-2.53C4.25 17 2.94 12.45 4.7 9.39c.87-1.52 2.43-2.48 4.12-2.51 1.28-.02 2.5.87 3.29.87.78 0 2.26-1.07 3.81-.91.65.03 2.47.26 3.64 1.98-.09.06-2.17 1.28-2.15 3.81.03 3.02 2.65 4.03 2.68 4.04-.03.07-.42 1.44-1.38 2.83M15.97 6.33c.67-.81 1.12-1.94 1-3.08-.97.04-2.14.65-2.83 1.46-.62.71-1.16 1.87-1.01 2.98 1.08.08 2.18-.55 2.84-1.36z" />
                  </svg>
                  <span>{t.ctaPrimary}</span>
                </a>
                <a className="nod-btn-subtle" href="#features">
                  {t.ctaSecondary}
                </a>
              </div>

              <div className="nod-trust-strip">
                <span className="nod-trust-item ok">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
                    <path d="m9 12 2 2 4-4" />
                  </svg>
                  <span>{t.trust1}</span>
                </span>
                <span className="nod-trust-item">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <circle cx="12" cy="12" r="10" />
                    <polyline points="12 6 12 12 16 14" />
                  </svg>
                  <span>{t.trust2}</span>
                </span>
              </div>
            </div>

            <div className="nod-stage" aria-label="NodPilot iPhone and Apple Watch preview">
              <div className="nod-stage-glow" aria-hidden="true" />

              <div className="nod-iphone-frame">
                <div className="nod-iphone-screen">
                  <div className="nod-iphone-statusbar">
                    <span>9:41</span>
                    <div className="nod-dynamic-island" aria-hidden="true">
                      <span className="nod-di-dot" />
                      <span className="nod-di-wave">
                        <span style={{ height: 6 }} />
                        <span style={{ height: 11 }} />
                        <span style={{ height: 8 }} />
                        <span style={{ height: 12 }} />
                        <span style={{ height: 6 }} />
                      </span>
                    </div>
                    <span>5G</span>
                  </div>

                  <div className="nod-app-topbar">
                    <span className="nod-app-status-chip">
                      <span className="nod-live-dot" aria-hidden="true" />
                      <span>{t.phoneRec}</span>
                      <span className="nod-app-timer">23:50</span>
                    </span>
                    <span className="nod-cc-pill">{t.phoneCC}</span>
                  </div>

                  <div className="nod-mini-waveform" aria-hidden="true">
                    {[10, 18, 26, 14, 30, 22, 34, 16, 28, 20, 12, 24, 18, 10].map((h, i) => (
                      <span key={i} style={{ height: h }} />
                    ))}
                  </div>

                  <div className="nod-caption-card">
                    <div className="nod-caption-meta">
                      <span>00:23:44</span>
                      <span className="nod-local-tag">{t.phoneLocal}</span>
                    </div>
                    <p className="nod-caption-en">
                      “Let&apos;s lock the Q3 launch for Friday and keep all meeting audio strictly on-device.”
                    </p>
                    <p className="nod-caption-zh">“我们把 Q3 发布定在周五，所有会议录音严格保留在本机。”</p>
                  </div>

                  <div className="nod-report-card">
                    <div className="nod-report-head">
                      <span>{t.reportHead}</span>
                      <span>{t.reportCount}</span>
                    </div>
                    <div className="nod-report-row">
                      <span className="nod-report-tag">{t.tagDecision}</span>
                      <span>{t.reportItem1}</span>
                    </div>
                    <div className="nod-report-row">
                      <span className="nod-report-tag ok">{t.tagTodo}</span>
                      <span>{t.reportItem2}</span>
                    </div>
                  </div>

                  <div className="nod-iphone-dock" aria-hidden="true">
                    <div className="nod-dock-item active">
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
                        <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                      </svg>
                      <span>{t.tabMeeting}</span>
                    </div>
                    <div className="nod-rec-stop-btn">
                      <i />
                    </div>
                    <div className="nod-dock-item">
                      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                        <polyline points="14 2 14 8 20 8" />
                      </svg>
                      <span>{t.tabHistory}</span>
                    </div>
                  </div>
                </div>
              </div>

              <div className="nod-watch-card" aria-label="Apple Watch independent recording">
                <div className="nod-watch-crown" aria-hidden="true" />
                <div className="nod-watch-screen">
                  <div className="nod-watch-top">
                    <span className="nod-watch-rec">
                      <span className="nod-live-dot small" aria-hidden="true" />
                      <span>{t.watchState}</span>
                    </span>
                    <span>09:41</span>
                  </div>
                  <div className="nod-watch-time">23:50</div>
                  <div className="nod-watch-wave" aria-hidden="true">
                    {[7, 13, 18, 13, 7].map((h, i) => (
                      <span key={i} style={{ height: h }} />
                    ))}
                  </div>
                  <div className="nod-watch-controls" aria-hidden="true">
                    <div className="nod-watch-btn pause">
                      <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor">
                        <rect x="6" y="4" width="4" height="16" rx="1" />
                        <rect x="14" y="4" width="4" height="16" rx="1" />
                      </svg>
                    </div>
                    <div className="nod-watch-btn stop">
                      <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor">
                        <rect x="4" y="4" width="16" height="16" rx="3" />
                      </svg>
                    </div>
                  </div>
                  <div className="nod-watch-sync">{t.watchSync}</div>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section id="features" className="nod-section">
          <div className="nod-section-head">
            <div>
              <div className="nod-section-kicker">{t.featKicker}</div>
              <h2>{t.featTitle}</h2>
            </div>
          </div>

          <div className="nod-feature-grid">
            {t.features.map((item) => (
              <article className="nod-feature-card" key={item.title}>
                <div className={`nod-feature-icon ${item.tone}`}>
                  <FeatureGlyph tone={item.tone} />
                </div>
                <h3>{item.title}</h3>
                <p>{item.desc}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="quota" className="nod-section nod-section-tight">
          <div className="nod-info-band">
            <div>
              <div className="nod-info-label">{t.quotaLabel}</div>
              <h3 className="nod-info-title">{t.quotaTitle}</h3>
              <p className="nod-info-desc">{t.quotaDesc}</p>
            </div>
            <div className="nod-info-divider" aria-hidden="true" />
            <div>
              <div className="nod-info-label">{t.appOnlyLabel}</div>
              <h3 className="nod-info-title">{t.appOnlyTitle}</h3>
              <p className="nod-info-desc">{t.appOnlyDesc}</p>
            </div>
          </div>
        </section>
      </main>

      <footer className="shell nod-footer">
        <div className="nod-footer-brand">
          <img src="/app-icon.png" alt="" width={22} height={22} />
          <span>© 2026 NodPilot</span>
        </div>
        <div className="nod-footer-links">
          <a href="/privacy">{t.privacy}</a>
          <a href="/support">{t.support}</a>
          <a href="/terms">{t.terms}</a>
          <a href="mailto:hello@nodpilot.com">hello@nodpilot.com</a>
        </div>
      </footer>
    </div>
  )
}
