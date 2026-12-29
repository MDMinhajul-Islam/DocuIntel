# DocuIntel evaluation report — measured run

## Executive findings

- **14/15 documents completed (93.33%).** One deliberately corrupted file failed as expected; 15/15 outcomes matched ground truth.
- **152/152 scalar fields exactly matched (100.00%)** across 19 synthetic expected invoice records, including explicit null fields. 19/19 expected invoice IDs matched in source order.
- **76/76 labeled line-item field values matched (100.00%).** This is field-level exact equality, not independent real-world detection accuracy.
- **1000 digital pages, 1000 extracted records in 4.2119s** (237.42 pages/s). All 1000 generated invoice IDs were recovered.

> Results are for a synthetic development corpus, deliberately including corruption, missing fields, duplicates and monetary inconsistencies. They must not be extrapolated to unseen vendor templates, enterprise workloads, LLM-based extraction, or 1,000 scanned pages. All numbers were measured by scripts/evaluate.py; raw data is in evaluation.json.

## Methodology

The fixture generator authors label values, writes actual PDF/image/spreadsheet records, and saves JSON ground truth. The evaluation uses a clean temporary SQLite store, sends each real file through FastAPI multipart upload, claims and executes its background job using the same production worker function, and reads persisted results. Timings start before upload and end when the worker finishes; they include source parsing, real Tesseract calls, extraction, validation and persistence, but not production network latency or queue waiting. Expected records are paired in source order; missing records count as incorrect fields, extra records separately measured. The test corpus was also used during development, so no independent holdout is claimed.

Environment: Python 3.12.16; Linux-6.18.64-x86_64-with-glibc2.41; 9 logical CPUs visible. One worker; local rules + Tesseract, no external LLM or neural model. Runtime varies with hardware. Test fixtures and all scripts are supplied.

## Document-level results

| Document | Status | Units | Records | Scalar exact | Line-item exact | Time (s) |
|---|---|---:|---:|---:|---:|---:|
| 01_northstar_invoice.pdf | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.0429 |
| 02_cedar_multipage.pdf | completed | 2 | 1 / 1 | 8 / 8 | 4 / 4 | 0.0347 |
| 03_invoice_packet.pdf | completed | 2 | 2 / 2 | 16 / 16 | 8 / 8 | 0.0351 |
| 04_scanned_invoice.png | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.9524 |
| 05_low_quality_scan.jpg | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.3687 |
| 06_multiframe.tiff | completed | 2 | 2 / 2 | 16 / 16 | 8 / 8 | 1.2517 |
| 07_scanned_pdf.pdf | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.6819 |
| 08_ledger.xlsx | completed | 3 | 3 / 3 | 24 / 24 | 12 / 12 | 0.0178 |
| 09_import.csv | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.0094 |
| 10_legacy.xls | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.0098 |
| 11_missing_customer.pdf | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.0123 |
| 12_duplicate_copy.pdf | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.0116 |
| 14_receipt.pdf | completed | 1 | 1 / 1 | 8 / 8 | 4 / 4 | 0.0158 |
| 15_hybrid_packet.pdf | completed | 2 | 2 / 2 | 16 / 16 | 8 / 8 | 1.3711 |
| 13_corrupt.pdf | failed | 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0.0083 |

Mean successful document time: **0.3439s**. Median: **0.0349s**. Total summed document processing time: **4.8235s**. Rate denominator includes the known corrupt input. Failure rate therefore equals 6.67%; not an observed failure rate on healthy production files.

Explicit null handling: 2/2 intentionally absent scalar values stayed null. Individual failures and incorrect fields (if any) are listed in evaluation.json.

## Stress benchmark

| Metric | Measured |
|---|---:|
| Digital pages | 1000 |
| Persisted source units | 1000 |
| Invoice records | 1000 |
| Correct sequential invoice IDs | 1000 |
| End-to-end worker + upload time | 4.2119 s |
| Throughput | 237.42 pages/s |
| Process high-water RSS | 252.64 MiB |

Scope: One worker, generated digital-only 1000-page PDF; no OCR or LLM; RSS is process high-water including generator/tests/search.. The workload is deliberately uniform, simple, generated digital text. Peak RSS includes the generator, search initialization and worker in the evaluation process; not isolated worker RAM. No claim for multi-user load.

## Search smoke results

| Mode | Query | Hits | Top result | Latency (s) |
|---|---|---:|---|---:|
| keyword | Northstar | 3 | 08_ledger.xlsx | 0.0043 |
| semantic | laptop computer docking station | 2 | 04_scanned_invoice.png | 1.9621 |

These are smoke tests, not a retrieval ranking benchmark. Cold semantic search includes scikit-learn initialization.

## Validation and reliability evidence

Automated tests cover true arithmetic discrepancy detection, missing data, invalid numeric values and conflicting printed totals, duplicates, PDF-to-PDF/PDF-to-XLSX comparisons, failure and retry, authentication and rejected uploads, stale worker lease recovery, OCR across actual source formats, manual correction audit/revision, local keyword/semantic results, and mocked LLM hallucination/failure paths. See test-results.xml and test-log.txt. **23 automated tests passed** on the final backend. Actual Chromium browser walkthrough also passed: batch upload, source preview/evidence, corrections, validation, audit, reconciliation, both search modes, failed retry, and strict 390px mobile viewport width (layout/scroll/visual widths all 390). See browser-test-log.txt and screenshots/.

## Remaining evaluation gates

- Independently annotated real company invoices including complex and multilingual templates; field precision/recall and record detection/line-item set accuracy.
- 1,000-page scanned and mixed-layout customer packets with concurrent documents; queue latency, CPU/RAM/storage, throughput and restart behavior.
- OCR character error rate on human-transcribed pages, live LLM validation/latency/cost, regression against prompt injection.
- Real search ranking metrics with relevance judgments, security tests, deployment and backup verification.

Reproduce: `python scripts/evaluate.py`. All outputs are regenerated; benchmark JSON is authoritative.
