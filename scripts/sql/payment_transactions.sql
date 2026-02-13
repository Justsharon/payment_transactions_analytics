USE payment_transactions;

CREATE TABLE transactions (
    transaction_id   VARCHAR(64)  NOT NULL,
    timestamp        DATETIME(6)   NOT NULL,
    customer_id      VARCHAR(64)   NULL,
    merchant_name    VARCHAR(255)  NULL,
    amount           DECIMAL(18,2) NULL,
    currency         CHAR(3)       NULL,
    payment_method   VARCHAR(32)   NULL,
    status           VARCHAR(32)   NULL,
    card_last4       CHAR(4)       NULL,
    billing_country  CHAR(2)       NULL,
    processing_fee   DECIMAL(18,2) NULL,
    ip_address       VARCHAR(45)   NULL,
    email            VARCHAR(255)  NULL,
    phone            VARCHAR(32)   NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT pk_transactions PRIMARY KEY (transaction_id)
);

ALTER TABLE transactions
ADD COLUMN is_anonymous_customer TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'Customer ID is NULL or anonymous',
ADD COLUMN is_missing_amount TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'Amount field was NULL in source',
ADD COLUMN is_missing_currency TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'Currency field was NULL in source',
ADD COLUMN is_missing_status TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'Status field was NULL in source',
ADD COLUMN is_financially_valid TINYINT(1) NOT NULL DEFAULT 1 COMMENT 'Record has amount, currency, and valid status';

ALTER TABLE transactions
ADD COLUMN is_missing_timestamp TINYINT(1) NOT NULL DEFAULT 0 COMMENT 'Timestamp was NULL in source data';


ALTER TABLE transactions
ADD COLUMN is_invalid_country TINYINT(1) NOT NULL DEFAULT 0 
COMMENT 'Country code was invalid or non-standard in source';


SHOW COLUMNS FROM transactions LIKE 'is_%';

SELECT * FROM transactions t ;

SELECT * FROM transactions 
WHERE is_financially_valid = 1 
  AND is_missing_timestamp = 0;

SELECT 
    COUNT(*) as total_records,
    SUM(is_missing_timestamp) as missing_timestamps,
    SUM(is_invalid_country) as invalid_countries,
    SUM(is_financially_valid) as financially_valid
FROM transactions;

CREATE INDEX idx_timestamp ON transactions (timestamp);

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

CREATE OR REPLACE VIEW vw_transactions_enriched AS
SELECT
    transaction_id,
    timestamp,
    DATE(timestamp) AS transaction_date,
    YEAR(timestamp) AS transaction_year,
    MONTH(timestamp) AS transaction_month,
    customer_id,
    merchant_name,
    amount,
    processing_fee,
    currency,
    payment_method,
    status,
    billing_country,

    CASE 
        WHEN LOWER(status) IN ('completed', 'success') THEN 1
        ELSE 0
    END AS is_success,

    CASE
        WHEN LOWER(status) IN ('canceled','cancelled','declined','error','expired','failed','failure','refund','reversed','timeout') THEN 1
        ELSE 0
    END AS is_failed,

    CASE
        WHEN LOWER(status) IN ('pending','processing','unknown') THEN 1
        ELSE 0
    END AS is_pending

FROM transactions;

-- test view
SELECT
    SUM(is_success) AS total_success,
    SUM(is_failed) AS total_failed,
    SUM(is_pending) AS total_pending,
    COUNT(*) AS total_transactions
FROM vw_transactions_enriched;


CREATE TABLE daily_transaction_summary (
    transaction_date DATE PRIMARY KEY,
    total_transactions INT,
    successful_transactions INT,
    failed_transactions INT,
    total_amount DECIMAL(18,2),
    total_processing_fee DECIMAL(18,2)
);

INSERT INTO daily_transaction_summary
SELECT
    transaction_date,
    COUNT(*) AS total_transactions,
    SUM(is_success) AS successful_transactions,
    SUM(is_failed) AS failed_transactions,
    SUM(amount),
    SUM(processing_fee)
FROM vw_transactions_enriched
GROUP BY transaction_date;

-- 1. INSIGHT METRICS
-- transaction success rate
SELECT
    transaction_date,
    ROUND(SUM(is_success) / COUNT(*) * 100, 2) AS success_rate_percent
FROM vw_transactions_enriched
GROUP BY transaction_date
ORDER BY transaction_date;

-- Check the different status categories
SELECT
    COUNT(*),
    status
FROM transactions t 
GROUP BY t.status ;

-- average transaction value
SELECT
    AVG(amount) AS avg_transaction_value
FROM vw_transactions_enriched;


-- monthly average transaction value
SELECT 
	transaction_year,
	transaction_month,
	AVG(amount) AS avg_transaction_value
FROM vw_transactions_enriched
GROUP BY transaction_year, transaction_month;

-- geographic concentration
SELECT 
	billing_country,
	count(*) AS transaction_count
FROM vw_transactions_enriched vte 
GROUP BY billing_country 
ORDER BY transaction_count DESC;

-- Find the top three concentration
WITH ranked AS (
	SELECT 
		billing_country,
		COUNT(*) AS count,
		RANK() OVER (ORDER BY COUNT(*) DESC) rnk
	FROM vw_transactions_enriched
	GROUP BY billing_country
)

SELECT 
	ROUND(SUM(CASE WHEN rnk <= 3 THEN count ELSE 0 END)/
	SUM(count) * 100, 2) AS top3_concentration_percent
FROM ranked;

-- 2. corelation metrics
-- 1. Fee-to-Amount Ratio
SELECT 
	AVG(processing_fee / amount) AS avg_fee_ratio
FROM vw_transactions_enriched vte 
WHERE amount > 0;

-- Customer repeat rate

WITH customer_tx_counts AS (
	SELECT 
		customer_id,
		COUNT(*) AS tx_count
	FROM vw_transactions_enriched vte 
	GROUP BY customer_id 
)
SELECT 
	ROUND(SUM(CASE WHEN tx_count > 1 THEN 1 ELSE 0 END) /
	COUNT(*) * 100, 2) AS repeat_rate_percent
FROM customer_tx_counts
	
-- Country-Payment Method Affinity
-- WITH payment_method_counts AS (
-- 	SELECT 
-- 		payment_method,
-- 		billing_country,
-- 		COUNT(*) AS pay_method_per_country_count
-- 	FROM vw_transactions_enriched vte 
-- 	GROUP BY payment_method, billing_country  
-- )
-- SELECT 
-- 	billing_country,
-- 	payment_method ,
-- 	SUM(pay_method_per_country_count) AS Total_Country_Transactions
-- FROM payment_method_counts 
-- GROUP BY billing_country, payment_method;

SELECT 
    billing_country,
    payment_method,
    -- 1. Count of specific method in that country
    COUNT(*) AS method_usage_count,
    
    -- 2. Total transactions in that country (the denominator)
    SUM(COUNT(*)) OVER (PARTITION BY billing_country) AS total_country_volume,
    
    -- 3. The Affinity Score (Percentage)
    ROUND(
        COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (PARTITION BY billing_country), 
        2
    ) AS affinity_percentage
FROM vw_transactions_enriched
GROUP BY billing_country, payment_method
ORDER BY billing_country, affinity_percentage DESC;

-- BUSINESS METRICS
-- 1. Total Payment Volume (TPV)

SELECT SUM(amount) AS total_payment_volume
FROM vw_transactions_enriched
WHERE is_success = True;

-- Revenue (Processing Fees)
SELECT SUM(processing_fee) AS total_revenue
FROM vw_transactions_enriched
WHERE is_success = True;

-- Average Revenue Per Transaction (ARPT)

SELECT
    SUM(processing_fee) / COUNT(*) AS avg_revenue_per_transaction
FROM vw_transactions_enriched
WHERE is_success = True;


-- PERFORMANCE INDICES
-- 1. Fraud / Failure Pattern

SELECT
    payment_method,
    billing_country,
    COUNT(*) AS failed_count
FROM vw_transactions_enriched
WHERE is_failed = 1
GROUP BY payment_method, billing_country
ORDER BY failed_count DESC;

-- 2. Merchant Concentration (Pareto)
WITH merchant_revenue AS (
    SELECT
        merchant_name,
        SUM(amount) AS total_amount
    FROM vw_transactions_enriched
    WHERE is_success = True
    GROUP BY merchant_name
),
ranked AS (
    SELECT
        merchant_name,
        total_amount,
        SUM(total_amount) OVER () AS grand_total,
        SUM(total_amount) OVER (ORDER BY total_amount DESC) AS cumulative_amount
    FROM merchant_revenue
)
SELECT
    merchant_name,
    total_amount,
    cumulative_amount / grand_total * 100 AS cumulative_percent
FROM ranked;

-- COHORT & CHURN LOGIC
-- First Transaction Date per Customer

CREATE OR REPLACE VIEW vw_customer_first_tx AS
SELECT
    customer_id,
    MIN(timestamp) AS first_tx_date
FROM transactions
GROUP BY customer_id;

-- Monthly Cohort Retention

WITH customer_activity AS (
    SELECT
        t.customer_id,
        DATE_FORMAT(f.first_tx_date, '%Y-%m') AS cohort_month,
        DATE_FORMAT(t.timestamp, '%Y-%m') AS activity_month
    FROM transactions t
    JOIN vw_customer_first_tx f
        ON t.customer_id = f.customer_id
)
SELECT
    cohort_month,
    activity_month,
    COUNT(DISTINCT customer_id) AS active_customers
FROM customer_activity
GROUP BY cohort_month, activity_month
ORDER BY cohort_month, activity_month;

-- 7 day rolling metrics

SELECT
    transaction_date,
    SUM(total_amount) OVER (
        ORDER BY transaction_date
        ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
    ) AS rolling_7d_volume
FROM daily_transaction_summary;

-- Peak Transaction Hours
SELECT
    HOUR(timestamp) AS hour_of_day,
    COUNT(*) AS transaction_count
FROM transactions
GROUP BY HOUR(timestamp)
ORDER BY transaction_count DESC
LIMIT 3;


-- top three transaction hours
SELECT *
FROM (
    SELECT
        HOUR(timestamp) AS hour_of_day,
        COUNT(*) AS transaction_count,
        RANK() OVER (ORDER BY COUNT(*) DESC) rnk
    FROM transactions
    GROUP BY HOUR(timestamp)
) t
WHERE rnk <= 3;

-- Payment Method Diversity
-- Distribution
SELECT
    payment_method,
    COUNT(*) AS txn_count,
    ROUND(COUNT(*) / SUM(COUNT(*)) OVER () * 100, 2) AS percent_share
FROM transactions
GROUP BY payment_method
ORDER BY txn_count DESC;

-- Merchant Concentration Score

WITH merchant_revenue AS (
    SELECT
        merchant_name,
        SUM(amount) AS revenue
    FROM transactions
    GROUP BY merchant_name
),
ranked AS (
    SELECT
        merchant_name,
        revenue,
        RANK() OVER (ORDER BY revenue DESC) rnk
    FROM merchant_revenue
)
SELECT
    ROUND(
        SUM(CASE WHEN rnk <= 10 THEN revenue ELSE 0 END)
        / SUM(revenue) * 100,
        2
    ) AS top10_revenue_percent
FROM ranked;

-- customer acquisition trend
WITH first_txn AS (
    SELECT
        customer_id,
        MIN(timestamp) AS first_transaction
    FROM transactions
    GROUP BY customer_id
)
SELECT
    DATE_FORMAT(first_transaction, '%Y-%m') AS cohort_month,
    COUNT(*) AS new_customers
FROM first_txn
GROUP BY cohort_month
ORDER BY cohort_month;

-- MoM growth
WITH monthly AS (
    SELECT
        DATE_FORMAT(first_transaction, '%Y-%m') AS cohort_month,
        COUNT(*) AS new_customers
    FROM (
        SELECT customer_id, MIN(timestamp) AS first_transaction
        FROM transactions
        GROUP BY customer_id
    ) t
    GROUP BY cohort_month
)
SELECT
    cohort_month,
    new_customers,
    ROUND(
        (new_customers - LAG(new_customers) OVER (ORDER BY cohort_month))
        / LAG(new_customers) OVER (ORDER BY cohort_month) * 100,
        2
    ) AS mom_growth_percent
FROM monthly;

-- cross border transaction ratio
SELECT
    ROUND(
        SUM(CASE WHEN billing_country <> 'US' THEN 1 ELSE 0 END)
        / COUNT(*) * 100,
        2
    ) AS cross_border_percent
FROM transactions;





