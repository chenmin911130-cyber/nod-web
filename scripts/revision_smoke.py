#!/usr/bin/env python3
"""Smoke a Cloud Run *tagged* revision before any traffic is cut.

The service sits behind Cloudflare with ``REQUIRE_CLOUDFLARE`` / ``ORIGIN_SECRET``
bound, so a raw ``*.run.app`` tag hit is blocked on purpose: without the
``x-nod-origin`` header every path but ``/api/health`` is 403 / WS 4403, and a
tag host is not in ``ALLOWED_HOSTS`` unless that build added it (the Cloud Build
deploy does). This script presents exactly what Cloudflare presents - the origin
header (read from Secret Manager through Cloud Build ``secretEnv``, never
printed) and the tag Host - so the failure it reports is a real one.

Checks, all against the revision that was just deployed at 0% traffic:
  1. the ``gcloud run services describe`` JSON says the tag points at the newest
     revision, that revision is at 0%, and 100% of traffic still sits elsewhere
  2. ``GET /api/health`` -> 200 (health is exempt from both locks)
  3. ``GET /`` *without* ``x-nod-origin`` -> 403 (the origin/host lock holds)
  4. ``/ws`` upgrade *without* ``x-nod-origin`` -> handshake rejected (HTTP 403)
  5. ``/ws`` upgrade *with* ``x-nod-origin`` -> accepted, then ``auth_required``
     and close 4401: both locks passed, the socket survived accept, and the
     unauthenticated session was turned away - which is the expected result.

No app code is touched and no traffic is moved.

Environment:
  WS_URL             https tag URL of the new revision (``...---....run.app``)
  SERVICE_JSON_PATH  ``gcloud run services describe nod-web --format=json``
  ORIGIN_SECRET      shared origin secret (never logged, echoed or traced)
"""

from __future__ import annotations

import json
import os
import struct
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

HEALTH_TIMEOUT_S = 180.0
REQUEST_TIMEOUT_S = 25.0
WS_TIMEOUT_S = 25.0


def info(message: str) -> None:
    print(f"revision_smoke: {message}", flush=True)


def fail(message: str) -> None:
    print(f"revision_smoke: FAILED: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


# --- 1. traffic state -------------------------------------------------------


def check_traffic(service: dict, tag: str) -> None:
    status = service.get("status") or {}
    traffic = status.get("traffic") or []
    if not traffic:
        fail("service JSON has no status.traffic entries")
    latest = status.get("latestCreatedRevisionName") or ""
    rows = ", ".join(
        f"{t.get('revisionName') or '?'}(tag={t.get('tag') or '-'})={t.get('percent') or 0}%"
        for t in traffic
    )
    info(f"traffic: {rows}")

    entry = next((t for t in traffic if t.get("tag") == tag), None)
    if entry is None:
        fail(f"no traffic entry is tagged {tag}; the new revision was not tagged")
    revision = entry.get("revisionName") or ""
    if latest and revision != latest:
        fail(f"tag {tag} points at {revision}, but the newest revision is {latest}")
    percent = entry.get("percent") or 0
    if percent != 0:
        fail(
            f"traffic moved: tagged revision {revision} already has {percent}% "
            "(this pipeline must not send traffic)"
        )
    total = sum(t.get("percent") or 0 for t in traffic)
    if total != 100:
        fail(f"traffic percentages sum to {total}, expected 100")
    live = [t for t in traffic if (t.get("percent") or 0) > 0]
    info(
        f"traffic ok: {tag} -> {revision} at 0%; live: "
        + ", ".join(f"{t.get('revisionName')}={t.get('percent')}%" for t in live)
    )


# --- 2-3. plain HTTP -------------------------------------------------------


def http_status(url: str, headers: dict[str, str] | None = None) -> int:
    request = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as response:
            response.read()
            return response.status
    except urllib.error.HTTPError as exc:
        exc.read()
        return exc.code


def check_health(base: str) -> None:
    deadline = time.time() + HEALTH_TIMEOUT_S
    last = "no attempt"
    while time.time() < deadline:
        try:
            code = http_status(f"{base}/api/health")
        except (urllib.error.URLError, OSError) as exc:
            last = type(exc).__name__
        else:
            if code == 200:
                info("health: 200")
                return
            last = f"HTTP {code}"
        time.sleep(3)
    fail(f"/api/health never returned 200 within {HEALTH_TIMEOUT_S:.0f}s ({last})")


def check_origin_lock(base: str) -> None:
    last = "no attempt"
    for _ in range(4):
        try:
            code = http_status(f"{base}/")
        except (urllib.error.URLError, OSError) as exc:
            last = type(exc).__name__
        else:
            if code == 403:
                info("GET / without x-nod-origin: 403 (blocked, as intended)")
                return
            last = f"HTTP {code}"
        time.sleep(3)
    fail(f"GET / without x-nod-origin was not blocked: {last}")


# --- 4-5. websocket --------------------------------------------------------


def _connect(ws_url: str, secret: str | None):
    import websocket

    headers = [f"x-nod-origin: {secret}"] if secret is not None else []
    return websocket.create_connection(
        ws_url,
        timeout=WS_TIMEOUT_S,
        header=headers,
        suppress_origin=True,
    )


def check_ws_blocked(ws_url: str) -> None:
    import websocket

    try:
        connection = _connect(ws_url, None)
    except websocket.WebSocketBadStatusException as exc:
        if exc.status_code == 403:
            info("ws without x-nod-origin: handshake rejected 403 (blocked, as intended)")
            return
        fail(f"ws without x-nod-origin: unexpected handshake status {exc.status_code}")
    except Exception as exc:  # noqa: BLE001 - any transport error is a failure here
        fail(f"ws without x-nod-origin: connect failed: {type(exc).__name__}")
    connection.close()
    fail("ws without x-nod-origin was accepted; the origin lock is not holding")


def _read_until_close(connection, seconds: float) -> tuple[str | None, int | None]:
    """Return (first text frame, close code). Reads past the text frame to the close."""
    import websocket

    first_text: str | None = None
    close_code: int | None = None
    deadline = time.time() + seconds
    while close_code is None and time.time() < deadline:
        connection.settimeout(max(1.0, deadline - time.time()))
        try:
            opcode, frame = connection.recv_data_frame(True)
        except (websocket.WebSocketTimeoutException, websocket.WebSocketConnectionClosedException):
            break
        if opcode == websocket.ABNF.OPCODE_CLOSE:
            data = frame.data or b""
            close_code = struct.unpack("!H", data[:2])[0] if len(data) >= 2 else 0
            break
        if opcode in (websocket.ABNF.OPCODE_TEXT, websocket.ABNF.OPCODE_BINARY) and first_text is None:
            payload = frame.data
            first_text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload
    return first_text, close_code


def check_ws_with_header(ws_url: str, secret: str) -> None:
    import websocket

    try:
        connection = _connect(ws_url, secret)
    except websocket.WebSocketBadStatusException as exc:
        fail(
            f"ws with x-nod-origin rejected at the handshake: HTTP {exc.status_code} "
            "(origin lock or a Host missing from ALLOWED_HOSTS)"
        )
    except Exception as exc:  # noqa: BLE001 - any transport error is a failure here
        fail(f"ws with x-nod-origin: connect failed: {type(exc).__name__}")

    try:
        first_text, close_code = _read_until_close(connection, WS_TIMEOUT_S)
    finally:
        connection.close()

    if first_text is not None:
        try:
            payload = json.loads(first_text)
        except ValueError:
            fail(f"ws with x-nod-origin: first frame is not JSON: {first_text[:200]!r}")
        kind = payload.get("type") if isinstance(payload, dict) else None
        if kind != "auth_required":
            fail(f"ws with x-nod-origin: first frame type {kind!r}, expected 'auth_required'")
        if close_code is not None and close_code != 4401:
            fail(f"ws with x-nod-origin: closed with {close_code} after auth_required, expected 4401")
        if close_code == 4401:
            info("ws with x-nod-origin: accepted, auth_required, close 4401 (both locks passed)")
        else:
            info("ws with x-nod-origin: accepted, auth_required (close code not observed)")
        return

    if close_code == 4401:
        info("ws with x-nod-origin: accepted, close 4401 (both locks passed)")
        return
    if close_code is None:
        fail("ws with x-nod-origin: accepted, then neither auth_required nor a close arrived")
    fail(f"ws with x-nod-origin: accepted, then closed with {close_code} before auth_required")


# --- entry point -----------------------------------------------------------


def main() -> None:
    ws_url = (os.environ.get("WS_URL") or "").strip()
    if not ws_url:
        fail("WS_URL is not set")
    parsed = urlparse(ws_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host.endswith(".run.app"):
        fail(f"WS_URL must be an https *.run.app tag URL (scheme={parsed.scheme!r} host={host!r})")
    if "---" not in host:
        fail(f"WS_URL host is not a Cloud Run tag URL: {host}")
    tag = host.split("---", 1)[0]
    base = f"{parsed.scheme}://{parsed.netloc}"

    secret = os.environ.get("ORIGIN_SECRET") or ""
    if not secret:
        fail("ORIGIN_SECRET is not bound to this step")
    service_path = os.environ.get("SERVICE_JSON_PATH") or ""
    if not service_path:
        fail("SERVICE_JSON_PATH is not set")

    info(f"revision smoke: tag={tag} host={host}")
    try:
        with open(service_path, encoding="utf-8") as handle:
            service = json.load(handle)
    except (OSError, ValueError) as exc:
        fail(f"cannot read SERVICE_JSON_PATH: {type(exc).__name__}")

    check_traffic(service, tag)
    check_health(base)
    check_origin_lock(base)
    ws_endpoint = f"wss://{parsed.netloc}/ws"
    check_ws_blocked(ws_endpoint)
    check_ws_with_header(ws_endpoint, secret)
    info("ok")


if __name__ == "__main__":
    main()
