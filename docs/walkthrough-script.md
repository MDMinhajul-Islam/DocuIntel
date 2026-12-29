# Suggested spoken walkthrough (3–5 minutes)

Use your own words and record yourself demonstrating the project. The supplied silent recording shows the actual browser automation sequence on synthetic data; it is not a voiced candidate presentation.

1. **Problem:** Businesses handle invoices and financial documents in many formats. DocuIntel provides a single intake, evidence-based extraction, validation, correction, and reconciliation workflow. This is a five-day MVP, not an enterprise-certified system.
2. **Architecture:** The React UI talks to FastAPI, which streams uploads to local storage and enqueues durable jobs. Separate Python workers claim jobs with leases. Digital PDFs are read directly; scanned pages and images use Tesseract; spreadsheet rows retain location. The worker stores source chunks and structured records. SQLite WAL and FTS make a local setup reproducible, with a migration seam for PostgreSQL and a distributed queue.
3. **Upload:** Show batch selection and the dashboard, including the deliberate corrupt file. Explain asynchronous jobs, page checkpoints and retry history. Demonstrate the low-quality scan or multi-page PDF.
4. **Review:** Open Northstar invoice. Show original page and extracted information. Click the evidence eye for total. Note that absent information stays null and duplicates require review.
5. **Validation:** Edit total to 555, add a reason, save. Show the expected total 550 and audit log; restore the correct value. Financial figures use Decimal and deterministic rules.
6. **Reconciliation:** Compare Northstar against the ledger. Exact supplier and invoice identity matches; the differing total is flagged and unmatched rows are explicit. The same mechanism handles PDF-to-PDF.
7. **Search:** Search Northstar by keyword, then a concept such as office chairs via local semantic LSI. Explain bounded semantic retrieval and optional local sentence encoder.
8. **Evaluation and limits:** Present measured results from docs/evaluation.md, including the digital-only 1,000-page benchmark and 15-file synthetic corpus. Explain why these are not production accuracy claims. Highlight authentication, file limits, validation and the production gates: tenant isolation, storage encryption, live approved LLM tests, representative data and scanned-document load tests.
9. **AI disclosure:** ChatGPT assisted with design, coding, testing and documentation; you have reviewed and reproduced the results. Describe the optional LLM evidence gate and acknowledge that live provider performance is not tested without approved credentials.
