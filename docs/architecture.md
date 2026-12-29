# System architecture and data model

## Architecture diagram

```mermaid
flowchart LR
  U[Finance reviewer] -->|Authenticated HTTP| UI[React workspace]
  UI --> API[FastAPI]
  API -->|Stream + hash + checks| F[(Original files)]
  API -->|Atomic enqueue| DB[(SQLite WAL)]
  DB -->|Lease claim + heartbeat| W[Independent worker process]
  F --> W
  W --> S{Source type}
  S -->|Digital text| P[PyMuPDF]
  S -->|Scanned page / image| O[Tesseract + Pillow]
  S -->|XLSX / XLS / CSV| X[Row and sheet parser]
  P --> CK[Page/row checkpoints]
  O --> CK
  X --> CK
  CK --> DB
  CK --> G[Invoice grouping]
  G --> R[Rules and evidence extraction]
  R -. optional approved provider, bounded excerpt .-> L[LLM JSON adapter]
  L --> V[Evidence gate]
  R --> V
  V --> C[Decimal validation and issue codes]
  C --> DB
  DB -->|FTS5 or local LSI| API
  UI -->|Review + revision + reason| API
  API -->|Revalidate and audit| DB
  API -->|Supplier + invoice match| RE[Reconciliation]
  RE --> DB
```

The API does not run OCR inline. A successful upload returns HTTP 202 with per-file outcomes; files are processed by independent workers. For 1,000-page PDFs the reader holds one page render at a time. Source rows are streamed from SQLite in batches of 20; groups are capped at 40 units. Page text is capped at 120k characters; groups over 30k characters use the local engine and are flagged if an LLM is configured. An LLM is not required to run end to end.

## Lifecycle

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> processing: atomically claim job
  processing --> processing: heartbeat / page checkpoint
  processing --> completed: commit final record set
  processing --> failed: corruption / terminal exception
  processing --> queued: expired lease, bounded automatic recovery
  failed --> queued: manual retry
  completed --> completed: audited correction + revalidation
```

A completed document means processing succeeded, not financial approval. Each invoice record independently exposes its review reasons. Partial invoices remain hidden until completed. A worker crash after processing units preserves their text; on recovery the worker skips checkpointed units, regenerates invoice results, and rejects writes from a stale lease. Job attempts and audit events remain queryable.

## Database schema (logical ERD)

```mermaid
erDiagram
  DOCUMENTS ||--o{ JOBS : schedules
  DOCUMENTS ||--o{ CHUNKS : contains
  DOCUMENTS ||--o{ INVOICES : extracts
  DOCUMENTS ||--o{ AUDIT : records
  INVOICES ||--o{ AUDIT : corrections
  DOCUMENTS ||--o{ RECONCILIATIONS : left_document
  DOCUMENTS ||--o{ RECONCILIATIONS : right_document
  DOCUMENTS {
    text id PK
    text name
    text ext
    text digest
    integer size
    text status
    integer progress
    integer units
    real created
    real updated
  }
  JOBS {
    text id PK
    text document_id FK
    text status
    integer attempt
    text owner
    real lease_until
    real started
    real finished
    text error
  }
  CHUNKS {
    integer id PK
    text document_id FK
    integer unit
    text location
    text method
    text text
    text meta_JSON
  }
  INVOICES {
    text id PK
    text document_id FK
    integer ordinal
    text identity_key
    text fields_JSON
    text evidence_JSON
    text issues_JSON
    text locations_JSON
    text method
    integer revision
  }
  AUDIT {
    integer id PK
    text document_id FK
    text invoice_id
    text action
    text detail_JSON
    real created
  }
  RECONCILIATIONS {
    text id PK
    text left_id FK
    text right_id FK
    text result_JSON
    real created
  }
```

**Actual DDL:** `app/db.py: SCHEMA`. FTS5 external-content table `chunks_fts` indexed by chunk row ID, insert/delete triggers; text may also be searched from corrected JSON snapshots. Unique constraints: chunk (document_id, unit), invoice (document_id, ordinal). Indexes: job status/created, document status/created and SHA-256 digest, normalized supplier/invoice key. JSON fields include line item objects, original evidence, and validation issue objects. Monetary values are normalized decimal strings for exact arithmetic.

## Performance and reliability design

| Risk | Control and boundary |
|---|---|
| OCR latency | Per-page digital bypass; 75-second OCR attempt timeout; multiple single-node workers for independent documents. No page-level parallel OCR within one job. |
| Large PDF | Page iteration and checkpointing, capped image pixels and source text, bounded grouping; digital 1,000-page case benchmarked. |
| Large spreadsheet | Streaming XLSX and CSV rows; XLS uses xlrd workbook memory; 50k row cap, 256 columns; first populated row per sheet is header. |
| Worker killed | 180-second lease renewed every 30s; expired lease requeued up to attempt 3; stale worker cannot commit. Worker restart must occur for recovery. |
| Duplicate record | Normalized supplier + invoice ID, exact file SHA-256 warning, not automatic rejection of reconciled counterparts. |
| Ambiguous match | All ambiguous and unmatched records explicitly returned; no fuzzy auto-matching. |
| LLM failure | Local extraction retained; evidence checks, review flags. |
| Reviewer concurrency | Revision compare-and-set with reason and event history. |
| Search scale | SQLite FTS5, semantic scan over bounded 5k rows; no persistent ANN index in MVP. |

## Production deployment evolution

Single-host volume + SQLite WAL are deliberate to make the assignment runnable and verifiable. Target multi-host: PostgreSQL with migrations and tenant isolation + pgvector HNSW; S3-compatible encrypted storage; Redis/Celery or managed durable broker; per-page map workers for OCR, bounded task orchestration and result merging; backpressure based on queue age and available RAM/CPU; separate extraction and embedding queues with retries and provider budget. Observability via OpenTelemetry, metrics for queue age, job duration, OCR errors, validation outcomes and provider spend. Load test with representative scanned/digital ratios, 1,000-page real PDFs and concurrent uploads; set SLOs only after measurement. Preserve the API and domain schema as migration seams.
