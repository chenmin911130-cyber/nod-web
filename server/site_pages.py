"""Server-rendered legal and support pages.

The 1.0 privacy policy lives in ``server/site_content/privacy.md`` so the body is
present in the first HTTP response (crawlers and plain ``curl`` do not run the
SPA). ``web/src/site/content.ts`` carries the same markdown for the React shell;
``tests/test_site_pages_content.py`` fails if the two copies drift apart.

The public contact address on these pages is a fixed literal, not the
``CONTACT_EMAIL`` setting: the delivered pages must not change with a deployment's
environment.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from server.settings import PUBLIC_URL
from server.site_seo import site_canonical_url

CONTENT_DIR = Path(__file__).resolve().parent / "site_content"
PUBLIC_CONTACT_EMAIL = "hello@nodpilot.com"

_INLINE = re.compile(r"\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)]+)\)")


def _escape(value: str) -> str:
    return html.escape(value, quote=True)


def _inline(text: str) -> str:
    out: list[str] = []
    pos = 0
    for match in _INLINE.finditer(text):
        out.append(_escape(text[pos : match.start()]))
        if match.group(1) is not None:
            out.append(f"<strong>{_escape(match.group(1))}</strong>")
        else:
            out.append(
                f'<a href="{_escape(match.group(3))}">{_escape(match.group(2))}</a>'
            )
        pos = match.end()
    out.append(_escape(text[pos:]))
    return "".join(out)


def render_markdown(source: str) -> str:
    """Render the small markdown subset used by the checked-in page copy."""
    blocks: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()
        if items:
            blocks.append("<ul>" + "".join(f"<li>{_inline(item)}</li>" for item in items) + "</ul>")
            items.clear()

    for raw in source.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        if line.startswith("### "):
            flush()
            blocks.append(f"<h3>{_inline(line[4:])}</h3>")
        elif line.startswith("## "):
            flush()
            blocks.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.startswith("- "):
            if paragraph:
                flush()
            items.append(line[2:])
        elif line == "---":
            flush()
        else:
            if items:
                flush()
            paragraph.append(line)
    flush()
    return "\n".join(blocks)


ZH_SECTION_START = "<h2>中文</h2>"
EN_SECTION_HEADING = "<h2>English</h2>"
EN_SECTION_ANCHOR = '<div id="section-en"></div>'
ZH_SECTION_OPEN = '<section id="section-zh" lang="zh-Hans">'


def mark_chinese_section(body: str) -> str:
    """Wrap the Chinese half of a bilingual page body in ``lang="zh-Hans"``.

    These pages keep ``<html lang="en">`` because the English half comes first;
    the Chinese headings, paragraphs and list items only get the right language
    when the translated half is marked explicitly. Both halves also carry a
    named anchor so the quick-jump links under the page title land on them.
    """
    index = body.find(ZH_SECTION_START)
    if index < 0:
        return body
    english, chinese = body[:index], body[index:]
    if EN_SECTION_HEADING in english:
        english = english.replace(
            EN_SECTION_HEADING, f"{EN_SECTION_ANCHOR}\n{EN_SECTION_HEADING}", 1
        )
    return f'{english}{ZH_SECTION_OPEN}\n{chinese}\n</section>'


def _content(name: str) -> str:
    source = (CONTENT_DIR / name).read_text(encoding="utf-8")
    return source.replace("{{CONTACT_EMAIL}}", PUBLIC_CONTACT_EMAIL)


_PAGE_CSS = """
      :root {
        color-scheme: dark;
        --bg: #0a0a0c;
        --s1: #141417;
        --s2: #1c1c20;
        --line: #26262b;
        --warm-start: #17150f;
        --warm-end: #121110;
        --warm-border: #2e2b26;
        --tab-bg: rgba(14, 14, 16, 0.88);
        --tab-border: #1d1d21;
        --tx: #f3f1ec;
        --t2: #a3a19b;
        --t3: #6b6a66;
        --gold: #e3b77b;
        --gold-start: #f2d29e;
        --rec: #ff5b4f;
      }
      * { box-sizing: border-box; }
      html, body { margin: 0; min-height: 100%; }
      body {
        min-height: 100svh;
        background:
          radial-gradient(900px 560px at 78% -4%, rgba(227, 183, 123, 0.11), transparent 60%),
          radial-gradient(640px 420px at 14% 12%, rgba(255, 91, 79, 0.05), transparent 62%),
          var(--bg);
        color: var(--tx);
        font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
        -webkit-font-smoothing: antialiased;
        -moz-osx-font-smoothing: grayscale;
      }
      a { color: var(--gold); text-decoration: none; }
      .shell { width: min(calc(100% - 48px), 760px); margin: 0 auto; }

      .site-header {
        position: sticky;
        top: 0;
        z-index: 30;
        padding-top: env(safe-area-inset-top);
        background: var(--tab-bg);
        backdrop-filter: blur(22px);
        -webkit-backdrop-filter: blur(22px);
        border-bottom: 1px solid var(--tab-border);
      }
      .header-inner { display: flex; align-items: center; justify-content: space-between; gap: 16px; height: 70px; }
      .brand { display: inline-flex; align-items: center; gap: 12px; color: var(--tx); text-decoration: none; }
      .brand-icon {
        display: inline-block;
        overflow: hidden;
        flex: 0 0 auto;
        width: 30px;
        height: 30px;
        border-radius: 9px;
        box-shadow: 0 0 0 1px rgba(242, 210, 158, 0.24), 0 6px 18px rgba(0, 0, 0, 0.5);
      }
      .brand-icon img { width: 100%; height: 100%; display: block; object-fit: cover; }
      .nod-wordmark {
        display: inline-flex;
        align-items: baseline;
        font-family: ui-rounded, "SF Pro Rounded", -apple-system, BlinkMacSystemFont, sans-serif;
        font-size: 21px;
        font-weight: 600;
        line-height: 1;
        letter-spacing: -0.02em;
        color: var(--tx);
      }
      .nod-wordmark-i { position: relative; display: inline-block; }
      .nod-wordmark-dot {
        position: absolute;
        left: 50%;
        top: 0.13em;
        transform: translateX(-50%);
        width: 0.23em;
        height: 0.23em;
        border-radius: 50%;
        background: var(--rec);
        box-shadow: 0 0 8px rgba(255, 91, 79, 0.72);
      }
      .header-actions { display: flex; align-items: center; gap: 20px; font-size: 14px; font-weight: 500; }
      .header-actions a { color: var(--t2); padding: 6px 2px; transition: color 0.18s ease; }
      .header-actions a:hover { color: var(--tx); }
      .header-actions a.is-active { color: var(--gold); }
      .header-actions a.lang-pill {
        padding: 6px 13px;
        border-radius: 999px;
        border: 1px solid var(--line);
        background: rgba(255, 255, 255, 0.02);
        color: var(--tx);
        font-size: 13px;
        transition: border-color 0.18s ease, background 0.18s ease;
      }
      .header-actions a.lang-pill:hover { border-color: var(--warm-border); background: var(--s1); }

      .site-wrap { padding: 48px 0 72px; }
      .site-card {
        border: 1px solid var(--warm-border);
        border-radius: 22px;
        padding: 2rem;
        background: linear-gradient(180deg, var(--warm-start), var(--warm-end));
        box-shadow: 0 24px 80px rgba(0, 0, 0, 0.35), inset 0 1px rgba(255, 255, 255, 0.045);
      }
      .nod-eyebrow-pill {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 7px 14px;
        border-radius: 999px;
        border: 1px solid var(--warm-border);
        background: linear-gradient(180deg, rgba(23, 21, 15, 0.92), rgba(18, 17, 16, 0.92));
        color: var(--gold);
        font-size: 12px;
        font-weight: 600;
        letter-spacing: 0.12em;
        text-transform: uppercase;
      }
      .nod-eyebrow-pill .dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: var(--rec);
        box-shadow: 0 0 8px rgba(255, 91, 79, 0.72);
      }
      .site-card h1 {
        margin: 0.85rem 0 1rem;
        font-size: clamp(1.8rem, 4vw, 2.4rem);
        line-height: 1.15;
        letter-spacing: -0.025em;
        color: var(--tx);
      }
      .quick-jump { display: flex; flex-wrap: wrap; gap: 8px; margin: 0 0 1.5rem; }
      .quick-jump a {
        display: inline-flex;
        align-items: center;
        padding: 6px 14px;
        border-radius: 999px;
        border: 1px solid var(--line);
        background: var(--s1);
        color: var(--t2);
        font-size: 13px;
        text-decoration: none;
        transition: border-color 0.18s ease, color 0.18s ease;
      }
      .quick-jump a:hover { border-color: var(--warm-border); color: var(--gold); }
      .site-card h2 {
        margin: 2.2rem 0 0.8rem;
        padding-top: 1.3rem;
        border-top: 1px solid var(--line);
        font-size: 1.2rem;
        letter-spacing: -0.02em;
        color: var(--tx);
      }
      .site-card h3 { margin: 1.5rem 0 0.5rem; font-size: 1rem; color: var(--tx); }
      .site-card p, .site-card li { color: var(--t2); font-size: 0.96rem; line-height: 1.85; }
      .site-card p { margin: 0 0 1rem; }
      .site-card ul { list-style: none; padding: 0; margin: 0 0 1.2rem; display: grid; gap: 8px; }
      .site-card li {
        position: relative;
        padding: 10px 14px 10px 32px;
        border: 1px solid var(--line);
        border-radius: 12px;
        background: var(--s1);
      }
      .site-card li::before {
        content: "";
        position: absolute;
        left: 14px;
        top: 1.32em;
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: var(--gold);
      }
      .site-card strong { color: var(--tx); font-weight: 600; }
      .site-card p a, .site-card li a {
        color: var(--gold);
        text-decoration: underline;
        text-underline-offset: 3px;
      }
      .site-card p a:hover, .site-card li a:hover { color: var(--gold-start); }

      .site-footer {
        display: flex;
        align-items: center;
        justify-content: space-between;
        flex-wrap: wrap;
        gap: 16px;
        padding: 0 0 56px;
        color: var(--t3);
        font-size: 13px;
      }
      .footer-brand { display: inline-flex; align-items: center; gap: 10px; color: var(--t3); }
      .footer-brand img { display: block; width: 22px; height: 22px; border-radius: 6px; }
      .footer-brand .nod-wordmark { font-size: 15px; }
      .footer-links { display: flex; align-items: center; flex-wrap: wrap; gap: 18px; }
      .footer-links a { color: var(--t2); font-size: 13px; text-decoration: none; transition: color 0.18s ease; }
      .footer-links a:hover { color: var(--gold); }

      @media (max-width: 640px) {
        .header-actions { gap: 12px; font-size: 13px; }
        .nod-wordmark { font-size: 19px; }
      }
      @media (max-width: 520px) {
        .site-card { padding: 1.4rem; }
        .site-wrap { padding: 32px 0 56px; }
        .site-footer { padding-bottom: 40px; }
      }
"""


def _wordmark() -> str:
    return (
        '<span class="nod-wordmark">NodP<span class="nod-wordmark-i">ı'
        '<span class="nod-wordmark-dot"></span></span>lot</span>'
    )


def _nav_link(href: str, label: str, path: str) -> str:
    active = ' class="is-active"' if path == href else ""
    return f'<a href="{href}"{active}>{label}</a>'


def _page(*, title: str, description: str, path: str, eyebrow: str, body: str) -> str:
    canonical = site_canonical_url(PUBLIC_URL, path)
    title_tag = f"{title} — Nodpilot"
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
    <title>{_escape(title_tag)}</title>
    <meta name="description" content="{_escape(description)}" />
    <meta property="og:title" content="{_escape(title_tag)}" />
    <meta property="og:description" content="{_escape(description)}" />
    <meta property="og:type" content="website" />
    <meta property="og:url" content="{_escape(canonical)}" />
    <link rel="canonical" href="{_escape(canonical)}" />
    <meta name="theme-color" content="#0a0a0c" />
    <meta name="color-scheme" content="dark" />
    <link rel="icon" href="/favicon.ico?v=2" sizes="48x48" />
    <link rel="icon" href="/favicon.svg?v=2" type="image/svg+xml" />
    <link rel="icon" href="/favicon-32.png?v=2" type="image/png" sizes="32x32" />
    <link rel="apple-touch-icon" href="/apple-touch-icon.png?v=2" sizes="180x180" />
    <style>{_PAGE_CSS}</style>
  </head>
  <body>
    <header class="site-header">
      <div class="shell header-inner">
        <a class="brand" href="/">
          <span class="brand-icon"><img src="/app-icon.png?v=2" width="30" height="30" alt="" /></span>
          {_wordmark()}
        </a>
        <nav class="header-actions">
          {_nav_link("/", "Home", path)}
          {_nav_link("/support", "Support", path)}
          {_nav_link("/privacy", "Privacy", path)}
          <a class="lang-pill" href="/zh">中文</a>
        </nav>
      </div>
    </header>
    <main class="shell site-wrap">
      <article class="site-card">
        <div class="nod-eyebrow-pill"><span class="dot"></span><span>{_escape(eyebrow)}</span></div>
        <h1>{_escape(title)}</h1>
        <nav class="quick-jump">
          <a href="#section-en">English</a>
          <a href="#section-zh">中文</a>
        </nav>
        {body}
      </article>
    </main>
    <footer class="shell site-footer">
      <div class="footer-brand">
        <img src="/app-icon.png?v=2" width="22" height="22" alt="" />
        {_wordmark()}
      </div>
      <div class="footer-links">
        <a href="/">Home</a>
        <a href="/support">Support</a>
        <a href="/privacy">Privacy</a>
        <a href="/terms">Terms</a>
        <a href="mailto:{_escape(PUBLIC_CONTACT_EMAIL)}">{_escape(PUBLIC_CONTACT_EMAIL)}</a>
      </div>
    </footer>
  </body>
</html>
"""


def privacy_page_html() -> str:
    return _page(
        title="Privacy Policy",
        description="How the Nodpilot 1.0 app handles audio, text, and saved content.",
        path="/privacy",
        eyebrow="LEGAL",
        body=mark_chinese_section(render_markdown(_content("privacy.md"))),
    )


def support_page_html() -> str:
    return _page(
        title="Support",
        description="Get help with Nodpilot 1.0 and read the answers to common questions.",
        path="/support",
        eyebrow="SUPPORT",
        body=mark_chinese_section(render_markdown(_content("support.md"))),
    )
