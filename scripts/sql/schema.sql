-- schema.sql
--
-- Database schema for payment_transactions.
-- Run this file ONCE to set up the database before loading data.
--
-- BUG FIX: The original payment_transactions.sql mixed DDL (CREATE TABLE,
-- ALTER TABLE, CREATE INDEX, CREATE VIEW) with analytical SELECT queries.
-- Anyone running the file to set up the database would also accidentally
-- execute exploratory queries. DDL and analysis are now in separate files.
--
-- Run order:
--   1. sql/schema.sql   ← this file (run once)
--   2. python load_data.py
--   3. sql/analysis.sql (ad-hoc, run queries individually)

USE payment_transactions;

-- ─────────────────────────────────────────────
-- Core transactions table
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id   VARCHAR(64)    NOT NULL,
    timestamp        DATETIME(6)    NOT NULL,
    customer_id      VARCHAR(64)    NULL,
    merchant_name    VARCHAR(255)   NULL,
    amount           DECIMAL(18,2)  NULL,
    currency         CHAR(3)        NULL,
    payment_method   VARCHAR(32)    NULL,
    status           VARCHAR(32)    NULL,
    card_last4       CHAR(4)        NULL,
    billing_country  CHAR(2)        NULL,
    processing_fee   DECIMAL(18,2)  NULL,
    ip_address       VARCHAR(45)    NULL,
    email            VARCHAR(255)   NULL,
    phone            VARCHAR(32)    NULL,
    created_at       TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,

    -- Data quality flags (set during Python cleaning pipeline)
    is_anonymous_customer   TINYINT(1) NOT NULL DEFAULT 0
        COMMENT 'customer_id is NULL or absent',
    is_missing_amount       TINYINT(1) NOT NULL DEFAULT 0
        COMMENT 'amount was NULL in source data',
    is_missing_currency     TINYINT(1) NOT NULL DEFAULT 0
        COMMENT 'currency was NULL in source data',
    is_missing_status       TINYINT(1) NOT NULL DEFAULT 0
        COMMENT 'status was NULL in source data',
    is_missing_timestamp    TINYINT(1) NOT NULL DEFAULT 0
        COMMENT 'timestamp was NULL in source data (row uses 1900-01-01 sentinel)',
    is_invalid_country      TINYINT(1) NOT NULL DEFAULT 0
        COMMENT 'billing_country could not be mapped to a valid ISO 3166-1 code',
    is_financially_valid    TINYINT(1) NOT NULL DEFAULT 1
        COMMENT 'record has amount, currency, and a non-null status',

    CONSTRAINT pk_transactions PRIMARY KEY (transaction_id)
);

-- ─────────────────────────────────────────────
-- Indexes
-- ─────────────────────────────────────────────
-- Composite indexes on (column, timestamp) support the most common
-- query pattern: filter by dimension, order or aggregate by time.

CREATE INDEX idx_timestamp
    ON transactions (timestamp);

CREATE INDEX idx_status_timestamp
    ON transactions (status, timestamp);

CREATE INDEX idx_customer_timestamp
    ON transactions (customer_id, timestamp);

CREATE INDEX idx_merchant_timestamp
    ON transactions (merchant_name, timestamp);

CREATE INDEX idx_country_timestamp
    ON transactions (billing_country, timestamp);

CREATE INDEX idx_payment_method_timestamp
    ON transactions (payment_method, timestamp);

-- ─────────────────────────────────────────────
-- Enriched view
-- ─────────────────────────────────────────────
-- Adds derived date parts and canonical success/failed/pending flags.
-- All analytical queries should reference this view, not the base table.
--
-- BUG FIX: The original view used LOWER(status) IN ('completed','success')
-- but 'success' and 'complete' are now normalised to 'completed' in the
-- Python pipeline, so the LOWER() check on those variants is redundant.
-- The view still checks them for safety in case older data exists.

CREATE OR REPLACE VIEW vw_transactions_enriched AS
SELECT
    transaction_id,
    timestamp,
    DATE(timestamp)  AS transaction_date,
    YEAR(timestamp)  AS transaction_year,
    MONTH(timestamp) AS transaction_month,
    HOUR(timestamp)  AS transaction_hour,
    customer_id,
    merchant_name,
    amount,
    processing_fee,
    currency,
    payment_method,
    status,
    billing_country,
    is_financially_valid,
    is_anonymous_customer,
    is_missing_timestamp,
    is_invalid_country,

    CASE
        WHEN status IN ('completed', 'success', 'complete') THEN 1
        ELSE 0
    END AS is_success,

    CASE
        WHEN status IN (
            'canceled', 'cancelled', 'declined', 'error',
            'expired', 'failed', 'failure', 'refund',
            'reversed', 'timeout'
        ) THEN 1
        ELSE 0
    END AS is_failed,

    CASE
        WHEN status IN ('pending', 'processing', 'unknown') THEN 1
        ELSE 0
    END AS is_pending

FROM transactions
WHERE is_missing_timestamp = 0;  -- exclude sentinel rows from all analytics

-- ─────────────────────────────────────────────
-- Customer first transaction view
-- ─────────────────────────────────────────────

CREATE OR REPLACE VIEW vw_customer_first_tx AS
SELECT
    customer_id,
    MIN(timestamp) AS first_tx_date
FROM transactions
WHERE is_anonymous_customer = 0
GROUP BY customer_id;

-- ─────────────────────────────────────────────
-- Daily summary table
-- ─────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS daily_transaction_summary (
    transaction_date         DATE         NOT NULL,
    total_transactions       INT          NOT NULL DEFAULT 0,
    successful_transactions  INT          NOT NULL DEFAULT 0,
    failed_transactions      INT          NOT NULL DEFAULT 0,
    total_amount             DECIMAL(18,2) NULL,
    total_processing_fee     DECIMAL(18,2) NULL,

    PRIMARY KEY (transaction_date)
);

-- Populate / refresh daily summary
-- Re-run this INSERT after new data is loaded.
INSERT INTO daily_transaction_summary
    (transaction_date, total_transactions, successful_transactions,
     failed_transactions, total_amount, total_processing_fee)
SELECT
    transaction_date,
    COUNT(*)                AS total_transactions,
    SUM(is_success)         AS successful_transactions,
    SUM(is_failed)          AS failed_transactions,
    SUM(amount)             AS total_amount,
    SUM(processing_fee)     AS total_processing_fee
FROM vw_transactions_enriched
GROUP BY transaction_date
ON DUPLICATE KEY UPDATE
    total_transactions      = VALUES(total_transactions),
    successful_transactions = VALUES(successful_transactions),
    failed_transactions     = VALUES(failed_transactions),
    total_amount            = VALUES(total_amount),
    total_processing_fee    = VALUES(total_processing_fee);