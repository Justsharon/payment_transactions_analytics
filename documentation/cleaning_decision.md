# Data Cleaning Decisions

## Overview

This document outlines the cleaning and standardization process applied to the raw payment transactions dataset before analytical modeling and BI export.

Objectives:

- Enforce consistent schema and data types
- Preserve financial precision
- Handle missing values systematically
- Detect structural data quality issues
- Produce a reliable staging dataset for downstream analytics

All transformations are implemented in Python using pandas. Financial values are handled using fixed-precision Decimal types.

---

## 1. Schema Standardization

Raw datasets often contain ambiguous or incorrect data types (e.g., timestamps stored as strings, identifiers stored as floats).

The following logical types were enforced:

| Column           | Logical Type                  | Implementation Decision |
|------------------|------------------------------|--------------------------|
| transaction_id   | String (primary identifier)  | Cast to string; must be unique and non-null |
| timestamp        | Datetime (UTC)               | Parsed using `pd.to_datetime(..., utc=True)` |
| customer_id      | String                       | Cast to string |
| merchant_name    | String                       | Trim whitespace |
| amount           | Fixed-precision decimal      | Converted to `Decimal`, quantized to 2 decimal places |
| currency         | ISO 4217 string              | Uppercased; validated length = 3 |
| payment_method   | Controlled vocabulary string | Trimmed and normalized |
| status           | Controlled vocabulary string | Trimmed and normalized |
| card_last4       | String (length = 4)          | Cast to string; zero-padded if required |
| billing_country  | ISO 3166-1 string            | Uppercased; validated length = 2 |
| processing_fee   | Fixed-precision decimal      | Converted to `Decimal`, quantized to 2 decimal places |
| ip_address       | String                       | Preserved as raw string |
| email            | String                       | Trimmed |
| phone            | String                       | Trimmed |

---

## 2. Handling Missing Values

Missing values were treated based on business meaning rather than blindly filled.

### 2.1 Critical Fields (Hard Fail)

The following columns must never be null:

- `transaction_id`
- `timestamp`

If nulls are detected in these columns, the pipeline raises an error and stops execution.

---

### 2.2 Financial Fields

Columns:

- `amount`
- `processing_fee`

Rules applied:

- Missing values are preserved as NULL (not zero).
- Values converted to `Decimal`.
- Rounded using `ROUND_HALF_UP`.
- Never cast to float to avoid precision loss.

Zero is treated as a valid value; NULL represents unknown.

---

### 2.3 Categorical Fields

Columns:

- `currency`
- `payment_method`
- `status`
- `billing_country`

Rules applied:

- Trim whitespace
- Standardize casing (uppercase for ISO codes)
- Preserve missing values
- Create boolean flags to track missingness where necessary

Missing values are not silently imputed.

---

### 2.4 Contact Information

Columns:

- `email`
- `phone`
- `ip_address`

Rules applied:

- Trim whitespace
- No imputation performed
- Preserved for potential enrichment or fraud analysis

These fields are excluded from the BI export layer.

---

## 3. Duplicate Handling

### 3.1 Source Data Duplicates

`transaction_id` is treated as a primary key and must be unique.

**Issue Discovered:** During initial database load (2026-02-11), duplicate `transaction_id` values were detected in the source parquet file that had already passed the cleaning pipeline. Root cause analysis revealed that duplicates were introduced during [specify when/how - e.g., "data merge from multiple sources" or "incremental append logic"].

**Resolution:**
- Duplicate detection: Identified using `df.duplicated(subset=['transaction_id'], keep=False)`
- Deduplication strategy: Retained first occurrence using `df.drop_duplicates(subset=['transaction_id'], keep='first')`
- Impact: Removed X duplicate records from Y total records (Z% of dataset)

**Prevention:** 
- Added explicit duplicate check in data loading script
- Generates warning report when duplicates detected
- Ensures database constraint (PRIMARY KEY) is never violated

### 3.2 Database Schema Enhancement

**Data Quality Columns Added (2026-02-11):**

The MySQL schema was enhanced to track data quality issues discovered during cleaning:

| Column | Type | Purpose |
|--------|------|---------|
| `is_missing_timestamp` | TINYINT(1) | Flags records where timestamp was NULL in source |
| `is_invalid_country` | TINYINT(1) | Flags records with non-standard country codes |
| `is_anonymous_customer` | TINYINT(1) | Flags records with missing customer_id |
| `is_missing_amount` | TINYINT(1) | Flags records where amount was NULL |
| `is_missing_currency` | TINYINT(1) | Flags records where currency was NULL |
| `is_missing_status` | TINYINT(1) | Flags records where status was NULL |
| `is_financially_valid` | TINYINT(1) | Composite flag: has amount, currency, and valid status |

**Rationale:** These flags enable:
- Quality-aware analytics (filter unreliable records)
- Data quality trending over time
- Root cause analysis of upstream issues
- Compliance and audit requirements

**Default Values:** All flags default to 0 (false), indicating clean data.

**Missing Value Handling Updates:**

For records with missing critical values:
- `timestamp = NULL` → filled with sentinel value `1900-01-01 00:00:00` + flag set
- `billing_country` non-standard → mapped to ISO codes or 'XX' + flag set
- `currency` invalid → preserved as NULL (not imputed)

## 4. Timestamp Normalization

All timestamps:

- Converted to UTC
- Standardized to ISO 8601 format for export
- Microseconds preserved when available

This eliminates timezone ambiguity and ensures consistent aggregation across systems.

---

## 5. Monetary Precision Policy

Financial fields are never stored or exported as floating-point values.

Pipeline rules:

- Convert to `Decimal`
- Quantize to two decimal places
- Use `ROUND_HALF_UP` rounding
- Export as string representation in BI CSV

This guarantees financial consistency across:

- MySQL
- Parquet
- Python
- Excel
- Power BI

---

## 6. Dataset Layers

Two dataset tiers are maintained:

### Staging Parquet

- Full cleaned dataset
- Includes QA flags and enrichment fields
- Used for analytical modeling

### BI Export CSV

- Strict column contract
- Only approved columns included
- No schema drift allowed
- Data types normalized for BI tools

Extra or missing columns cause the export process to fail.

---

## 7. Design Principles

1. Fail loudly on structural violations.
2. Never silently coerce financial values.
3. Preserve raw truth; do not fabricate data.
4. Separate staging from BI presentation.
5. Ensure reproducibility through version control.

---

## Outputs

This cleaning phase produces:

- `transactions_fact.parquet` (cleaned analytical dataset)
- `transactions_bi.csv` (strict contract BI export)
- `duplicate_transactions.csv` (if duplicates are detected)

The dataset is now suitable for:

- MySQL ingestion
- Analytical modeling
- Power BI dashboards
- Excel validation
- Reproducible portfolio demonstration
