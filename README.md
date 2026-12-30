# AuditLens — Explainable financial transaction screening

Portfolio project by Parthib Ghosh. A working full-stack audit sandbox for uploading transaction data, prioritizing exceptions, managing review decisions and exporting an evidence report. This is an educational project, not a fraud determination system or production audit tool.

## Run locally
Python 3.12 recommended. From the project directory:
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000, create an account with a 10+ character password and explore the 85 fictional invoice records. API documentation: http://127.0.0.1:8000/docs.

## Features
- Account registration, hashed passwords (PBKDF2-HMAC-SHA256, unique salts), server-side sessions, HttpOnly cookies and per-account data isolation.
- CSV and Excel (.xlsx) import with validation, a 4 MB limit, and up to 5,000 rows. Imports replace the existing dataset; original data is not retained.
- Score 0–100 from transparent risk rules: repeated invoice ID, potential duplicate, missing purchase order, bank reference variation, weekend date, illustrative approval threshold, possible split purchase and vendor median outlier.
- Interactive risk overview, exception queue, filters, vendor analysis, review notes, activity log and CSV report.
- Sample records are fictional; do not upload real financial information.

## Architecture
Browser UI (HTML/CSS/JavaScript) → FastAPI (REST) → SQLite (user accounts, sessions, invoice records, activity log). The pure Python risk engine is isolated in engine.py and independently testable. Scores are deterministic, capped at 100 and use configurable-in-code illustrative thresholds. High >=60, Medium >=25. These rules produce screening suggestions, not confirmed fraud.

## CSV/XLSX schema
Required: invoice_id, vendor, invoice_date (YYYY-MM-DD), amount (positive decimal). Optional: currency (default INR), department, purchase_order, bank_account (use fictional reference tokens, never real account identifiers). Currency thresholds are illustrative only.

## Tests
```bash
pip install httpx
python -m unittest discover -s tests -v
```
Tests cover rule outcomes, invalid monetary input, authentication, independent workspaces, record review, report export and import.

## Deployment
Container: `docker build -t auditlens .` then `docker run --rm -p 8000:8000 auditlens`.
Render can run Python with build command `pip install -r requirements.txt`, start command `uvicorn app:app --host 0.0.0.0 --port $PORT`, and health check path `/api/health`. Set SECURE_COOKIES=1 on HTTPS deployments. Use DATABASE_PATH on durable storage to preserve accounts and records, or adapt the storage layer for PostgreSQL. No external deployment is required for the local demo.

## Production boundaries
SQLite is appropriate for a small local demonstration, not a multi-instance deployment. A production version needs durable managed storage, password reset/email verification, rate limiting, explicit role-based authorization, backup/retention policy, stronger validation and independent security review. No ML model is claimed; the implemented engine is explainable statistical/rule-based screening. Activity entries are not a tamper-proof compliance log.
