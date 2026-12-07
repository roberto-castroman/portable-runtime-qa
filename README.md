# Isolated synthetic persistence qualification

This public repository contains generic infrastructure fixtures only. Never copy private ValuApp source, real users, passwords, images or reports here.

The container runs Python, Node and Chromium as a non-root user. It produces a fixed local synthetic PDF. Chromium's no-sandbox flag is limited to trusted generated HTML and is not an approval for browsing untrusted sites in the future application runtime.

At startup, one bounded suite checks PostgreSQL client TLS 1.3 with verify-full, commits and reconnects, binary integrity, rollback, and six atomic updates from two concurrent connections. Tables are confined to valuapp_qa. The existing fixture remains untouched.

When QA_S3_ENDPOINT, QA_S3_BUCKET, QA_S3_ACCESS_KEY_ID, QA_S3_SECRET_ACCESS_KEY and QA_S3_REGION are configured privately, it writes and reads three known fixtures (PDF, PNG and 64 KiB binary), verifies SHA-256, and checks anonymous access is denied. Credentials never enter responses or logs. HTTPS certificate validation and SigV4 path-style addressing are required. Only the private valuapp-qa bucket and approved Neon storage endpoints are accepted.

A first boot can prove write/read/privacy. Persistence requires a later, genuinely different boot_id, previously existing objects, and matching SHA-256 records committed to PostgreSQL on the earlier boot. Repeated GET requests to the cached result do not prove persistence. A missing object with a prior SQL manifest is an error and is not silently recreated.

Endpoints /api/health, /api/benchmark and /api/persistence return cached startup results; visitors cannot trigger workloads. Databases and objects are external; local SQLite remains an intentionally ephemeral fixture.

Run standard-library safety checks: python -m unittest -v test_persistence_qa
Build: docker build -t persistence-qa .
No provider test is considered passed by these local checks. Real provider credentials, two boot observations and billing/plan verification are still required before cloud qualification. Do not deploy or add payment details automatically.
