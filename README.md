# Payment Transactions Analytics

End-to-end payment data pipeline — from raw ingestion through cleaning, MySQL storage, and Power BI reporting. Built to surface real data quality issues and translate them into executive-ready findings.

---

## Dashboard Preview

![Executive Summary](powerbi-visualization/payment_transactions_page-0001.jpg)

**Key findings:**
- **49,943** total transaction records across 2023–2024
- **58.3%** transaction failure rate — critically below the 95% target
- **83.3%** of records have missing timestamps — a systemic data quality failure
- **19.7%** success rate on timestamped records, flat across 24 months with no recovery trend

---

## Project Structure

```
payment_transactions_analytics/
│
├── data/
│   ├── raw/
│   │   └── payment_transactions_raw.csv        # 100-row source sample
│   └── analytics/
│       ├── transactions_fact.parquet            # Cleaned staging dataset
│       ├── transactions_bi.csv                  # BI export (49,943 rows)
│       └── duplicate_transactions.csv           # 114 isolated duplicates
│
├── documentation/
│   ├── cleaning_decisions.md                    # Every transformation decision
│   ├── data_dictionary.md                       # Column definitions and rules
│   └── assumptions.md                           # Business assumptions applied
│
├── python/
│   ├── data_transformation.py                   # Cleaning, normalisation, QA flags
│   ├── export_func.py                           # Strict BI CSV contract enforcement
│   ├── run_export.py                            # End-to-end export orchestration
│   └── load_data.py                             # MySQL ingestion with QA checks
│
├── sql/
│   ├── schema.sql                               # DDL, indexes, views (run once)
│   └── analysis.sql                             # Analytical queries (run individually)
│
├── powerbi-visualization/
│   └── transactions_dashboard.pdf              # Executive summary export
│
├── .env.example                                 # Environment variable template
├── requirements.txt                             # Pinned Python dependencies
└── .gitignore
```

---

## Pipeline

```
Raw CSV
  │
  ▼
data_transformation.py
  │  Schema enforcement · Decimal precision · Duplicate isolation
  │  Country/currency/status normalisation · 7 QA boolean flags
  │  Timestamp sentinel fill after flagging
  ▼
transactions_fact.parquet  (staging layer)
  │
  ├──▶ load_data.py → MySQL
  │       Indexed views · Daily summary table · Cohort logic
  │
  └──▶ run_export.py → export_func.py → transactions_bi.csv
          Strict 15-column contract · Boolean serialisation
          Fixed-precision decimal strings · Contract violation raises
```

---

## Data Quality Findings

| Issue | Count | % | Handling |
|---|---|---|---|
| Missing timestamps | 41,585 | 83.3% | Flagged, sentinel filled, excluded from time-series |
| Duplicate transaction_ids | 114 | 0.2% | Isolated to report, latest record retained |
| Non-standard country codes | ~15,000 | ~30% | Mapped to ISO 3166-1 via 35-variant dictionary |
| Mixed-case currencies | ~18,000 | ~36% | Uppercased and validated to ISO 4217 |
| Inconsistent status values | 16 variants | — | Consolidated to 10 canonical values |
| Missing processing fee | 9,600 | 19.2% | Preserved as NULL — not defaulted to zero |

---

## Key Design Decisions

**Financial precision:** All monetary values handled as Python `Decimal` throughout — never cast to float. Quantized to 2dp with `ROUND_HALF_UP`. Consistent across Python, MySQL `DECIMAL(18,2)`, Parquet, and BI CSV.

**Fail loudly:** Pipeline raises on null `transaction_id`, duplicate PKs, missing contract columns. Nothing is silently swallowed.

**Staging vs BI separation:** Parquet holds full enriched dataset. BI CSV enforces a strict 15-column contract — extra or missing columns cause the export to fail.

**Preserve truth:** NULL values are retained with explicit boolean flags rather than imputed. A NULL `processing_fee` is not a zero fee.

**Normalisation at source:** All country, currency, and status normalisation runs in `data_transformation.py` before the Parquet is written. Downstream scripts read clean data — they do not re-transform.

---

## Running the Pipeline

```bash
pip install -r requirements.txt
cp .env.example .env       # fill in DB_USER, DB_PASSWORD, DB_HOST

python python/data_transformation.py   # clean raw data → parquet
python python/run_export.py            # parquet → BI CSV
python python/load_data.py             # parquet → MySQL
```

---

## Tech Stack

| Layer | Tools |
|---|---|
| Data processing | Python 3.12, Pandas 2.2, PyArrow |
| Financial precision | Python `decimal` module |
| Storage | MySQL 8, Parquet |
| ORM | SQLAlchemy 2.0 |
| Visualisation | Power BI Desktop |
| Version control | Git |

---

## Analytical Findings

The dashboard surfaces three executive-level findings:

1. **Systemic failure, not isolated incidents** — 58.3% failure rate driven by two distinct causes: hard processing failures (32% of failures) and post-payment refunds/reversals (22% of failures). One fix will not resolve both.

2. **A whole year of flatline** — Monthly success rate has oscillated between 14–24% since January 2023 with no upward trajectory. At the observed improvement rate of 1.7 percentage points per year, reaching the 95% target would take approximately 80 years. Structural intervention is required.

3. **22% permanently unresolved** — 1,842 transactions remain in pending/unknown/processing status and cannot be recognised as revenue or formally written off. If these resolve as failures, the true failure rate climbs from 58.3% to approximately 69%.

> *"We are failing 3 in every 5 payment attempts. The business needs to make a decision: invest in root cause diagnosis now, or continue losing the majority of payment attempts indefinitely."*