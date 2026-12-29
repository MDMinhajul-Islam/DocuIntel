# Product release audit — 5-day assignment scope

## Product requirements and acceptance

| Assignment requirement | Delivered | Acceptance evidence |
|---|---|---|
| PDF, images, XLSX, XLS, CSV | Page/frame/sheet/row processing, signatures and bounded parsing | Real fixture tests and evaluation |
| AI information extraction | Schema-shaped output, source quote/location, local rules and optional evidence-gated LLM | Exact labeled-field and line-item metrics; mocked adapter tests |
| Financial validation | Missing, conflicts, duplicate IDs, exact Decimal arithmetic, line items and totals | Automated tests and UI discrepancy exercise |
| REST and background execution | Authenticated upload/status/results/search/corrections/retry; durable leased worker | API tests and recovery test |
| Database & search | SQLite WAL, persistent job history, FTS5, bounded LSI, corrected-field keyword lookup | Integration tests, measured search smoke |
| React frontend | Dashboard, batch upload, progress, source side-by-side, review and correction, reconciliation and search | Actual Chromium end-to-end pass, 390px viewport assertion, captured screenshots and build log |
| Testing/evaluation | Unit + API tests, actual OCR, labeled corpus, digital 1000-page stress workload | XML, logs, JSON and evaluation report |
| Deliverables | Git-ready project, setup, diagrams, schema, tests, prompts, measured evaluation, walkthrough | Release archive and repository bundle |

## Critical design self-review

**Can the system silently fabricate a financial amount?** Missing values are null, never synthesized from totals or arithmetic. Printed but ambiguous fields produce warnings. The optional LLM requires a source excerpt and review, never an unconditional approval.

**Can a 1,000-page PDF overload the pipeline?** The PDF is iterated one page at a time, rasterization is capped, source chunks checkpointed and extraction grouped. The benchmark measures one digital file, not 1,000 scanned pages or concurrent real workloads. Multiple workers parallelize document jobs, not pages of the same document.

**Can a worker crash destroy all progress?** Page/row checkpoints and leases recover stale jobs. Final extraction may be recomputed after retry; queue lease recovery is tested. Crash during upload can leave an orphan source file; a scheduled retention/cleanup job is a production follow-up.

**Is reconciliation reliable if identities conflict?** Exact normalized supplier + invoice ID matching and ambiguity results prevent arbitrary fuzzy matching. Line-item comparison is a multiset, repeated source lines retained. Vendor aliases and currency-specific tax/discount/credit-note policies require business rules. Reports are immutable snapshots, not auto-updated after correction; rerun comparisons after edits.

**Is the UX trustworthy?** Processing completion differs from review state; source text and raster preview are linked to evidence quotes. Exact evidence text, not bounding-box highlighting, is shown. Reviewer correction requires a reason and optimistic revision. Unresolved financial issues remain visible; no approval-to-payment action. Live workspace counts update via polling.

**Is it secure for real customer data?** A single secret is convenient for a private exercise, not sufficient for multi-tenant enterprise use. Local access token, input limits, UUID paths, signatures, non-root container and audit are a baseline. Production launch is blocked on SSO/RBAC, per-tenant authorization, distributed throttling, TLS, encrypted storage, malware scanning, retention, monitoring and hardening of untrusted native parsers. Do not deploy this demo directly on the public internet.

## Explicit release limitations / prioritized next steps

| Priority | Gap / risk | Acceptance condition before production |
|---|---|---|
| P0 | Single-workspace bearer token, no role/user identities | SSO, scoped per-user authorization, actor IDs for audit; isolation and penetration tests |
| P0 | Financial extraction tested on synthetic data, not company documents | Independently annotated representative real invoices/receipts, acceptance thresholds by field/template, measured accuracy, review workload |
| P0 | Native parsers/OCR handle untrusted files; no malware scan | Quarantine, malware detection, sandbox resource limits, security review, encrypted storage and TLS |
| P0 | Live LLM provider not exercised | Approved data policy, real provider integration/evidence tests, prompt injection red-team, request budgets, review flags |
| P1 | SQLite shared local volume and per-process rate limit | PostgreSQL migrations, Redis/managed queue, object storage, multi-worker concurrency and chaos tests |
| P1 | Semantic LSI cap 5,000 and no persistent vector index | Persisted encoder embeddings and vector DB, real retrieval Recall@K/NDCG; ANN throughput |
| P1 | Single-document sequential OCR | Parallel page batches with ordered segmentation and checkpoint semantics; resource-aware scaling |
| P1 | Template-driven local fields and segmentation | Diverse layouts, multi-block same-page invoices, multilingual/rotated scans, tables with merged cells, spreadsheet mappings, explicit locale/currency rules |
| P1 | Digital pages with little/no text use OCR; dense digital + scanned content on the same page may be missed | Region-aware hybrid OCR and deduplication |
| P1 | First populated spreadsheet row is header; cached formula values read (no computation), XLS in-memory | Header detection, formula evaluation policy, large-file memory benchmark |
| P2 | Manual corrections preserve historical evidence; cannot attest approval or waive duplicate warnings | Structured review decisions, reviewer identity and dual control |
| P2 | Reconciliation picker shows newest 100 processed files; large semantic corpus limited | Searchable document selector, persisted search index and large result export |
| P2 | No scheduled backup/cleanup or formal retention | Automated backup + recovery drills, deletion policy and orphan cleanup |

This is an **industry-oriented, verified MVP** suitable for a five-day technical assignment. “Perfect” and “enterprise ready” are not claimed: these require customer requirements, threat modeling, production infrastructure and real-world performance evidence.
