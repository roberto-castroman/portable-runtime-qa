# Portable runtime smoke test
Synthetic, isolated infrastructure test. No ValuApp source, credentials, user data, valuation rules or real reports.
Docker image runs Python 3, Node.js, SQLite and headless Chromium. At startup it generates a PDF from a fixed local HTML fixture and reports only booleans via /api/health.
This is not a production deployment. SQLite is intentionally temporary. The no-sandbox Chromium flag is used only for fixed trusted local HTML in this test; production requires a separate browser isolation review.
Run: docker build -t portable-runtime-qa . && docker run --rm -p 10000:10000 portable-runtime-qa
