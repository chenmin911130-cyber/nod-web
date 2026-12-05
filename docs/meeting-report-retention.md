# Meeting report retention

Baseline: S-01 `6c2d49f`, S-02 `879ae62` (branch `feat/native-s-04`). This branch is
local: it changes no deployed configuration, no cloud resource and no scheduler.

Lifecycle in one line: audio exists only until transcription finishes, server text
exists only until the owner acknowledges it, and every external deletion that has been
decided is persisted before it is attempted.

## Post-transcription cleanup (R2 hard gate, vendor attempt, then the report)

Order of operations on the report path is unchanged: the transcript is committed first,
cleanup runs second, the report LLM runs last.

No phase holds a job row lock across external I/O. Each decision and each write uses its
own short transaction; the provider call, the cleanup drain and the report LLM run outside
any transaction. A slow vendor or a slow model therefore cannot block a cancel, an ack or
an account deletion on the same job, and every write is re-validated against the current
state (`transcribing` for the transcript, `writing` for the report) so a cancelled,
expired or deleted job is never overwritten. The trade-off is that two concurrent polls of
one `writing` job can both call the model; the first result wins and the second write is
discarded.

The cleanup step itself is now durable and split in two:

1. **Decide under the job lock.** The job's R2 prefix (`tmp/meeting-audio/{uid}/{jobId}/`)
   and its provider reference are written to `meeting_cleanup_queue` in the same
   transaction as the transcript commit. Enqueueing the same item twice is a no-op
   (`UNIQUE(kind, target_hash)`), so duplicate completion, a duplicate webhook and a
   repeated poll cannot produce two deletes or two reports.
2. **Drain outside the lock.** External calls never run while a job row is locked, so a
   vendor timeout cannot block acknowledgement or cancellation on the same job.

Then two different gates apply:

- **R2 is a hard gate.** The prefix must be listed empty before the report LLM is called.
  If the prefix is not empty, the endpoint returns 503 and the job stays in `writing`;
  the next poll, callback or sweep retries. A poll retries the local prefix delete
  immediately, because that delete is idempotent and cheap.
- **Vendor deletion is attempted, not gated.** If `provider.delete(ref)` fails, the
  attempt is counted (`vendor_delete_attempts`) and the queue row keeps its retry time,
  but the report is still generated from the transcript already on the server.
  `vendor_deleted_at` records positive confirmation only.

Provider deletion tolerates an already-absent reference, so a crash after the vendor
accepted the delete but before the queue row was removed only costs one repeat call.

AssemblyAI distinguishes the final transcript artifact from the audio it ingested. The
DELETE request starts the vendor's deletion process; API acknowledgement is not proof of
physical purge. The S-01 meeting path sends R2-presigned audio or a direct upload URL to
the transcription endpoint. Other audio flows are out of scope.
Sources: [AssemblyAI data retention](https://www.assemblyai.com/docs/data-retention-and-model-training)
and [Delete transcripts](https://www.assemblyai.com/docs/pre-recorded-audio/delete-transcripts).

## Durable cleanup queue

`meeting_cleanup_queue` (defined in `server/meeting_report.py` on the shared `Base`) is
the only scheduler for external deletion. It has **no foreign keys** to `users` or
`meeting_report_jobs`, because it has to outlive both.

| column | meaning |
| --- | --- |
| `kind` | `r2_prefix`, `vendor_ref` or `ref_tombstone` |
| `provider` | transcription provider name for a reference |
| `target_enc` | reference or prefix, encrypted with `server/secret_box` |
| `target_hash` | unique together with `kind`; hashes the target (plus a salt for deliberate re-scans) |
| `job_id` | tracing only, no cascade |
| `token_hash` | tombstones only: SHA-256 of the job's webhook token |
| `attempts`, `retry_at`, `lease_until`, `created_at` | retry and fencing state |

Rules:

- A row is deleted only when its cleanup is confirmed.
- Failures back off exponentially from one minute to a one-hour cap. The exponent is
  clamped before it is applied, so a corrupt attempt count cannot build a huge integer.
  Items are never dropped for being old.
- Logs carry the item id, kind and attempt count (plus an exception class name) only —
  never a reference, prefix, transcript or URL. The target is stored encrypted for the
  same reason: the queue is not a second readable copy of the data.
- `Job.vendor_delete_attempts` / `Job.vendor_deleted_at` remain as a per-job audit while
  the job row exists, but they no longer schedule anything. The queue owns scheduling,
  which is why account removal cannot lose a pending delete.

### Claiming and finalising (fencing)

Claiming an item is a single conditional `UPDATE`:

```sql
UPDATE meeting_cleanup_queue
   SET lease_until = :now + 120s, attempts = attempts + 1
 WHERE id = :id
   AND (retry_at IS NULL OR retry_at <= :now)
   AND (lease_until IS NULL OR lease_until <= :now)
```

Only a claim that changes exactly one row proceeds. The new `attempts` value is the
fencing token: the worker commits the claim, makes the external call, and then either
deletes the row or sets a new `retry_at` with `WHERE id = :id AND attempts = :token`. A
worker whose lease expired therefore cannot delete or re-schedule a row another worker has
since claimed. Two concurrent drains of the same item make one vendor call, not two.

Resulting job fields are written back with sparse conditional updates
(`... WHERE id = :job_id AND provider_ref = :ref AND vendor_deleted_at IS NULL`) and 0
changed rows is a valid outcome once the account is gone. A provider reference that comes
back from `submit` but cannot be stored (the row was deleted by an account removal) is
queued as a `vendor_ref` item instead of being orphaned at the vendor.

## Late references and tombstones (48-hour residual risk)

An account removal can delete a job row while a claimed provider submission is still in
flight. The job row then carries no reference, so the deletion cannot be queued yet.

For that case `delete_user_data` leaves a `ref_tombstone` row holding the job id and
`SHA-256(webhook_token)`. If a callback arrives for a job that no longer exists:

1. the tombstone is looked up by job id and the supplied token is checked with
   `hmac.compare_digest`;
2. the reference is queued as a `vendor_ref` item and drained best effort;
3. the tombstone is deleted and the endpoint returns `{"ok": true}`.

No matching tombstone is a 404. Tombstones expire after 48 hours (removed by the
maintenance drain). **Residual risk:** a callback arriving more than 48 hours after the
account was removed has no durable link, so the vendor keeps that transcript until its own
retention window ends. The window is bounded and documented rather than silent. The R2
lifecycle backstop below covers the storage side of the same gap.

## Report delivery acknowledgement

`POST /api/meeting/reports/{jobId}/ack` is owner-scoped. It clears the original device
text, the transcript and the report in one transaction and keeps the job terminal plus
the metering row. It returns 409 until the report is ready, and repeats succeed. Because
the state stays `ready`, a late webhook or poll cannot rewrite the report afterwards.

The response is `{"ok": true}`; `tests/fixtures/meeting_report/ack.json` is that body.

## Owner cancellation

`DELETE /api/meeting/reports/{jobId}` commits the cancellation, clears the local text and
enqueues the audio cleanup in one transaction, then drains as best effort and returns
`{"ok": true}`. The cancellation is committed before any external call, so a timeout
cannot revive the job, and the endpoint does not fail when the vendor is down. Repeating
the DELETE drains again. `tests/fixtures/meeting_report/cancel.json` is that body.

## Inline drains are scoped to what the caller queued

`drain_cleanup_queue` takes an optional `item_ids` list. Account removal and tombstone
adoption pass the ids of the rows they have just queued and drain exactly those; they never
walk the shared queue, so one account's deletion cannot delete another account's pending
references. Scoped drains also skip the global tombstone expiry, which belongs to
maintenance passes.

## 24-hour audio expiry

Audio expires 24 hours after creation in every state. The audio stage of the sweep only
*queues* cleanup (it makes no external call) and stops processing for jobs that were still
`awaitingUpload` / `uploading` / `transcribing`. The queue drain stage performs the actual
deletes. `Job.source == 'audio'` is a top-level filter of that query, so a cancelled device
job — which has no audio — is never selected even if another stage left
`audio_deleted_at` unset; jobs with nothing to delete are marked clean so they cannot be
re-selected forever.

## Seven-day unacknowledged text expiry

Server text expires seven days after the job was created (the stable server timestamp, not
the last update). A bounded pass clears device text, transcript and report and disables
scheduled report retries. Ready reports stay terminal; unfinished jobs whose text expired
cannot regenerate it. Failed jobs are reduced to metering fields plus the terminal error:
`charged_at`, `duration_s` and the provider reference needed for audio cleanup survive.

## Startup, request hook and the sweep budget

- **Startup:** one bounded sweep runs during the report router's lifespan before queued
  reports resume. It is capped at 5 seconds so a slow vendor cannot delay boot; anything
  still running is left to finish in the worker thread, which is safe because every item
  is fenced.
- **Request hook:** the sweep is triggered by a router-scoped route class on the report
  routes only, after the response has been sent, at most once per minute per process. This
  is deliberate: it keeps the maintenance hook inside `meeting_report.py` so `server/app.py`
  is not touched by this ticket. Unrelated site requests never trigger it.
- **Budget:** the default `sweep_expired(limit=50)` splits a fixed budget of 15 text
  expiries, 15 audio-enqueue passes, 10 queue drains and 10 Apple-revoke retries
  (`commerce.retry_apple_revokes`, imported lazily). Smaller limits scale those shares.
  Each stage is isolated: one failing stage never stops the others, and a failed pass does
  not change any response.

No separate scheduler and no new cloud resource is introduced.

## Account deletion

`delete_user_data(user_id)` calls `meeting_report.purge_user_meeting_data(user_id)` before
it removes any row. In one committed transaction that helper:

1. locks every `MeetingReportJob` the account owns;
2. queues a `vendor_ref` for each known reference, and a `ref_tombstone` for an audio job
   that was submitted but never got its reference back;
3. queues `r2_prefix` items for `users/{uid}/` and `tmp/meeting-audio/{uid}/`, plus a
   second, delayed `tmp/meeting-audio/{uid}/` scan (distinct `target_hash`, retried once a
   presign TTL has passed) because a presigned upload issued just before the delete can
   still land;
4. deletes every job row for that account.

It then drains those items best effort — only the items it just queued. A vendor or
storage outage cannot block the deletion and cannot lose the retry: the queue rows are
already committed, and the queue is not tied to the account. The helper never raises into
the delete request, and it is the single owner of the `users/{uid}/` and
`tmp/meeting-audio/{uid}/` cleanup (the delete path calls no `delete_prefix` of its own, so
a storage error cannot turn a committed deletion into a 500).

## R2 lifecycle backstop (release owner, manual)

The durable queue is the primary mechanism. As a backstop, the designated release owner
must configure and independently verify a **1-day object lifecycle expiry on the
`tmp/meeting-audio/` prefix** in R2. This branch applies no cloud configuration and does
not read or assert the rule; it can only be confirmed in the Cloudflare dashboard by the
release owner, and that verification is what protects against a sweep that never runs.

## Still open

- Deploying and verifying this branch on PostgreSQL and Linux; the local evidence is
  macOS + SQLite only.
- The one-day `tmp/meeting-audio/` lifecycle rule above (manual, release owner).
