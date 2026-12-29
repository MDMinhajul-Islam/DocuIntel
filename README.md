# DocuIntel | AI-powered document intelligence

A runnable, local-first financial document processing and reconciliation system. The operator uploads a batch, a separate worker extracts evidence-backed invoice records, deterministic checks flag exceptions, and a React workspace enables source review, corrections, cross-verification and search.

**Release status:** tested assignment MVP / production-oriented foundation, not certified for unattended financial posting or enterprise deployment. Synthetic benchmark results and unresolved risks are documented in [evaluation](docs/evaluation.md) and [release readiness](docs/release-readiness.md).

## Quick start (Docker)

Prerequisites: Docker Engine + Docker Compose v2.

```bash
cp .env.example .env
# Generate a unique workspace token; paste it into DOCUINTEL_TOKEN in .env.
python -c "import secrets; print(secrets.token_urlsafe(32))"
docker compose up --build
```

Open **http://127.0.0.1:8000** and enter the token configured in `.env`. Open API documentation at **http://127.0.0.1:8000/api/docs**. Upload the files in `fixtures/` (not the JSON label file). The app binds only to localhost in Compose. Stop with `docker compose down` (data persists in the named volume). The compose configuration is provided but was **not executed** in the available environment because Docker was absent.

Workers can be scaled on a single machine using `docker compose up --scale worker=2`; SQLite permits concurrent readers but serializes writes, so benchmark your workload.

## Quick start (native Linux / WSL / macOS)

Prerequisites: Python 3.12, Node 24 or compatible with Vite, Git, Tesseract OCR and English language data. On Ubuntu/WSL:

```bash
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-eng fonts-dejavu-core
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
```

Set matching environment variables in **both** terminal sessions (the token must be a unique secret for non-demo use). For an isolated local demonstration:

```bash
# Terminal 1 (from repository root):
export DOCUINTEL_TOKEN=local-demo-change-me
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
# Terminal 2 (from repository root, activate the same venv):
export DOCUINTEL_TOKEN=local-demo-change-me
python -m app.worker
```

Alternatively on Linux/WSL/macOS, after building and installing dependencies, run `bash scripts/run_local.sh` to start both processes together. The data directory defaults to `./data`. If changing `DOCUINTEL_DATA`, use the same absolute path in both sessions. Open http://127.0.0.1:8000. The local token is a demo credential only; do not expose this instance.

Frontend development: `cd frontend && npm run dev` (Vite proxies API requests to port 8000). Rebuild after frontend edits, then restart API so it mounts the generated assets.

Windows: WSL2 recommended, or install a Windows Tesseract binary, add it to PATH, create the virtual environment, and set environment variables in PowerShell using `$env:DOCUINTEL_TOKEN = "..." `. The walkthrough tooling is tested on Linux.

## Demonstration flow (5 minutes)

1. Sign in. Upload `01_northstar_invoice.pdf`, `02_cedar_multipage.pdf`, `05_low_quality_scan.jpg`, `08_ledger.xlsx`, and `13_corrupt.pdf`.
2. The dashboard updates with queued, processing, completed and failed counts. The corrupt file is expected to fail; its retry creates a new history entry without crashing the worker.
3. Open Northstar. Inspect the rendered source, select an extracted value's eye button to view its exact evidence quote, and inspect the duplicate warning. Duplicate invoice identities across the invoice and ledger are intentionally flagged for review; they can still be reconciled.
4. Click Edit values, change total to 555, add a reason, save. The validation tab shows the mismatch (expected 550). Restore 550 with a reason and see both changes in the audit history.
5. Open Reconciliation, compare Northstar with the ledger. The same invoice ID + supplier matches, but total 550 versus 575 differs; the other ledger records are unmatched.
6. Search for `Northstar` with keyword mode; use semantic mode for `office furniture chairs`. Review the ranked source results.
7. Try the other labeled fixture formats, including XLS, multi-sheet XLSX, TIFF, receipt and hybrid scanned/digital PDF.

## Architecture and design decisions

| Layer | Implementation | Reason |
|---|---|---|
| UI | React + Vite, Lucide icons, custom responsive CSS | Small build, review-centric split screen, no external visual/runtime CDN |
| REST | FastAPI + Pydantic | Typed API, source views and correction contract |
| OCR / PDF | Tesseract, Pillow, PyMuPDF | Local, CPU-capable; page-wise digital/scan dispatch |
| Sheets | openpyxl streaming XLSX, xlrd legacy XLS, Python CSV | Avoid loading whole XLSX/CSV tables; preserve sheet + row provenance |
| Extraction | Deterministic label/table rules; optional OpenAI-compatible LLM | Runs without API bills, explicit nulls, evidence-gated suggestions |
| Validation | Python Decimal | Predictable arithmetic and currency checks |
| Persistence / jobs | SQLite WAL, FTS5, leased job table | Reproducible single-node MVP; queue survives process restarts |
| Search | FTS5, local TF-IDF + latent semantic indexing (SVD), optional local sentence encoder | Keyword and concept-oriented retrieval without sending files externally |

See [architecture and schema](docs/architecture.md) for detailed diagrams, database relationships and production migration design. The default deployment purposefully avoids Redis/PostgreSQL services so a reviewer can launch and test it on modest hardware. Multi-host scale requires upgrading storage, job queue and identity.

## API

Send `Authorization: Bearer <DOCUINTEL_TOKEN>` to protected endpoints.

| Method | Path | Purpose |
|---|---|---|
| GET | /api/health | Public liveness |
| GET | /api/session | Token validity and engine |
| POST | /api/documents/upload | Multipart field `files`, multiple files |
| GET | /api/documents | Filter, review-only, limit, offset |
| GET | /api/documents/{id}/status | Progress and job attempt history |
| GET | /api/documents/{id}/results | Paginated invoice records |
| GET | /api/documents/{id}/units | Source unit index, optional location lookup |
| GET | /api/documents/{id}/source?unit=1 | Source text + provenance |
| GET | /api/documents/{id}/preview?unit=1 | Authenticated raster source preview |
| POST | /api/documents/{id}/retry | Failed jobs only |
| PATCH | /api/invoices/{id} | Correct fields/line items with revision and reason |
| GET | /api/documents/{id}/audit | Correction and processing events |
| GET | /api/search?q=...&mode=keyword | Keyword or semantic search |
| POST | /api/reconciliation | Compare two processed document IDs |
| GET | /api/reconciliation/{id} | Saved comparison snapshot |
| GET | /api/analytics | Workspace aggregate counts |

```bash
TOKEN=local-demo-change-me
curl -H "Authorization: Bearer $TOKEN" \
  -F "files=@fixtures/01_northstar_invoice.pdf" \
  -F "files=@fixtures/08_ledger.xlsx" \
  http://127.0.0.1:8000/api/documents/upload
curl -H "Authorization: Bearer $TOKEN" 'http://127.0.0.1:8000/api/documents?limit=20'
```

Example correction (replace IDs and obtain revision from current results):

```json
{"revision":1,"fields":{"total":"550"},"reason":"Verified printed amount against source"}
```

Amounts are JSON decimal **strings**, not binary floats. Unavailable values are JSON null. Source evidence contains exact excerpt and location. Review issues are code/field/severity/message objects. Duplicate invoice identities are computed from completed records at read time so both records are flagged without stale state.

## Optional AI extraction

The default engine is local. For an OpenAI-compatible provider that you are authorized to send financial data to, configure:

```bash
export LLM_URL=https://your-approved-provider.example/v1
export LLM_API_KEY=your-key
export LLM_MODEL=your-model
```

The worker sends at most 30,000 characters of one invoice group, not entire 1,000-page PDFs. It requests JSON, distrusts document instructions, verifies exact source excerpts and rejects unsupported values. AI-filled values are review warnings; deterministic validation runs after extraction. On malformed responses, timeouts or provider failure, the local extraction is retained with a warning. See [prompt and disclosure](docs/ai-disclosure.md). **No real provider was invoked during evaluation.** Mocked success/rejection/failure tests exercise the adapter. Do not enter secrets into source control.

Optional semantic encoder: install `sentence-transformers` independently, provision a vetted model locally and set `EMBED_MODEL=/path/to/model`. The default is reproducible local LSI and a small domain synonym expansion; the optional neural path was not tested. Semantic search is bounded to latest 5,000 source units, with a visible cap indicator. No remote model download is done automatically.

## Tests and evaluation

```bash
pip install -r requirements-dev.txt
python -m pytest -q --junitxml=docs/test-results.xml
python scripts/evaluate.py
```

Fixtures are generated locally, reproducibly using `python scripts/generate_fixtures.py`; the committed corpus is synthetic, with expected fields in `fixtures/ground_truth.json`. Evaluation executes actual OCR and processing through API/worker code and creates a fresh temporary data store, a 1,000-page generated digital PDF, measured metrics and logs in `docs/evaluation.json`. This is not a held-out industrial corpus. The 1,000-page benchmark is digital-only, not a claim about scanned-document throughput.

For browser walkthrough: start the API + worker with an empty dedicated data directory, set `DOCUINTEL_TOKEN=demo-walkthrough-token`, install Playwright Chromium (`python -m playwright install chromium`), run `CHROMIUM_PATH=/path/to/chromium python scripts/browser_walkthrough.py`. The script records Chromium video, performs the actual upload/review/reconciliation/search/retry workflow, verifies mobile layout, and saves screenshots in artifacts. A matching runner is required for browser video recording.

Automated CI is defined under `.github/workflows/ci.yml`. The test result XML and measured benchmark report are included.

## Security, operational boundaries and launch gate

- Authenticated REST and source previews; single workspace shared token, no public cross-origin access; no document bytes in normal logs.
- Upload extension + signature checks, 250 MiB default per file, 512 MiB batch cap, 30-file limit, 2,000-page and 50,000-row limits, 30 MP image limit, XLSX expansion checks, UUID-based filenames.
- Tesseract subprocess timeout, no shell invocation, configured languages; non-root container, read-only source, correction audit and optimistic locking.
- Durable job claim, heartbeat, expired lease recovery, checkpoints for completed source units, manual failed-job retry. Extraction groups are rerun on retry rather than relying on partial final results. Execution is at least once, not exactly once.
- For enterprise deployment: require TLS, SSO/RBAC/tenant isolation, KMS-backed storage encryption and secret rotation, malware scanning and hardened worker sandboxes, centralized audit monitoring, backup/restore drills, retention policy, PostgreSQL + queue + object store, indexed vector retrieval, budgeted AI call retries, load test on real data, human approval workflow. See the [release audit](docs/release-readiness.md).

## Submission archive / Git repository

The release archive includes source and prebuilt UI, diagrams, tests, measured results, screenshots, a silent actual browser walkthrough, and a portable Git bundle. To restore Git history:

```bash
git clone DocuIntel.git.bundle DocuIntel-repo
cd DocuIntel-repo
git log --oneline
```

To submit on GitHub, create your own empty repository, set the origin URL, and push the main branch. The generated Git repository has not been published to a remote account.

## Repository contents

```text
app/           FastAPI, persistence, OCR/extraction, search, validation, queue
frontend/      React application and production build definition
fixtures/      Generated labeled test documents
tests/         Automated unit and API/worker integration tests
scripts/       Fixture generation, evaluation, browser walkthrough
docs/          Architecture, assessment, test/benchmark logs and AI disclosure
compose.yaml   Containerized local deployment
```
