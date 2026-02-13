# Data Dictionary — Transactions Dataset

## Overview

This document defines the structure, semantics, and data quality characteristics of the
`transactions_staging` dataset. The table represents **individual payment transactions**
ingested from an external payment processing system and transformed for analytical use.

Raw data is preserved separately. This dataset reflects **cleaned but non-fabricated**
data: missing values are retained where business meaning is ambiguous or unknown.

---

## Table: transactions_staging

**Grain:** One row per transaction  
**Primary Key:** transaction_id  
**Time Zone:** UTC  

---

## Column Definitions

### transaction_id
- **Type:** string
- **Nullable:** No
- **Description:** Unique identifier for each transaction, assigned by the payment processor.
- **Notes:** Treated strictly as an identifier; not numeric. Guaranteed unique within the dataset.

---

### timestamp
- **Type:** datetime (UTC)
- **Nullable:** No
- **Description:** Timestamp indicating when the transaction was created or authorized.
- **Notes:** Parsed from raw string input. Invalid or unparsable values are coerced to NULL and flagged during validation.

---

### customer_id
- **Type:** string
- **Nullable:** Yes
- **Description:** Identifier of the customer associated with the transaction.
- **Notes:** NULL values indicate guest or anonymous transactions. These records are included in revenue metrics but excluded from customer-level analysis.

---

### merchant_name
- **Type:** string
- **Nullable:** Yes
- **Description:** Display name of the merchant processing the transaction.
- **Notes:** Missing values typically indicate incomplete enrichment or missing merchant mappings. No imputation is performed.

---

### amount
- **Type:** decimal (fixed precision)
- **Nullable:** Yes
- **Description:** Monetary value of the transaction in the transaction currency.
- **Notes:** Stored as fixed-precision decimal to avoid floating-point rounding errors. Transactions with NULL amounts are considered financially invalid and excluded from revenue calculations.

---

### currency
- **Type:** string (ISO 4217 code)
- **Nullable:** Yes
- **Description:** Currency in which the transaction amount is denominated.
- **Notes:** Currency is not inferred when missing. Transactions with NULL currency are excluded from any currency-based aggregation.

---

### payment_method
- **Type:** string
- **Nullable:** Yes
- **Description:** Method used to execute the transaction (e.g., card, ach, wallet).
- **Notes:** Values are standardized to lowercase. Missing values are retained as NULL and may indicate offline or unsupported payment flows.

---

### status
- **Type:** string
- **Nullable:** Yes
- **Description:** Processing status of the transaction (e.g., succeeded, failed, pending).
- **Notes:** Missing or unknown statuses are retained as NULL or labeled as `unknown`. Such records are excluded from success-rate metrics.

---

### card_last4
- **Type:** string (length = 4)
- **Nullable:** Yes
- **Description:** Last four digits of the payment card number.
- **Notes:** Present only for card-based payments. Leading zeros are preserved where available. Missing values are expected for non-card transactions.

---

### billing_country
- **Type:** string (ISO country code)
- **Nullable:** Yes
- **Description:** Country associated with the billing address of the payment method.
- **Notes:** Not inferred from IP or customer data unless explicitly validated. Missing values are retained.

---

### processing_fee
- **Type:** decimal (fixed precision)
- **Nullable:** Yes
- **Description:** Fee charged by the payment processor for the transaction.
- **Notes:** NULL may indicate fee-free transactions or delayed fee calculation. Values are not defaulted to zero without explicit business confirmation.

---

### ip_address
- **Type:** string
- **Nullable:** No
- **Description:** IP address from which the transaction originated.
- **Notes:** Stored as string to support both IPv4 and IPv6 formats. Format validation is performed separately.

---

### email
- **Type:** string
- **Nullable:** Yes
- **Description:** Email address associated with the transaction or customer.
- **Notes:** Missing values are common for guest checkouts or privacy-restricted transactions.

---

### phone
- **Type:** string
- **Nullable:** Yes
- **Description:** Phone number associated with the transaction or customer.
- **Notes:** Stored as string to preserve formatting and leading characters. Missing values are expected.

---

## Data Quality Flags

The following boolean fields are derived during cleaning to make data quality explicit:

### is_anonymous_customer
- Indicates transactions without a customer_id.

### is_missing_amount
- Indicates transactions with no monetary amount.

### is_missing_currency
- Indicates transactions with missing currency information.

### is_missing_status
- Indicates transactions with missing processing status.

### is_financially_valid
- True when both amount and currency are present and valid.

---

## Usage Guidelines

- **Revenue and fee metrics** must filter on `is_financially_valid = true`.
- **Customer-level analysis** must exclude `is_anonymous_customer = true`.
- **Status-based KPIs** must exclude records with missing or unknown status.
- Missing values are preserved intentionally to avoid analytical distortion.

---

## Known Limitations

- Currency is not backfilled when missing.
- Card metadata may be incomplete due to tokenization.
- Processing fees may be delayed or absent for certain transaction types.

---

## Change Log

- Initial version created following raw-to-staging transformation.
- All assumptions and cleaning decisions documented in `cleaning_decisions.md`.

---
