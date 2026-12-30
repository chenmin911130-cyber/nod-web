import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { CONTACT_EMAIL } from '../legalCopy'
import { SITE_ORIGIN, siteUrl } from '../siteOrigin'
import { applySeo } from '../site/track'
import { APP_STORE_URL, REPORT_PARTS, SITE_META } from './copy'
import './Landing.css'

const WAVE_HEIGHTS = [
  14, 26, 40, 30, 58, 82, 60, 38, 24, 46, 70, 92, 66, 42, 28, 50, 74, 56, 34, 20, 36, 54, 38, 22,
  12, 18, 10, 6,
]

const REPORT_LINES: readonly [number, number][] = [
  [22, 46],
  [42, 158],
  [60, 138],
  [78, 150],
  [96, 92],
]

function mixColor(a: [number, number, number], b: [number, number, number], t: number): [number, number, number] {
  return [
    Math.round(a[0] + (b[0] - a[0]) * t),
    Math.round(a[1] + (b[1] - a[1]) * t),
    Math.round(a[2] + (b[2] - a[2]) * t),
  ]
}

function HeroFlowSvg() {
  return (
    <svg id="flow" viewBox="0 0 400 130" aria-hidden="true">
      {WAVE_HEIGHTS.map((h, i) => {
        const t = i / (WAVE_HEIGHTS.length - 1)
        const c = mixColor([120, 118, 113], [243, 241, 236], Math.min(1, t * 1.7))
        const g = mixColor(c, [227, 183, 123], Math.max(0, t * 2 - 1))
        return (
          <rect
            key={`bar-${i}`}
            className="wbar"
            style={{ '--n': (i * 7) % 11 } as CSSProperties}
            x={i * 7.4}
            y={65 - h / 2}
            width="3"
            height={h}
            rx="1.5"
            fill={`rgb(${g[0]},${g[1]},${g[2]})`}
          />
        )
      })}
      {REPORT_LINES.map(([y, w], i) => (
        <rect
          key={`ln-${i}`}
          className="ln"
          style={{ '--n': i } as CSSProperties}
          x="232"
          y={y}
          width={w}
          height="4"
          rx="2"
          fill={i === 0 ? '#E3B77B' : '#F3F1EC'}
          opacity={i === 0 ? 1 : 0.34}
        />
      ))}
    </svg>
  )
}

export default function Landing() {
  const [stuck, setStuck] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [helpIn, setHelpIn] = useState(false)
  const [partIdx, setPartIdx] = useState(0)
  const menuBtnRef = useRef<HTMLButtonElement>(null)
  const stageRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    document.documentElement.classList.add('nod-landing-html')
    applySeo({
      title: SITE_META.title,
      description: SITE_META.description,
      url: siteUrl('/'),
      lang: 'en',
      image: `${SITE_ORIGIN}/og.png`,
      robots: 'index,follow',
    })
    return () => {
      document.documentElement.classList.remove('nod-landing-html')
    }
  }, [])

  useEffect(() => {
    const onScroll = () => setStuck(window.scrollY > 8)
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => {
    if (!menuOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setMenuOpen(false)
        menuBtnRef.current?.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [menuOpen])

  useEffect(() => {
    const el = stageRef.current
    if (!el) return
    if (typeof IntersectionObserver === 'undefined') {
      setHelpIn(true)
      return
    }
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setHelpIn(true)
            io.disconnect()
            break
          }
        }
      },
      { threshold: 0.3 },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [])

  const activePart = REPORT_PARTS[partIdx] ?? REPORT_PARTS[0]

  return (
    <div className="nod-landing js">
      <a className="skip" href="#main">
        Skip to content
      </a>

      <svg width="0" height="0" style={{ position: 'absolute' }} aria-hidden="true">
        <symbol id="apple" viewBox="0 0 24 24">
          <path
            fill="currentColor"
            d="M18.71 19.5c-.83 1.24-1.71 2.45-3.05 2.47-1.34.03-1.77-.79-3.29-.79-1.53 0-2 .77-3.27.82-1.31.05-2.3-1.32-3.14-2.53C4.25 17 2.94 12.45 4.7 9.39c.87-1.52 2.43-2.48 4.12-2.51 1.28-.02 2.5.87 3.29.87.78 0 2.26-1.07 3.81-.91.65.03 2.47.26 3.64 1.98-.09.06-2.17 1.28-2.15 3.81.03 3.02 2.65 4.03 2.68 4.04-.03.07-.42 1.44-1.38 2.83M15.97 6.33c.67-.81 1.12-1.94 1-3.08-.97.04-2.14.65-2.83 1.46-.62.71-1.16 1.87-1.01 2.98 1.08.08 2.18-.55 2.84-1.36z"
          />
        </symbol>
        <symbol id="reply" viewBox="0 0 24 24">
          <path
            fill="currentColor"
            d="M6 3h12a4 4 0 0 1 4 4v7a4 4 0 0 1-4 4h-6l-4.6 3.6A.9.9 0 0 1 6 20.9V18a4 4 0 0 1-4-4V7a4 4 0 0 1 4-4Z"
          />
          <path stroke="#0A0A0C" strokeWidth="1.8" strokeLinecap="round" d="M7 8.6h10M7 12.4h6" />
        </symbol>
        <symbol id="explain" viewBox="0 0 24 24">
          <path
            fill="currentColor"
            d="M14.5 6c.8 4.4 2.1 5.7 6.5 6.5-4.4.8-5.7 2.1-6.5 6.5-.8-4.4-2.1-5.7-6.5-6.5 4.4-.8 5.7-2.1 6.5-6.5ZM6 2.5c.45 2.4 1.1 3.05 3.5 3.5C7.1 6.45 6.45 7.1 6 9.5 5.55 7.1 4.9 6.45 2.5 6 4.9 5.55 5.55 4.9 6 2.5ZM5.5 15.5c.35 1.9.9 2.4 2.8 2.8-1.9.35-2.45.9-2.8 2.7-.35-1.8-.9-2.35-2.7-2.7 1.8-.4 2.35-.9 2.7-2.8Z"
          />
        </symbol>
        <symbol id="summ" viewBox="0 0 24 24">
          <path stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" d="M3 5h18M3 12h12M3 19h18" />
        </symbol>
        <symbol id="mic" viewBox="0 0 24 24">
          <rect x="8.5" y="2" width="7" height="12.5" rx="3.5" fill="currentColor" />
          <path fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" d="M5 11.5a7 7 0 0 0 14 0M12 18.5V22" />
        </symbol>
      </svg>

      <header className={`top${stuck ? ' stuck' : ''}`} id="top">
        <div className="wrap">
          <a className="wordmark" href="#top" aria-label="NodPilot home">
            NodP<i>ı</i>lot
          </a>
          <nav
            className={`nav${menuOpen ? ' open' : ''}`}
            id="nav"
            aria-label="Main"
            onClick={(e) => {
              if ((e.target as HTMLElement).closest('a')) setMenuOpen(false)
            }}
          >
            <a href="#features">Features</a>
            <a href="#watch">Apple Watch</a>
            <a href="#privacy">Privacy</a>
            <a href="/support">Support</a>
          </nav>
          <a
            className="btn btn-gold btn-sm"
            href={APP_STORE_URL}
            aria-label="Download on the App Store"
          >
            <svg aria-hidden="true">
              <use href="#apple" />
            </svg>
            <span>
              Download<span className="long"> on the App Store</span>
            </span>
          </a>
          <button
            ref={menuBtnRef}
            type="button"
            className="menu-btn"
            aria-label="Menu"
            aria-expanded={menuOpen}
            aria-controls="nav"
            onClick={() => setMenuOpen((v) => !v)}
          >
            <span />
            <span />
          </button>
        </div>
      </header>

      <main id="main">
        {/* 1. Hero: capture on the left, report on the right */}
        <div className="hero">
          <div className="wrap">
            <div className="copy">
              <h1 className="display">
                <span>Meetings in.</span>
                <span className="au">Reports out.</span>
              </h1>
              <p className="lead">
                NodPilot records your meeting or lecture, captions it live, and writes the report when you stop.
              </p>
              <a className="btn btn-gold" href={APP_STORE_URL}>
                <svg aria-hidden="true">
                  <use href="#apple" />
                </svg>
                Download on the App Store
              </a>
              <p className="req">For iPhone and Apple Watch. Requires iOS 26.</p>
            </div>
            <div className="phone p-in">
              <div className="screen">
                <img
                  src="/screens/en-01-meeting-720.webp"
                  srcSet="/screens/en-01-meeting-720.webp 720w, /screens/en-01-meeting-1320.webp 1320w"
                  sizes="290px"
                  width={1320}
                  height={2868}
                  alt="NodPilot on iPhone recording a meeting at 12:47, with live captions on screen."
                />
              </div>
            </div>
            <div className="flow">
              <div className="watch">
                <div className="band t" />
                <div className="band b" />
                <div className="case">
                  <img
                    src="/screens/watch-02-recording.webp"
                    width={416}
                    height={496}
                    alt="NodPilot on Apple Watch recording at 12:47."
                  />
                </div>
              </div>
              <HeroFlowSvg />
            </div>
            <div className="phone p-out">
              <div className="screen">
                <img
                  src="/screens/en-05-report-720.webp"
                  srcSet="/screens/en-05-report-720.webp 720w, /screens/en-05-report-1320.webp 1320w"
                  sizes="290px"
                  width={1320}
                  height={2868}
                  alt="The finished report for the same meeting, with a summary, decisions, and action items."
                />
              </div>
            </div>
          </div>
        </div>

        {/* 2. Captions */}
        <section className="captions on-gold" id="features">
          <div className="wrap">
            <div className="text">
              <h2 className="display">
                <span>Follow every</span>
                <span className="au">word, live.</span>
              </h2>
              <p className="lead">
                Captions appear as people speak. Keep up in a fast meeting, or from the back row of a lecture hall.
              </p>
              <div className="points">
                <div>
                  <h3 className="sub">Never lose your place</h3>
                  <p className="body">The newest line stays bright while earlier lines step back.</p>
                </div>
                <div>
                  <h3 className="sub">Read along, full screen</h3>
                  <p className="body">Tap the expand button and the transcript fills your iPhone in larger type.</p>
                </div>
              </div>
            </div>
            <div className="duo">
              <figure>
                <div className="phone">
                  <div className="screen">
                    <img
                      loading="lazy"
                      src="/screens/en-01-meeting-720.webp"
                      srcSet="/screens/en-01-meeting-720.webp 720w, /screens/en-01-meeting-1320.webp 1320w"
                      sizes="292px"
                      width={1320}
                      height={2868}
                      alt="Live captions on the Meeting screen, with the latest line highlighted."
                    />
                  </div>
                </div>
                <figcaption className="cap">Meeting screen</figcaption>
              </figure>
              <figure>
                <div className="phone">
                  <div className="screen">
                    <img
                      loading="lazy"
                      src="/screens/en-03-fullscreen-720.webp"
                      srcSet="/screens/en-03-fullscreen-720.webp 720w, /screens/en-03-fullscreen-1320.webp 1320w"
                      sizes="292px"
                      width={1320}
                      height={2868}
                      alt="The same captions in full screen, in larger type."
                    />
                  </div>
                </div>
                <figcaption className="cap">The same moment, full screen</figcaption>
              </figure>
            </div>
          </div>
        </section>

        {/* 3. In-meeting help */}
        <section className="help">
          <div className="wrap">
            <div className="text">
              <h2 className="display">
                <span>Know what</span>
                <span className="au">to say next.</span>
              </h2>
              <p className="lead">
                Help sits right under the captions. Tap once and the answer appears on the same screen, while the meeting
                is still going.
              </p>
            </div>
            <div ref={stageRef} className={`stage${helpIn ? ' in' : ''}`} data-in="">
              <div className="phone">
                <div className="screen">
                  <img
                    loading="lazy"
                    src="/screens/en-02-reply-ideas-720.webp"
                    srcSet="/screens/en-02-reply-ideas-720.webp 720w, /screens/en-02-reply-ideas-1320.webp 1320w"
                    sizes="336px"
                    width={1320}
                    height={2868}
                    alt="Reply ideas on the Meeting screen. It suggests: Let's keep March 3 as our target. If the security review clears on Thursday, we can confirm the date on Friday."
                  />
                </div>
                <div className="pop">
                  <img src="/screens/reply-card.webp" width={1176} height={380} alt="" />
                </div>
              </div>
            </div>
            <ul className="acts">
              <li>
                <h3 className="sub">
                  <svg aria-hidden="true">
                    <use href="#reply" />
                  </svg>
                  Reply ideas
                </h3>
                <p className="body">Suggests something you could say next, ready to copy.</p>
              </li>
              <li>
                <h3 className="sub">
                  <svg aria-hidden="true">
                    <use href="#explain" />
                  </svg>
                  Explain
                </h3>
                <p className="body">
                  Puts the last point in plain language, for when a class or a colleague moves too fast.
                </p>
              </li>
              <li>
                <h3 className="sub">
                  <svg aria-hidden="true">
                    <use href="#summ" />
                  </svg>
                  Summarize
                </h3>
                <p className="body">Recaps the last few minutes of the conversation. On the Analyze tab, tap Recent for the same summary.</p>
              </li>
            </ul>
          </div>
        </section>

        {/* 4. Ask */}
        <section className="ask">
          <div className="wrap">
            <div>
              <h2>Or ask your own question</h2>
              <blockquote>How can I tell the team we’re on track for launch without promising a date?</blockquote>
              <p className="lead">
                Type it on the Analyze tab. The answer draws on what was said in the meeting, so it’s specific enough to
                use.
              </p>
            </div>
            <div className="phone">
              <div className="screen">
                <img
                  loading="lazy"
                  src="/screens/en-04-analyze-720.webp"
                  srcSet="/screens/en-04-analyze-720.webp 720w, /screens/en-04-analyze-1320.webp 1320w"
                  sizes="300px"
                  width={1320}
                  height={2868}
                  alt="The Analyze tab answering that question with a suggested reply and a short reason why it works."
                />
              </div>
            </div>
          </div>
        </section>

        {/* 5. Report */}
        <section className="report on-gold flip">
          <div className="wrap">
            <div className="phone">
              <div className="screen">
                <img
                  loading="lazy"
                  src="/screens/en-05-report-720.webp"
                  srcSet="/screens/en-05-report-720.webp 720w, /screens/en-05-report-1320.webp 1320w"
                  sizes="332px"
                  width={1320}
                  height={2868}
                  alt="A meeting report titled Weekly product review, with Summary, Decisions, and Action items."
                />
                <div className="mark" id="mark" style={{ top: activePart.top, height: activePart.height }} />
              </div>
            </div>
            <div className="text">
              <div className="intro">
                <h2 className="display">
                  <span>Tap stop.</span>
                  <span className="au">Read the report.</span>
                </h2>
                <p className="lead">When the meeting or class ends, NodPilot titles it and writes it up for you.</p>
              </div>
              <div className="after">
                <ul className="parts" id="parts">
                  {REPORT_PARTS.map((part, idx) => (
                    <li key={part.id}>
                      <button
                        type="button"
                        aria-pressed={partIdx === idx}
                        onClick={() => setPartIdx(idx)}
                        onPointerEnter={(e) => {
                          if (e.pointerType === 'mouse') setPartIdx(idx)
                        }}
                      >
                        <b>{part.label}</b>
                        <span>{part.desc}</span>
                      </button>
                    </li>
                  ))}
                </ul>
                <p className="body note">Want the exact words? The full transcript is one tab over.</p>
              </div>
            </div>
          </div>
        </section>

        {/* 6. Apple Watch */}
        <section className="wrist" id="watch">
          <div className="wrap">
            <h2 className="display">
              <span>Record from</span>
              <span className="au">your wrist.</span>
            </h2>
            <p className="lead">
              Start on Apple Watch, even when your iPhone is out of reach. The recording syncs straight to your iPhone,
              where the report is written.
            </p>
            <ol className="trio">
              <li>
                <div className="watch">
                  <div className="band t" />
                  <div className="band b" />
                  <div className="case">
                    <img
                      loading="lazy"
                      src="/screens/watch-01-ready.webp"
                      width={416}
                      height={496}
                      alt="Apple Watch showing a large record button."
                    />
                  </div>
                </div>
                <div className="txt">
                  <h3 className="sub">Tap to start</h3>
                  <p className="body">One large button, always ready.</p>
                </div>
              </li>
              <li className="mid">
                <div className="rings" aria-hidden="true">
                  <i style={{ '--i': '23%', '--o': 0.34 } as CSSProperties} />
                  <i style={{ '--i': '12%', '--o': 0.2 } as CSSProperties} />
                  <i style={{ '--i': '0%', '--o': 0.1 } as CSSProperties} />
                </div>
                <div className="watch">
                  <div className="band t" />
                  <div className="band b" />
                  <div className="case">
                    <img
                      loading="lazy"
                      src="/screens/watch-02-recording.webp"
                      width={416}
                      height={496}
                      alt="Apple Watch recording, with a timer, a waveform, and a stop button."
                    />
                  </div>
                </div>
                <div className="txt">
                  <h3 className="sub">Stay in the room</h3>
                  <p className="body">Your watch records on its own.</p>
                </div>
              </li>
              <li>
                <div className="watch">
                  <div className="band t" />
                  <div className="band b" />
                  <div className="case">
                    <img
                      loading="lazy"
                      src="/screens/watch-03-sent.webp"
                      width={416}
                      height={496}
                      alt="Apple Watch confirming the recording was sent to iPhone."
                    />
                  </div>
                </div>
                <div className="txt">
                  <h3 className="sub">Find it on iPhone</h3>
                  <p className="body">Your watch tells you when it’s sent.</p>
                </div>
              </li>
            </ol>
          </div>
        </section>

        {/* 7. History */}
        <section className="history">
          <div className="wrap">
            <div className="phone">
              <div className="screen">
                <img
                  loading="lazy"
                  src="/screens/en-06-history-720.webp"
                  srcSet="/screens/en-06-history-720.webp 720w, /screens/en-06-history-1320.webp 1320w"
                  sizes="332px"
                  width={1320}
                  height={2868}
                  alt="The History screen, with a search field and cards for past meetings."
                />
              </div>
            </div>
            <div className="text">
              <h2 className="display">
                <span>Find any</span>
                <span className="au">past meeting.</span>
              </h2>
              <p className="lead">Search titles, summaries, and transcripts to get back to the moment you need.</p>
              <div className="points">
                <div>
                  <h3 className="sub">Cards you can read at a glance</h3>
                  <p className="body">Each one shows the title, how long it ran, and how many tasks came out of it.</p>
                </div>
                <div>
                  <h3 className="sub">Watch recordings included</h3>
                  <p className="body">They land in the same list, marked with a small watch icon.</p>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 8. Always within reach */}
        <section className="reach">
          <div className="wrap">
            <div className="head">
              <h2 className="display">
                <span>Always</span>
                <span className="au">within reach.</span>
              </h2>
              <p className="lead">
                Start a recording from wherever you are on your iPhone, and keep an eye on it while you do something
                else.
              </p>
            </div>
            <div className="shelf">
              <div className="spot">
                <div className="vig" aria-hidden="true">
                  <div className="edge ui">
                    <div className="island">
                      <span className="dot" />
                      <span className="tm">12:47</span>
                    </div>
                  </div>
                </div>
                <div className="t">
                  <h3 className="sub">Dynamic Island</h3>
                  <p className="body">See that you’re recording, and for how long.</p>
                </div>
              </div>
              <div className="spot">
                <div className="vig" aria-hidden="true">
                  <div className="banner ui">
                    <span className="dot" />
                    <div>
                      <b>NodPilot</b>
                      <small>Recording</small>
                    </div>
                    <span className="tm">12:47</span>
                    <span className="stopb" />
                  </div>
                </div>
                <div className="t">
                  <h3 className="sub">Lock Screen</h3>
                  <p className="body">Check the time and stop the recording without opening the app.</p>
                </div>
              </div>
              <div className="spot">
                <div className="vig" aria-hidden="true">
                  <div className="widget ui">
                    <div>
                      <b>
                        <i />
                        NodPilot
                      </b>
                      <small>Tap to record meeting</small>
                    </div>
                    <div className="start">
                      <svg>
                        <use href="#mic" />
                      </svg>
                      Start
                    </div>
                  </div>
                </div>
                <div className="t">
                  <h3 className="sub">Home Screen widget</h3>
                  <p className="body">A clear Start button, right beside your other apps.</p>
                </div>
              </div>
              <div className="spot">
                <div className="vig" aria-hidden="true">
                  <div className="ctrls">
                    <i />
                    <i className="on">
                      <svg>
                        <use href="#mic" />
                      </svg>
                    </i>
                    <i />
                    <i />
                    <i />
                    <i />
                  </div>
                </div>
                <div className="t">
                  <h3 className="sub">Control Center</h3>
                  <p className="body">Swipe down, tap, and you’re recording.</p>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* 9. Privacy */}
        <section className="privacy" id="privacy">
          <div className="wrap">
            <div>
              <h2 className="display">
                <span>Your recordings</span>
                <span className="au">stay with you.</span>
              </h2>
              <p className="lead">Meetings are private. Here is exactly where everything goes.</p>
              <a className="link" href="/privacy">
                Read the privacy policy
              </a>
            </div>
            <dl className="ledger">
              <div>
                <dt>iPhone recordings</dt>
                <dd>
                  <b>Stay on your iPhone</b>
                  <span>Audio is never uploaded.</span>
                </dd>
              </div>
              <div>
                <dt>Apple Watch recordings</dt>
                <dd>
                  <b>Go directly to your iPhone</b>
                  <span>They don’t pass through our servers.</span>
                </dd>
              </div>
              <div>
                <dt>Meeting text</dt>
                <dd>
                  <b>Sent only after you agree</b>
                  <span>
                    Cloud AI uses the text, never the audio, to write reports and answer questions. You give permission
                    in the app first.
                  </span>
                </dd>
              </div>
              <div>
                <dt>Transcripts and reports</dt>
                <dd>
                  <b>Never kept on our servers</b>
                  <span>You’ll find them in History, in the app.</span>
                </dd>
              </div>
            </dl>
          </div>
        </section>

        {/* 10. Close */}
        <section className="close on-gold">
          <div className="wrap">
            <h2 className="display">
              <span>Walk in and listen.</span>
              <span className="au">Walk out with notes.</span>
            </h2>
            <a className="btn btn-ink" href={APP_STORE_URL}>
              <svg aria-hidden="true">
                <use href="#apple" />
              </svg>
              Download on the App Store
            </a>
            <p className="req">For iPhone and Apple Watch. Requires iOS 26.</p>
          </div>
        </section>
      </main>

      <footer>
        <div className="wrap">
          <div className="foot">
            <a className="wordmark" href="#top" aria-label="NodPilot, back to top">
              NodP<i>ı</i>lot
            </a>
            <nav aria-label="Footer">
              <a href="/privacy">Privacy</a>
              <a href="/support">Support</a>
              <a href="/terms">Terms</a>
              <a href={`mailto:${CONTACT_EMAIL}`}>{CONTACT_EMAIL}</a>
            </nav>
          </div>
          <p className="legal">
            © 2026 NodPilot. Apple, iPhone, Apple Watch, Dynamic Island, and App Store are trademarks of Apple Inc.
            Meeting content shown is sample data.
          </p>
        </div>
      </footer>
    </div>
  )
}
