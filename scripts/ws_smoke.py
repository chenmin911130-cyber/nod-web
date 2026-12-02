#!/usr/bin/env python3
"""Local-container smoke for the /ws crash path.

Run from inside the built image (``docker exec <container> python /tmp/ws_smoke.py``)
after uvicorn has started. No secrets are needed: the OpenAI clients are built
with placeholder keys and the websocket connects to 127.0.0.1 so
``is_local_scope`` is true.

Checks:
  1. GET /api/health -> 200
  2. Pipeline._make_client() and _think_answer_client() construct
  3. one /ws handshake that constructs Session and receives a frame
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

PORT = int(os.environ.get("PORT", "8080"))
BASE = f"http://127.0.0.1:{PORT}"

# When executed by path, sys.path[0] is this script's directory, not the repo /
# image workdir. Put the tree that contains `server/` on the path.
for _root in (os.getcwd(), "/app"):
    if os.path.isdir(os.path.join(_root, "server")):
        sys.path.insert(0, _root)
        break


def wait_health(timeout_s: float = 60.0) -> None:
    deadline = time.time() + timeout_s
    last_err: Exception | None = None
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{BASE}/api/health", timeout=3) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001 - retry until the deadline
            last_err = exc
        time.sleep(0.5)
    raise SystemExit(f"health check failed after {timeout_s}s: {last_err}")


def check_clients() -> None:
    from server.app import CFG, KEYS, Pipeline

    keys = dict(KEYS)
    keys.setdefault("DEEPSEEK_API_KEY", "smoke-fake")
    pipeline = Pipeline(json.loads(json.dumps(CFG)), keys, lambda _ev: None)
    pipeline._make_client()
    pipeline._think_answer_client()


def check_ws() -> None:
    import websocket

    ws = websocket.create_connection(f"ws://127.0.0.1:{PORT}/ws", timeout=20)
    try:
        ws.settimeout(15)
        frame = ws.recv()
        if not frame:
            raise SystemExit("ws: no frame received (session crashed?)")
        json.loads(frame)
    finally:
        ws.close()


def main() -> None:
    wait_health()
    check_clients()
    check_ws()
    print("ws_smoke: ok")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - smoke must fail the build loudly
        print(f"ws_smoke: FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
