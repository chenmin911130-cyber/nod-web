from __future__ import annotations

import re

_SITE_PATHS = frozenset({"/", "/privacy", "/support", "/terms", "/consent"})


def site_canonical_url(public_url: str, site_path: str) -> str:
    """Match web/src/siteOrigin.ts siteUrl(): / keeps a trailing slash."""
    base = (public_url or "").rstrip("/")
    path = site_shell_path(site_path)
    if path == "/":
        return f"{base}/"
    return f"{base}{path}"


def site_shell_path(full_path: str) -> str:
    """Normalize a catch-all segment to the SPA route key."""
    raw = (full_path or "").strip("/")
    if not raw:
        return "/"
    return f"/{raw.split('/', 1)[0]}"


def inject_site_seo(html: str, public_url: str, site_path: str) -> str:
    """Rewrite canonical and og:url in the static index shell for crawlers."""
    canonical = site_canonical_url(public_url, site_path)
    shell = site_shell_path(site_path)

    html = re.sub(
        r'<link rel="canonical" href="[^"]*"\s*/>',
        f'<link rel="canonical" href="{canonical}" />',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta property="og:url" content="[^"]*"\s*/>',
        f'<meta property="og:url" content="{canonical}" />',
        html,
        count=1,
    )
    if shell in _SITE_PATHS:
        html = re.sub(r'<html lang="[^"]*"', '<html lang="en"', html, count=1)
    return html
