# DE-IM: employee-only pairing (opt-in)

This is a downstream source composition on Cumora `c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b` (`v0.18.10`). [README.md](README.md) remains the upstream/T02 source and dependency replay boundary. T02 and normal A02/G01 runs do **not** apply or enable this patch. The `.t02-cache/runtime` tree and fixture sources are inputs, never edit targets. This is not an upstream API, default product composition, demo, or deployment approval.

## Compose

1. Materialize the pinned upstream source and locked dependencies into a separate writable build directory. From that directory, `git apply --check --whitespace=error <WeyAi-DE>/de-im/patches/employee-targeted-pair.patch`, then `git apply <WeyAi-DE>/de-im/patches/employee-targeted-pair.patch`. Do not apply in `.t02-cache`. The patch does not require the G01 message-clock overlay; QA composes both to reuse the G01 fixture.
2. After the pinned native database schema is ready, apply `de-im/migrations/employee-targeted-pair.sql` to that same database with `psql -X -v ON_ERROR_STOP=1 -f <path>` using existing operator-side connection handling. Install it **before enrolling the eligible employee cohort**. Initial installation blocks pre-existing agents because a legacy `NULL computer_id` cannot prove they never had a device. The migration tracks placement changes/deletions from then on and keeps the enrollment reservation even when the native rows are later revoked or removed. No automatic legacy backfill or override is provided. Do not run on an existing deployment without a separately authorized rollout and backup.
3. Set **`DE_EMPLOYEE_TARGETED_PAIR=1`** in this built server process's environment (before importing the API router). When absent or not `1`, the route is not registered. When the scoped store is missing or fails, the route fails closed. Disable by removing the flag in the next authorized deployment; do not erase the ledger, rotate credentials, retry with a new request, or fall back to `/api/computers/pair`.

## Native contract

`POST /api/de/employees/:id/pair` uses the caller's native human **workspace owner/admin** session and exactly one explicit `X-Company-Id`. Platform admin identities cannot act even if they also have a workspace role. The workspace selected by the header must match the authenticated membership; there is no implicit default or fallback, and no outer DE tenant field in the body.

Send `Content-Type: application/json` with exactly these four unique string fields (4 KiB maximum before parsing, no compressed body):

```json
{"request_id":"operator-request-01","host":"employee-host-01","instance":"inst-employee-01","owner":"member-id"}
```

Each field, workspace ID, and target ID follows `[A-Za-z0-9][A-Za-z0-9_.-]{0,79}` without trimming or coercion. `owner` is the exact ID of an active human recipient in this workspace, not an email, display name, caller substitution, or agent. Cumora does not store a separate DE-profile owner policy: the caller must supply the previously approved member ID from DE's enrollment. `host` is a claim retained in the reservation, not host attestation, a destination, or a matching key. `instance` is the stable seat identifier for this workspace.

Only an active `kind='agent'` participant with a nonblank name and role and compatible unassigned state can pair. Existing assignments (including revoked, cloud or dangling), tracked prior assignments, incompatible engine/provider metadata, and ambiguous employee IDs are refused. One transaction rechecks and locks the relevant workspace, authority and employee rows, reserves the employee/request/instance, creates an **offline** native local computer and binds only this employee to the `claude` compatibility engine. The synthetic inventory name is `de-seat-` plus SHA-256 hex of the instance. It does not use the physical hostname. No adoption, starter team, chat, online announcement, existing-device update, or pairing code creation/rotation occurs. Provisioning does not imply the daemon is running. Native device/runtime auth is usable, but native lifecycle/admin actions are separate from this operation.

The sole success is `201` with exactly `companyId`, `employeeId`, `ownerId`, `computerId`, `instance`, `request_id`, and `deviceToken`. Use the device token as Bearer only at authorized native device routes (e.g. `/api/computers/me/agents`); never log, persist in evidence, or share it with the human. The reservation contains metadata only. The computer row stores the native digest, not the raw token. Responses are marked `Cache-Control: no-store`. Statuses: `400` invalid request (with standard `413`/`415` for body size/encoding), `401` no human session, `403` insufficient authority/invalid recipient, `404` absent route or employee, `409` already paired, prior placement, request/instance reuse or contention, `503` unavailable/commit outcome possibly unknown.

A committed request never returns another token. If the 201 is lost, inspect the already approved binding using an authorized read-only reconciliation path; a missing client receipt is not permission to create again. Before any manual recovery, reconcile request, employee, instance, and computer in the scoped ledger and native assignment; this endpoint does not recover the original token. Do not delete reservations after revocation, employee removal or an ambiguous response.

The responsible member, using **their own** native human session in the same workspace, separately calls `POST /api/conversations/direct` with `{"otherId":"employee-id"}`. Pairing does not open, post to, or otherwise modify any conversation. The operator session and device token must not substitute for the responsible member session.

## Isolated replay

From `D:/Project/Work/Wey-Work/WeyAi-DE` in Windows Git Bash:

```bash
python -B qa/validation/targeted-pair-im/run.py baseline # pinned upstream + existing G01 fixture only
python -B qa/validation/targeted-pair-im/run.py disabled # patch and SQL, route not enabled
python -B qa/validation/targeted-pair-im/run.py enabled  # patch, SQL and explicit route opt-in
```

The existing A02/G01 launcher makes a fresh loopback-only namespace with real PostgreSQL/Redis and real native synthetic sessions. The validation mounts the workspace read-only, does not load a personal store or `.env`, does not start a model, browser, or employee daemon, does not call the generic pair endpoint, and verifies its exact scope is gone afterward. It keeps only allowlisted test outcomes and source digests; HTTP bodies, session/device/runtime tokens and SQL credential material stay out of evidence.

This is a real HTTP route and SQL/readback check in the isolated pinned composition. It is not a customer rollout, installed daemon, live network failure reproduction, device/host attestation, model inference, or proof of the outer DE deployment/recovery workflow. See [retained results](../qa/validation/targeted-pair-im/receipt.json).
