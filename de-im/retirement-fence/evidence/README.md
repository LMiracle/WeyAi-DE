# PostgreSQL native-fence evidence seam

**Authority:** isolated validation only. No dispatcher, native DELETE, employee process, host stop/readback, Docker backing receipt, or production signer is part of this lane.

## Bounded implementation and acceptance

1. Install the existing guard and native isolation SQL in a new private PostgreSQL instance. The new SQL coordinator wraps the original arm under a transaction-length `EXCLUSIVE ... NOWAIT` on the enumerated native relations, binds its DB-generated one-shot lease/epoch to the original admission digests, and records native/guard tuple identities. PostgreSQL supplies realm identity and the committed transaction's timestamp. Roles are separate: fixture owner, restricted issuer, read-only origin, short capture, native worker, ordinary application.
2. A trusted reader verifies the original controller ticket against independently supplied immutable snapshot/grant/action and admission pins. Only the reader's two fixed DB queries are used, over an operator-pinned connection. Separate read-only origin lookup and fresh, immediately failing capture compare live catalog/roles, original tuple identities and current native scope/pins. Capture briefly conflicts with writers and DDL on enumerated relations. The locks do not survive return and neither call starts a native operation.
3. An in-process ephemeral signer emits only a non-product evidence DTO. A reader challenge signs the exact origin-envelope SHA-256, never arbitrary caller bytes. Retained `receipt_sha256` in the existing production protocol remains the separate privileged host's frozen backing; it is not a native row hash or the new origin envelope. Unknowns are unconditional blockers, not override flags.

| Case | Oracle |
|---|---|
| A | Real committed arm; origin role/ACL and backend provenance; distinct fresh capture; canonical signed non-product DTO chain |
| B | Active transaction writing same protected relation obstructs arm and capture; no positive response; guarded ordinary write after arm denied |
| C | Foreign exact ticket/binding/host/request/grant/realm/epoch not accepted; replay under fresh challenge and tampered envelope rejected |
| D | DDL/catalog role drift, changed admission pin or deleted/replaced retained origin refused; no raw tokens or arbitrary content emitted |
| E | Postcondition: native operation table remains empty; only the uniquely labelled scratch PG container was started and removed; raw stdout/stderr and actual exit are retained |

The DB reader exposes only fixed projections: no session/hash-of-token values, credentials, chat history, arbitrary SQL, or general signing API. The admission digest covers the actual native owner/manager, pairing request, runtime assignment and session pins; the exact grant is also hashed separately. The caller must supply a private enrollment and an authenticated query transport, not caller-selected URLs/credentials. The fixture's Unix socket uses SCRAM for both observation principals. The catalog fingerprint is checked against independently enrolled installation metadata, not a complete writer inventory. A physical clone can preserve system identifier/database OID, so transport identity and host custody are still separate requirements.

Database commit/read/expiry ordering uses the PostgreSQL clock. Challenge issue/response receipt ordering uses the verifying host clock in the same challenge exchange. The signed observation carries both values explicitly; it does not compare absolute timestamps across the Windows host and container VM, which exhibited clock offset. Never adapt this DTO to the production physical stop chronology.

No proof of complete native writer coverage (including unenumerated jobs/DDL or privileged users), issuance after physical stop, lease continuity, or daemon/host backing custody is asserted. No output matches the production fence or stopped-proof formats. The **next production blocker** is a privileged, non-cooperative guard covering all writers and holding the same lease across stop, helper exit, and independent readback, including exact daemon/backing custody. See the [recorded isolated run](../../../qa/validation/docker-departure-fence-evidence/README.md).
