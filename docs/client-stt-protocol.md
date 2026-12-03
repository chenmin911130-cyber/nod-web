# Client STT Protocol (v1)

This document specifies the control WebSocket wire protocol for ingesting on-device
transcripts (e.g. Apple `SpeechAnalyzer` / `nod-stt`) into `nod-web` without uploading audio.

Web clients and older apps that omit `"stt": "client"` continue to use the cloud STT
path unchanged.

---

## 1. Starting a client-STT listen session (`start_listen`)

Client → Server JSON text frame on `/ws`:

```json
{"type":"start_listen","mic":"phone","stt":"client","stt_sid":"stt-7f3a","stt_locale":"zh-CN"}
```

| Field | Required (client mode) | Rules |
|---|---|---|
| `type` | yes | `"start_listen"` |
| `mic` | no | `"phone"` (default) or `"watch"` |
| `stt` | yes | `"client"` enables client mode. Absent, `"cloud"`, or any other value uses cloud STT unchanged. |
| `stt_sid` | yes | 1–64 chars matching `^[A-Za-z0-9._:-]{1,64}$` (the on-device STT session id). |
| `stt_locale` | yes | 2–35 chars matching `^[A-Za-z0-9_-]{2,35}$` with a non-empty primary language subtag (e.g. `zh-CN`, `ja-JP`, `en-US`). |

### Availability and validation

- Server kill-switch: `NOD_CLIENT_STT` environment variable (read at call time, default enabled). Values in `{"0", "false", "off", "no"}` (case-insensitive, trimmed) disable client mode.
- If `stt == "client"` and `stt_sid`/`stt_locale` is invalid or `NOD_CLIENT_STT` is disabled, the server emits:
  ```json
  {"type":"error","text":"On-device transcription is not available."}
  ```
  and does **not** start listening (`_listen_wanted = False`).
- Client mode does **not** require or check an AssemblyAI API key.
- Existing consent and usage checks (`_ensure_consent`, `_ensure_usage`) still apply.
- A repeated `start_listen` while a listener is already active keeps the existing early return and does not change mode.
- On success, the server emits the standard `phase` (`capture: "listening"`) and `status` events.

---

## 2. Transcript frames (`client_stt`)

Client → Server JSON text frames on `/ws`. Common required fields:

- `type`: `"client_stt"`
- `sid`: must equal the bound `stt_sid` of the active listen session.
- `seq`: integer `>= 1`, strictly increasing per `sid`, assigned by the client at send time.
- `kind`: `"partial"` | `"line"` | `"hb"`.

### Frame examples

Partial transcript (in-progress volatile text):
```json
{"type":"client_stt","sid":"stt-7f3a","seq":12,"kind":"partial","text":"今天我们讲第三","start_ms":0,"end_ms":1800}
```

Clear partial:
```json
{"type":"client_stt","sid":"stt-7f3a","seq":14,"kind":"partial","text":"","start_ms":2400,"end_ms":2400}
```

Committed line (initial segmenter commit):
```json
{"type":"client_stt","sid":"stt-7f3a","seq":13,"kind":"line","id":0,"rev":1,"text":"今天我们讲第三章。","final":false,"reason":"terminator","start_ms":0,"end_ms":2400,"conf":0.91}
```

Line revision (reconciled with Apple final):
```json
{"type":"client_stt","sid":"stt-7f3a","seq":40,"kind":"line","id":0,"rev":2,"text":"今天我们讲第三章，","final":true,"reason":"final","start_ms":0,"end_ms":2400,"conf":0.95}
```

Line retraction:
```json
{"type":"client_stt","sid":"stt-7f3a","seq":41,"kind":"line","id":1,"rev":2,"text":"","removed":true,"start_ms":2400,"end_ms":2900}
```

Heartbeat (keeps no-audio sessions alive past the zero-PCM watchdog):
```json
{"type":"client_stt","sid":"stt-7f3a","seq":50,"kind":"hb"}
```

### Field constraints

- `start_ms`, `end_ms`: non-negative integers (audio time in milliseconds since STT session start, `round(sec * 1000)`). Required for `partial` and `line`; optional for `hb`.
- `id`: integer `>= 0` (client-assigned monotonic line id). Required for `line`.
- `rev`: integer `>= 1` (client-assigned: `1` on first send, `+1` on each material revision or removal). Required for `line`.
- `final`: optional boolean (default `false`); `true` once reconciled by an engine final.
- `removed`: optional boolean (default `false`); `true` when a previously committed line is retracted (`text` may be `""`).
- `reason`: optional enum in `{"terminator", "idle", "maxChars", "final", "flush"}`.
- `conf`: optional finite number in `[0, 1]`, or omitted/`null`.
- `text`: string, `<= 2000` characters after stripping whitespace. Must be non-empty after strip for non-removed `line` frames; `partial` allows `""` to clear the displayed partial.

### Server → Client events

No new event types are introduced. The server reuses existing `partial`, `question`,
`chunk`, `done`, `line_update`, `phase`, `status`, and `error` events. Reliability is
at-least-once resend on reconnect paired with idempotent server deduplication by `(id, rev)`.

---

## 3. Server semantics

Per-listen-session state (`ClientSttState`) lives on `Session` rather than on the listener
shim, so `_restart_listener` and pause/resume preserve seen line ids and avoid duplicates.
Definitive stops (`stop_listen`, `listen_taken`, quota/idle stop, `close`) clear the state,
and a new `start_listen` creates a fresh state with a distinct `listener_id`.

### Line decision rules (`lines: {id -> {rev, text}}`, cap 5000 ids)

- **Unseen `id`**:
  - `removed: true` → drop.
  - Over 5000 tracked ids → drop and log.
  - Otherwise → **NEW** (including when `rev > 1`, e.g. resend after a lost `rev: 1`).
- **Seen `id`**:
  - `rev <= stored rev` → duplicate/older; ignore silently.
  - `rev > stored rev` and `removed: true` → record removal and log (non-destructive in v1; no client event).
  - `rev > stored rev` and stripped `text == stored text` → bump stored `rev` only (no event).
  - `rev > stored rev` and text changed → **REVISE**.

Both **NEW** and **REVISE** feed `Session._on_final(text, lang, None, meta)` with `lang = lang_from_locale(stt_locale)` and:

```python
meta = {
    "client_stt": True,
    "stt_turn": id,
    "turn_order": id + 1,
    "listener_id": state.listener_id,  # stable per-session int
    "first_word_ms": start_ms,
    "last_word_ms": end_ms,
    "n_words": max(1, len(text.split()) if " " in text else len(text) // 2),
    "listen_gen": session._listen_gen,
    "src": "client_stt",
    # "revision": True  (only on REVISE)
}
```

### Partial & heartbeat rules

- `partial`: ignored if `seq <= last_partial_seq` or if more than 20 partials arrived in the last 1.0 s. Empty `text` emits `{"type":"partial","text":""}`; non-empty text calls `Session._on_partial(text, lang)`.
- `hb` and every accepted `client_stt` message refresh `Session._last_pcm_at = time.time()`, preventing the zero-PCM watchdog (`LISTEN_ZERO_PCM_SECONDS`) from stopping a no-audio session. Existing 2-hour max-listen and 15-minute silence watchdogs still apply.
- Messages are dropped silently (debug-logged by reason only, never logging transcript text, never raising, never emitting `error`) when: not in client mode, `_listen_wanted` is false, `sid != bound sid`, or validation fails.
- Stray PCM frames arriving in client mode are accepted and discarded by `ClientSttListener` without calling `consume_stt`.

---

## 4. Revision semantics by workspace (v1)

- **Meeting**: REVISE goes through existing `_apply_meeting_revision` → emits `line_update{id, text, rev}` and updates history (or replaces held text in `_pending_wait`). Merged/split lines are skipped as before.
- **Interview (Live Q&A)**: `_qa_note_final` uses `qa_semantic.fragment_identity` (`listener_id` + `stt_turn`) to replace the buffered fragment in place without creating a duplicate question.
- **Translate**: NEW produces a normal `question{server_translate: true}` row and starts translation once. REVISE does **not** re-translate or create a second row; it updates `_watch_copy_original[qid]` via the state's `line_id -> qid` map and logs `client_stt_revise_translate_kept`.
- **Removed lines**: logged only; non-destructive in v1.
