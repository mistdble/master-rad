# Phase 3 validation — 2026-11-06

Development backend 0.4.0, built on thesis core commit
f55aeb714c9505b575a4890df9b2992222f13563. Core algorithms and historical results were
not changed. This document records executed checks, not production certification.

| Check | Observed result |
|---|---|
| PostgreSQL 18.6 backend tests on Windows/Python 3.12.13 | 83 passed, 31.20 s |
| SQLite backend tests on the same machine | 82 passed, 1 PostgreSQL-specific check skipped, 18.31 s |
| Original thesis regression tests | 228 passed, 11.30 s; live tests excluded |
| Real model smoke through API, queue, budget adapter and reply drafts | Two synthetic SR/EN cases, four model calls, both reached awaiting_review and test approval |
| Model usage in that smoke | 2,827 input / 920 output tokens, estimated 0.002318 USD including cache pricing; not an invoice |
| Conservative budget reservation in that smoke | 0.08 USD, intentionally not refunded |
| Backup/restore | Custom PostgreSQL dump restored to a separate temporary DB; fingerprints of all rows in all 16 public tables match |
| Abrupt worker exit and recovery | Tested with real child-process exit and bounded lease/retry; stale results rejected |
| Personal Outlook cache | Windows DPAPI encrypted roundtrip tested; account binding/refresh tested with a fake MSAL application |
| Microsoft Graph intake | Mock transport tests: read-only requests, dedup, atomic cursor/queue writes, pagination forms, limits and errors |
| Actual Outlook sign-in/mailbox | Not yet verified; requires our registered Microsoft app and user consent |
| Local Docker build | Not executed: Docker was not found on local PATH |
| CI / container execution | See pull-request Actions results; prepared workflow must actually pass before claiming this verified |

One Starlette/AnyIO deprecation warning remains in local tests. No outgoing emails
were sent. Live model inputs were synthetic; no customer mailbox data was submitted.
These small tests do not establish accuracy on real business messages or shared
Microsoft 365 mailbox permissions. UI/dashboard is Phase 4.

Local machine evidence is retained in the workspace reports/faza-3 directory.
It is intentionally not copied wholesale into this source repository: database
dumps, credentials, token caches and raw mailbox data stay excluded. CI produces
its own JUnit artifacts.

Remaining before a real pilot: actual Outlook sign-in and intake, business/shared
mailbox permissions where applicable, agreed rules and data from a customer,
production HTTPS/rate limits, operational monitoring and backup/retention policy.
The API exposes no sending operation; future outbound delivery requires its own
approval/version and idempotency tests.
