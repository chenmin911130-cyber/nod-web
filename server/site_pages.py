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


def mark_chinese_section(body: str) -> str:
    """Wrap the Chinese half of a bilingual page body in ``lang="zh-Hans"``.

    These pages keep ``<html lang="en">`` because the English half comes first;
    the Chinese headings, paragraphs and list items only get the right language
    when the translated half is marked explicitly.
    """
    index = body.find(ZH_SECTION_START)
    if index < 0:
        return body
    english, chinese = body[:index], body[index:]
    return f'{english}<section lang="zh-Hans">\n{chinese}\n</section>'


def _content(name: str) -> str:
    source = (CONTENT_DIR / name).read_text(encoding="utf-8")
    return source.replace("{{CONTACT_EMAIL}}", PUBLIC_CONTACT_EMAIL)


_PAGE_CSS = """
      :root { color-scheme: dark; }
      * { box-sizing: border-box; }
      html, body { margin: 0; min-height: 100%; }
      body {
        background:
          radial-gradient(ellipse at 80% 0%, rgba(0, 180, 255, 0.1), transparent 36%),
          #07101f;
        color: #f2f6fb;
        font-family: 'IBM Plex Sans', system-ui, sans-serif;
      }
      a { color: #5bdaf4; }
      .site-header { border-bottom: 1px solid rgba(0, 210, 255, 0.12); }
      .shell { width: min(calc(100% - 48px), 720px); margin: 0 auto; }
      .header-inner { display: flex; align-items: center; justify-content: space-between; gap: 1rem; padding: 18px 0; }
      .brand { color: inherit; text-decoration: none; font: 700 19px/1 'Space Grotesk', system-ui, sans-serif; letter-spacing: -0.04em; }
      .header-actions { display: flex; gap: 1rem; }
      .header-actions a { color: #5bdaf4; font-size: 0.86rem; text-decoration: none; }
      .site-wrap { width: min(calc(100% - 48px), 720px); margin: 0 auto; padding: 72px 0 64px; }
      .site-card {
        border: 1px solid rgba(0, 210, 255, 0.16);
        border-radius: 22px;
        padding: 2rem;
        background: rgba(8, 14, 22, 0.58);
        box-shadow: 0 24px 80px rgba(0, 0, 0, 0.32), inset 0 1px rgba(255, 255, 255, 0.08);
      }
      .eyebrow { font: 500 11px 'DM Mono', monospace; letter-spacing: 0.14em; color: #7d98b2; text-transform: uppercase; }
      .site-card h1 { margin: 0.4rem 0 0.8rem; font-family: 'Space Grotesk', system-ui, sans-serif; font-size: clamp(1.8rem, 4vw, 2.6rem); letter-spacing: -0.06em; }
      .site-card h2 { margin: 2rem 0 0.6rem; font-family: 'Space Grotesk', system-ui, sans-serif; font-size: 1.25rem; letter-spacing: -0.03em; }
      .site-card h3 { margin: 1.4rem 0 0.5rem; font-size: 1rem; }
      .site-card p, .site-card li { color: #9db4c9; line-height: 1.8; }
      .site-card ul { padding-left: 1.2rem; }
      .site-card strong { color: #dfeaf4; }
      .site-footer { padding: 0 0 48px; color: #7d98b2; font-size: 0.82rem; }
      .site-footer a { color: #5bdaf4; text-decoration: none; }
      @media (max-width: 520px) { .site-card { padding: 1.4rem; } .site-wrap { padding-top: 48px; } }
"""


def _page(*, title: str, description: str, path: str, eyebrow: str, body: str) -> str:
    canonical = site_canonical_url(PUBLIC_URL, path)
    title_tag = f"{title} — Nodpilot"
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{_escape(title_tag)}</title>
    <meta name="description" content="{_escape(description)}" />
    <meta property="og:title" content="{_escape(title_tag)}" />
    <meta property="og:description" content="{_escape(description)}" />
    <meta property="og:type" content="website" />
    <meta property="og:url" content="{_escape(canonical)}" />
    <link rel="canonical" href="{_escape(canonical)}" />
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link
      href="https://fonts.googleapis.com/css2?family=DM+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap"
      rel="stylesheet"
    />
    <style>{_PAGE_CSS}</style>
  </head>
  <body>
    <header class="site-header">
      <div class="shell header-inner">
        <a class="brand" href="/">Nodpilot</a>
        <nav class="header-actions">
          <a href="/support">Support</a>
          <a href="/privacy">Privacy</a>
        </nav>
      </div>
    </header>
    <main class="site-wrap">
      <article class="site-card">
        <div class="eyebrow">{_escape(eyebrow)}</div>
        <h1>{_escape(title)}</h1>
        {body}
      </article>
    </main>
    <footer class="site-wrap site-footer">
      <a href="/">Nodpilot</a> · <a href="/support">Support</a> · <a href="/privacy">Privacy</a>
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
