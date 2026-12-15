# Pinned Cumora retirement writer — isolated, default-off seam

Scope: one synthetic, already targeted-paired local seat, its approved active
recipient and distinct management user, its original direct DM, and **no
non-direct membership**. The project bootstrap, default Docker target, stop
proof and helper are not changed. This is not production enablement.

Acceptance: run the existing Cumora DELETE handlers with split real PostgreSQL
logins. A setup-only authority commits a durable fence before the protected
requests. Only an isolated Unix listener/process receives that attempt's
server-side lease material; ordinary listeners and browser headers never obtain
it. Both routes still run native human/company-role checks. The database
requires the exact attempted request/grant, live pinned authority, native update
shape and ordered stage; verification includes independent full-row/readback
comparisons. Group seats are refused rather than stripping native group behavior.

Files in this directory define the source overlay and the database additions;
`qa/validation/docker-departure-native-route/` is the only composition/runner.
Keep `../guard.sql` unchanged: it grants no host proof and is applied only to a
new disposable schema. No shipping toggle, lease reset or proof issuer is added.

## Updated result — default remains off

The next candidate retains the native assignment rotation and validates its after-trigger final row plus pinned successor at commit. See the [separate native write observations and original process exits](../../../qa/validation/docker-departure-native-route/rotation-review/README.md). It proved the two native writes and quote retention in isolation, NOT executor admission, host cleanup, or a production fence. The older failure below is historical.

## Historical first blocker — do not replay

The retained [native route receipt](../../../qa/validation/docker-departure-native-route/native-retirement-seam.json)
reached both **real** handlers on the pinned Express router and real PG16. The
private device DELETE returned `200`; an independent SQL session saw revoked,
offline, null credential and exactly one completed operation with its outbox
event. Native roster omitted the device and device auth returned `401`. The
private agent DELETE returned `500`. The runner stopped at that point; no
second DELETE, rehire/readback after that failure, crash test, or helper proof
was attempted. A `500` is not a claim of zero effects. This candidate must not
be used to issue a live-fence/stop attestation. The refused HTTP and direct
write controls, pending stage semantics and cleanup are in that receipt.

**First incompatible native transition:** the frozen five-table predicate
preserves assignment identity, but pinned migration
`server/src/db/migrations/0008-agent-provider-profile.ts:8–28` intentionally
rotates `participants.runtime_assignment_id` on `departed_at` change. The
fixture admits with the original generation and the deferred `de_native.complete`
rechecks that same generation. PostgreSQL executes same-kind triggers in
name order: `de_retire_guard` runs before `participants_runtime_assignment_rotation`,
so comparing `NEW` in the frozen BEFORE trigger is not a final row-integrity
check. The final assignment pin therefore clashes with native off-boarding;
this is a source-backed incompatibility, not a server SQLSTATE recovered
from the generic `500`. Do not suppress the rotation, grant the runtime
assignment column to the worker, drop the deferred check, or accept an arbitrary
new generation. A next candidate must independently enforce and record the
specific old → native-trigger-generated new transition, verify the complete final
row, and show the prior runtime credential cannot be restored or replayed.

## Writer review at `c9dab4ae53ef2f8169cbbbf11977f0900ab54c0b`

| Path | Treatment and boundary |
|---|---|
| `/api/computers/:id` → `registry.ts:1444` | Unchanged native SQL; fixture moves its exact offline event into the writer transaction. Plain public/default branch still calls the upstream function as before; the sibling control passed. `resolveDevice` cold auth writes `last_seen_at`, so a GET can be rejected by the DB fence; warm auth and heartbeat/runtime job writers were not qualified. |
| `/api/agents/:id` → `router.ts:3216–3300` | Native off-board locks the participant, removes non-direct memberships, refreshes projections, writes the tombstone and enqueues a roster event. This fixture admits only the original single DM; no group write privilege, no cluster PVC deletion from its lane. Group semantics, cache invalidation in other processes and outbox delivery are not qualified. |
| Rehire/placement and pair/repair/rotation | Frozen participant/device guards cover protected DML and the pair/prior-placement tables get pin guards. Targeted-pair receipt ties owner, workspace, employee, actor, computer, instance and original pair request to live binding; not equivalent to admitting a replacement or proving host identity. Rehire HTTP after successful departure was not reached. |
| User, human participant, roles, sessions | Live native authentication still resolves the Bearer through ordinary PG; only a private-socket request can receive fixture lease context. Database rechecks the exact bound management and recipient sessions, distinct users, current workspace ownership and roles, active human membership, no suspension/deletion or DB platform-admin flag. Runtime allowlist configuration is unset here, not a production review. Successful native auth touches `sessions.last_used_at`; other session security changes, suspension and protected role changes are denied. Sessions/cross-tenant writes are not exhaustively qualified. |
| Non-HTTP writers, DDL/maintenance | Separate non-owner/no-superuser logins, no role membership in migration owner, no PUBLIC database TEMP/CONNECT or schema CREATE in fixture. Direct ordinary DML, TRUNCATE, trigger DDL, SET ROLE and replication flags were tested against their real role privileges. PostgreSQL superuser, object owner, daemon/OS root, backups/restores and migration authority are trusted/out of scope, not fenced. |
| Outbox/history and jobs | Durable exact event shape is gate-checked; fixture deliberately does not start scheduler, outbox drain, websocket fanout, runtime daemons or model calls. A production outbox worker needs a design allowing exact delivery bookkeeping without permitting arbitrary protected payload rewrites. Related tables (e.g. counters, reactions, reads/mutes, polls, queued jobs) and asynchronous effects need explicit scoped review. Native and SQL history before the failed agent stage was verified; after that stage it was not. |

The prototype is seat-scoped, not an administrator-wide pause. The lease is
committed in PostgreSQL, independently authenticated from native request
inputs, bound to the transaction/backend, and one receipt per stage is required.
Expiry denies new privileged writes and does not disarm protection. Crash/handoff
semantics outside the disposable container, host stop lease, Redis/runtime
side effects and the immutable signed helper grant remain separate, unmet gates.
