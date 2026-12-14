# 0003. The Watch keeps chunked AAC files

## Status

Accepted 2026-12. Supersedes [0002](0002-watch-capture-phone-persist.md) for the
Watch side; 0002's phone-side rules (persist file ≠ History, Save / Don't save, the
cloud drain staying on the phone) still stand.

Prerequisite for N3-03: **this ADR's PR must be approved before N3-03 starts.** The
implementation belongs to P3 (watchOS recorder, N3-03) and P3 (transfer/ingest,
N3-04). This ADR is documentation only: it changes no runtime, no P1 listing copy and
no Watch code.

## Context

[0002](0002-watch-capture-phone-persist.md) made the iPhone the only durable client:
the Watch streamed 16 kHz PCM16 to the phone over `WCSession` with a bounded 128 KiB
(~4 s) in-memory buffer, and the rule was "the Watch does not keep recording files".
Disconnect or a full buffer paused the capture, and the user resumed the same phone
session. One consequence was written into 0002 explicitly: **offline Watch recording
without a reachable iPhone is not a product promise.**

That trade-off does not survive contact with how the Watch is used. A wrist-down
meeting, a walk without the phone, or a phone that is charging in another room are
normal. When the 4 s buffer fills, the user loses audio from before they notice the
notice. PLAN_NATIVE decision **O5** resolved this in favour of on-watch files
("The Watch stores chunked files", P3 / N3-03), and P3 is the first Watch
implementation that is not a port of the React Native bridge (`WatchPcmStore`,
`WatchSendBuffer`, `WatchPhoneSession`), so the 0002 rule can be replaced instead of
patched. This ADR records the replacement decision, its storage budget and its
failure behaviour.

## Decision

### 1. Offline Watch recording is a product promise

The Watch records on its own: no iPhone, no network, no reachable peer required to
start, continue or finish a recording. The promise is bounded and it is stated in
three numbers:

- **60:00 per session** — the same cap as the phone meeting recorder, so Watch and
  phone sessions cannot disagree about length. At exactly 60:00 the last chunk
  closes on the boundary, exactly one `final` boundary is written, and capture
  stops.
- **64 MiB of unacknowledged audio** — the app-wide Watch budget for chunks the
  phone has not yet acknowledged (see §4).
- **7 days** — how long an unacknowledged chunk is kept after its session ends.

Inside those bounds the watch never drops audio to make room. Outside them the
user is told what happened; nothing is deleted silently.

### 2. One-minute AAC chunks plus a durable manifest

- Capture rotates into **one file per minute**, mono AAC (`.m4a`), 16 kHz, 32 kbps
  — the same shape as the phone's `exportAAC` output (N1-08), ≈240 KiB per chunk,
  ≈14 MiB for a full 60:00 session.
- `End` closes a short tail chunk (e.g. 125 s → two minute chunks + a 5 s tail) and
  marks exactly one boundary as `final`.
- A **manifest** is the single source of truth about what exists on the watch. Per
  session it holds `sessionId`, the session's start time, `finalSeq` (once known),
  `truncated` (empty, or `storage-cap` / `expired`), and per chunk `seq`, `bytes`,
  `sha256`, `state` (`open` / `finalized` / `acked` / `expired`). It is written and
  flushed **before** a chunk is advertised, so a relaunch can tell an interrupted
  write (never advertised, discarded) from transferable audio (finalized).
- Manifest and chunk files live in app-private `Application Support`, not `Caches`,
  so the OS cache purge does not silently remove sessions.
- The open chunk is never sent. Only finalized chunks are transferable.

### 3. Transfer envelope

`WCSession.transferFile(file, metadata:)`, one file per chunk, with metadata of
exactly four keys:

```json
{ "sessionId": "…", "seq": 3, "sha256": "<lowercase hex of the file>", "final": false }
```

`final: true` marks the session's last sequence; it is the only signal the phone
needs to know a session is closed. `seq` starts at 1 and is contiguous per session.
The digest is computed over the file bytes actually sent, so a resumed or retried
transfer of a different byte range cannot pass.

Acks travel back on a durable channel (`transferUserInfo`), not only on
`sendMessage`'s reply handler: the reply handler needs a reachable, foregrounded
peer and an ack that only exists in a reply is lost when the phone app closes. A
`sendMessage` reply may be used as a fast path, never as the only acknowledgement.

### 4. Phone ingest: checksum, idempotent, order-independent

The phone keys everything by `(sessionId, seq, sha256)` and treats arrival as a set,
not a stream:

1. **Verify** the received file's `sha256` against the metadata and against the
   manifest entry. Mismatch → the chunk is discarded, not stored, not acked; the
   watch is asked to re-send that `seq`.
2. **Store** the verified file under the session directory, then flush, and only
   then send the ack `{sessionId, seq, sha256}`. An ack therefore always means
   "durably on the phone".
3. **Duplicates** — a second delivery of the same `(sessionId, seq, sha256)` is a
   no-op: no second copy, no second History row, the same ack is re-sent. A
   *conflicting* digest for an already-verified `seq` loses to the stored copy (the
   stored one was verified first), is discarded and counted, never overwrites.
4. **Out of order** — any order is accepted. Completeness is computed against
   `finalSeq`: the session is complete when every `1…finalSeq` is stored and
   verified. Missing sequences are re-requested by `seq` list.
5. **Reassembly** happens once, at the end: chunks concatenated in `seq` order into
   one `.m4a`, then a History row with `source: watch` enters the same report queue
   as a phone recording (N3-04). Chunks are never transcribed individually.
6. **Retries and duplicates are the normal case.** `transferFile` re-delivers after
   a peer becomes reachable, after a background relaunch, and after a crash between
   write and ack. Every one of those is absorbed by rules 3–5; ingest is idempotent
   by construction, not by a session-level "already imported" flag.

### 5. Retention: delete only after a durable phone ack

- **Normal cleanup.** A chunk file and its manifest entry are removed **only** when
  a matching ack `(sessionId, seq, sha256)` arrives. This is the only deletion path
  that is not a documented exception to §1's promise.
- An ack for an unknown `seq`, a mismatched digest, or an already-deleted chunk is a
  **no-op**. Duplicate acks cannot delete a second chunk, and a stale ack from an
  earlier session cannot reach another session's audio.
- Once acked, a chunk is gone from the watch; a later re-request for that `seq` is
  answered "not present", and the phone's stored copy is the answer. The phone is the
  durable owner after the ack, as in 0002 — only the *pre-ack* custody moved.

### 6. Two distinct exceptions: the storage cap, and expiry

These are different events with different outcomes and different records. Neither is
silent.

**Storage cap (space pressure, 64 MiB app-wide while offline).**

- Checked before each rotation, and against free volume space (capture does not start
  below 64 MiB of free space).
- On reaching the cap: **capture stops at a chunk boundary**, the open chunk is closed
  and finalized, `final` is set, and the manifest records
  `truncated: "storage-cap"`. The Watch UI says storage is full and recording stopped;
  the already-recorded chunks stay exactly where they are.
- A new Start while at the cap is **refused** with the same message. The cap is not
  resolved by deleting unacknowledged audio — it is resolved by the phone acking
  (freeing space), by the user deleting a transferable session from the watch, or by
  expiry (§ above).
- The phone, once it connects, gets a truncated session that is complete up to
  `finalSeq`; it reports the truncation instead of pretending the meeting was whole.

**Expiry (time, unacknowledged only).**

- A chunk the phone never acknowledged expires **7 days after its session's last
  write**. Expiry deletes the chunk file and writes a **tombstone** into the manifest
  (`seq`, `bytes`, `sha256`, `reason: "expired"`), kept for 30 days or until the phone
  acks that `seq`.
- The tombstone is what keeps "silent" impossible: on the next connection the phone
  learns that `seq` will never arrive, marks the session `incomplete`, shows "部分音频未
  传输" (not transferred) in History, and does **not** quietly transcribe a gapped
  recording as if it were whole. A session with an expiry gap is never enqueued for a
  report automatically.
- Acked chunks are never subject to expiry; the normal path already removed them.

### 7. What is not in this decision

- No new nod-web runtime, endpoint, P1/listing copy or Watch code here. Transfer and
  phone ingest are N3-04; the recorder, manifest, cap and non-silent expiry are
  N3-03. The legacy Watch PCM shard path in this repo (`WatchPcmStore`, 32 MiB
  budget, live streaming to the phone) is untouched by this ADR and is not revived by
  the native app.
- Server retention, consent and deletion caps stay with PLAN_NATIVE §10 and the
  S-01 / S-04 tickets. This ADR only moves the *pre-ack* custody to the watch.

## Trace: the five cases

| Case | What happens | Storage outcome |
| --- | --- | --- |
| **Disconnected recording** | Watch records with no iPhone and no network. Chunks rotate every minute; each is finalized and written into the manifest before it is advertised. The open chunk stays open. | Watch grows ≈240 KiB/min; phone and cloud hold nothing. At 60:00 capture stops on the boundary with one `final`. Nothing is deleted, nothing is dropped for space. |
| **Reconnect** | `WCSession` becomes reachable. The watch queues every finalized, unacked `seq` of that session in ascending order via `transferFile`, with `final` on the last one. | Watch keeps every queued chunk until its ack; the open chunk is not queued. Phone stores verified chunks as they land; no session row yet unless `finalSeq` is known and complete. |
| **Duplicate transfer** | The same `(sessionId, seq, sha256)` arrives twice (retry, background re-delivery, crash between write and ack). | Second copy is a no-op: no second file, no second History row, the same ack re-sent. Watch deletes the chunk on the first matching ack; a re-delivery after that deletion is answered from the phone's stored copy, not re-uploaded. |
| **Phone acknowledgement** | Phone wrote the chunk, flushed it, verified the digest, then sent `{sessionId, seq, sha256}`. | Watch deletes exactly that chunk file and manifest entry. Matching is strict: wrong session, wrong digest, unknown or duplicate `seq` → no-op, so one ack can never delete a second chunk. The phone is now the durable owner of that chunk. |
| **Cap reached** | 64 MiB of unacknowledged audio, or free volume space below 64 MiB. Capture stops at a chunk boundary, tail finalized, `final` set, manifest `truncated: "storage-cap"`, UI says storage is full. | Recorded chunks are kept as-is; a new Start is refused; nothing is evicted to make room. Space returns only by phone acks, an explicit user delete, or the 7-day expiry. Later expiry writes tombstones → phone marks the session incomplete and shows "部分音频未传输" instead of enqueueing a gapped report. |

## Consequences

- **0002's Watch rule is retired.** "The Watch does not keep recording files" no
  longer holds; the watch holds files until the phone has a durable copy. The phone
  remains the durable owner after the ack, and 0002's phone-side decisions (persist
  file ≠ History, Save / Don't save, `pcm_drained` not gating the Watch UI) are
  unaffected.
- **Offline Watch recording becomes a product promise**, bounded by 60:00 per
  session, 64 MiB app-wide of pre-ack audio and 7 days of retention. Support and
  copy may state exactly those bounds; nothing wider.
- **A new failure mode is named and handled**: storage full while offline stops the
  recording instead of losing the beginning of it, and expiry is recorded as
  tombstones so the phone can show an incomplete session rather than a whole one.
- **The Watch now owns code that can corrupt a recording** (rotation, manifest,
  recovery). N3-03 therefore carries the interrupted-rotation, duplicate-ack and
  cap-while-offline tests; the manifest is authoritative, so a partial file can never
  be advertised.
- **Transfer volume grows** versus a live stream: a 60-min session is ~14 MiB of
  chunks queued at once. The watch queues a small window of transfers and refills it
  as acks land rather than pushing all 60 files at once; the exact system-side limit
  on pending `transferFile` transfers is `[unverified]` here and is tuned in N3-04.
- **Battery and thermals for 60 min of wrist-down capture are unproven.** N3-03's
  third AC (sustained capture, playable audio) is a real-Watch check after
  TestFlight; until Boss reports it, this ADR promises the behaviour, not the
  measured endurance. `[unverified]`
- **OS eviction risk is reduced, not removed.** Chunks live in `Application Support`
  so ordinary cache purges do not touch them, but iOS can still reclaim app storage
  under device pressure; the manifest makes such a loss visible (missing file vs
  recorded entry → session incomplete) instead of silent.
- **N3-03 is gated on this ADR's PR approval.** N3-03 must enforce exactly these
  numbers and these deletion rules; a change to the chunk length, the caps, the
  envelope keys or the expiry rule is a new ADR, not a code-level tweak.

## References

- [0002](0002-watch-capture-phone-persist.md) — superseded for the Watch side.
- PLAN_NATIVE (this repo's planning document lives outside it as
  `native-1205/PLAN_NATIVE.md`): §P3 / **N3-03** (recorder), **N3-04** (transfer and
  phone ingest), §6.4 idempotency ("Watch: chunks are keyed by `(sessionId, seq,
  sha256)`"), §11 decision **O5**, §11.5 **S-05** (this ADR).
- Legacy Watch path in this repo, for prior art only: `ios/App/WatchApp/WatchPcmStore.swift`,
  `WatchSendBuffer.swift`, `WatchPhoneSession.swift`, `WatchRecorder.swift`.
