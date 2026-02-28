-- analysis.sql
--
-- Analytical queries for payment transactions.
-- Run these individually or in a query tool — do NOT run the entire file.
--
-- All queries use vw_transactions_enriched which:
--   - Excludes sentinel timestamp rows (is_missing_timestamp = 0)
--   - Provides is_success / is_failed / is_pending flags
--   - Provides derived date parts
--
-- Prerequisites: schema.sql must have been run and data must be loaded.

USE payment_transactions;


-- ═══════════════════════════════════════════
-- SECTION 1: OPERATIONAL METRICS
-- ═══════════════════════════════════════════

-- 1.1 Daily transaction success rate
SELECT
    transaction_date,
    COUNT(*)                                                   AS total,
    SUM(is_success)                                            AS successful,
    ROUND(SUM(is_success) / COUNT(*) * 100, 2)                AS success_rate_pct
FROM vw_transactions_enriched
GROUP BY transaction_date
ORDER BY transaction_date;


-- 1.2 Status breakdown (canonical values post-normalisation)
SELECT
    status,
    COUNT(*) AS transaction_count
FROM vw_transactions_enriched
GROUP BY status
ORDER BY transaction_count DESC;


-- 1.3 Average transaction value (overall)
SELECT
    ROUND(AVG(amount), 2) AS avg_transaction_value
FROM vw_transactions_enriched
WHERE is_financially_valid = 1;


-- 1.4 Monthly average transaction value
SELECT
    transaction_year,
    transaction_month,
    ROUND(AVG(amount), 2) AS avg_transaction_value
FROM vw_transactions_enriched
WHERE is_financially_valid = 1
GROUP BY transaction_year, transaction_month
ORDER BY transaction_year, transaction_month;


-- 1.5 Geographic concentration (all countries)
SELECT
    billing_country,
    COUNT(*) AS transaction_count
FROM vw_transactions_enriched
GROUP BY billing_country
ORDER BY transaction_count DESC;


-- 1.6 Top-3 country concentration percentage
WITH ranked AS (
    SELECT
        billing_country,
        COUNT(*) AS cnt,
        RANK() OVER (ORDER BY COUNT(*) DESC) AS rnk
    FROM vw_transactions_enriched
    GROUP BY billing_country
)
SELECT
    ROUND(
        SUM(CASE WHEN rnk <= 3 THEN cnt ELSE 0 END) /
        SUM(cnt) * 100,
    2) AS top3_concentration_pct
FROM ranked;


-- ═══════════════════════════════════════════
-- SECTION 2: BUSINESS METRICS
-- ═══════════════════════════════════════════

-- 2.1 Total Payment Volume (TPV) — successful transactions only
SELECT
    ROUND(SUM(amount), 2) AS total_payment_volume
FROM vw_transactions_enriched
WHERE is_success = 1
  AND is_financially_valid = 1;


-- 2.2 Total Revenue (processing fees on successful transactions)
SELECT
    ROUND(SUM(processing_fee), 2) AS total_revenue
FROM vw_transactions_enriched
WHERE is_success = 1;


-- 2.3 Average Revenue Per Transaction (ARPT)
SELECT
    ROUND(SUM(processing_fee) / COUNT(*), 2) AS avg_revenue_per_transaction
FROM vw_transactions_enriched
WHERE is_success = 1;


-- 2.4 Average fee-to-amount ratio
SELECT
    ROUND(AVG(processing_fee / amount), 4) AS avg_fee_ratio
FROM vw_transactions_enriched
WHERE amount > 0
  AND processing_fee IS NOT NULL;


-- ═══════════════════════════════════════════
-- SECTION 3: PAYMENT METHOD ANALYSIS
-- ═══════════════════════════════════════════

-- 3.1 Payment method distribution
SELECT
    payment_method,
    COUNT(*)                                              AS txn_count,
    ROUND(COUNT(*) / SUM(COUNT(*)) OVER () * 100, 2)     AS pct_share
FROM vw_transactions_enriched
GROUP BY payment_method
ORDER BY txn_count DESC;


-- 3.2 Country × payment method affinity
-- Answers: within each country, what share of transactions uses each payment method?
SELECT
    billing_country,
    payment_method,
    COUNT(*)                                                              AS method_count,
    SUM(COUNT(*)) OVER (PARTITION BY billing_country)                    AS country_total,
    ROUND(
        COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (PARTITION BY billing_country),
    2)                                                                    AS affinity_pct
FROM vw_transactions_enriched
GROUP BY billing_country, payment_method
ORDER BY billing_country, affinity_pct DESC;


-- ═══════════════════════════════════════════
-- SECTION 4: FAILURE / RISK PATTERNS
-- ═══════════════════════════════════════════

-- 4.1 Failure pattern by payment method and country
SELECT
    payment_method,
    billing_country,
    COUNT(*) AS failed_count
FROM vw_transactions_enriched
WHERE is_failed = 1
GROUP BY payment_method, billing_country
ORDER BY failed_count DESC;


-- ═══════════════════════════════════════════
-- SECTION 5: MERCHANT ANALYSIS
-- ═══════════════════════════════════════════

-- 5.1 Merchant Pareto (cumulative revenue concentration)
WITH merchant_revenue AS (
    SELECT
        merchant_name,
        SUM(amount) AS total_amount
    FROM vw_transactions_enriched
    WHERE is_success = 1
      AND is_financially_valid = 1
    GROUP BY merchant_name
),
ranked AS (
    SELECT
        merchant_name,
        total_amount,
        SUM(total_amount) OVER ()                         AS grand_total,
        SUM(total_amount) OVER (ORDER BY total_amount DESC) AS cumulative_amount
    FROM merchant_revenue
)
SELECT
    merchant_name,
    ROUND(total_amount, 2)                            AS revenue,
    ROUND(cumulative_amount / grand_total * 100, 2)   AS cumulative_pct
FROM ranked
ORDER BY cumulative_amount;


-- 5.2 Top-10 merchant revenue concentration
WITH merchant_revenue AS (
    SELECT
        merchant_name,
        SUM(amount) AS revenue
    FROM vw_transactions_enriched
    WHERE is_success = 1
    GROUP BY merchant_name
),
ranked AS (
    SELECT
        merchant_name,
        revenue,
        RANK() OVER (ORDER BY revenue DESC) AS rnk
    FROM merchant_revenue
)
SELECT
    ROUND(
        SUM(CASE WHEN rnk <= 10 THEN revenue ELSE 0 END) /
        SUM(revenue) * 100,
    2) AS top10_revenue_pct
FROM ranked;


-- ═══════════════════════════════════════════
-- SECTION 6: CUSTOMER METRICS
-- ═══════════════════════════════════════════

-- 6.1 Customer repeat rate
WITH customer_tx_counts AS (
    SELECT
        customer_id,
        COUNT(*) AS tx_count
    FROM vw_transactions_enriched
    WHERE is_anonymous_customer = 0
    GROUP BY customer_id
)
SELECT
    ROUND(
        SUM(CASE WHEN tx_count > 1 THEN 1 ELSE 0 END) /
        COUNT(*) * 100,
    2) AS repeat_rate_pct
FROM customer_tx_counts;


-- 6.2 New customer acquisition by month (cohort entry point)
WITH first_txn AS (
    SELECT
        customer_id,
        MIN(timestamp) AS first_transaction
    FROM vw_transactions_enriched
    WHERE is_anonymous_customer = 0
    GROUP BY customer_id
)
SELECT
    DATE_FORMAT(first_transaction, '%Y-%m') AS cohort_month,
    COUNT(*)                                AS new_customers
FROM first_txn
GROUP BY cohort_month
ORDER BY cohort_month;


-- 6.3 Month-over-month new customer growth
WITH monthly AS (
    SELECT
        DATE_FORMAT(first_transaction, '%Y-%m') AS cohort_month,
        COUNT(*) AS new_customers
    FROM (
        SELECT
            customer_id,
            MIN(timestamp) AS first_transaction
        FROM vw_transactions_enriched
        WHERE is_anonymous_customer = 0
        GROUP BY customer_id
    ) t
    GROUP BY cohort_month
)
SELECT
    cohort_month,
    new_customers,
    LAG(new_customers) OVER (ORDER BY cohort_month)  AS prev_month,
    ROUND(
        (new_customers - LAG(new_customers) OVER (ORDER BY cohort_month)) /
        NULLIF(LAG(new_customers) OVER (ORDER BY cohort_month), 0) * 100,
    2) AS mom_growth_pct
FROM monthly;


-- 6.4 Monthly cohort retention
WITH customer_activity AS (
    SELECT
        t.customer_id,
        DATE_FORMAT(f.first_tx_date, '%Y-%m') AS cohort_month,
        DATE_FORMAT(t.timestamp,     '%Y-%m') AS activity_month
    FROM vw_transactions_enriched t
    JOIN vw_customer_first_tx f
        ON t.customer_id = f.customer_id
    WHERE t.is_anonymous_customer = 0
)
SELECT
    cohort_month,
    activity_month,
    COUNT(DISTINCT customer_id) AS active_customers
FROM customer_activity
GROUP BY cohort_month, activity_month
ORDER BY cohort_month, activity_month;


-- ═══════════════════════════════════════════
-- SECTION 7: TIME-SERIES METRICS
-- ═══════════════════════════════════════════

-- 7.1 7-day rolling transaction volume
SELECT
    transaction_date,
    total_amount,
    SUM(total_amount) OVER (
        ORDER BY transaction_date
        ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
    ) AS rolling_7d_volume
FROM daily_transaction_summary
ORDER BY transaction_date;


-- 7.2 Peak transaction hours (top 3)
-- BUG FIX: original used LIMIT 3 which is non-deterministic when hours
-- have equal counts. RANK() handles ties correctly.
SELECT *
FROM (
    SELECT
        transaction_hour,
        COUNT(*) AS transaction_count,
        RANK() OVER (ORDER BY COUNT(*) DESC) AS rnk
    FROM vw_transactions_enriched
    GROUP BY transaction_hour
) ranked
WHERE rnk <= 3
ORDER BY transaction_count DESC;


-- ═══════════════════════════════════════════
-- SECTION 8: CROSS-BORDER RATIO
-- ═══════════════════════════════════════════

-- 8.1 Cross-border transaction percentage (non-US as baseline)
-- Note: update 'US' to your primary market country code if different.
SELECT
    ROUND(
        SUM(CASE WHEN billing_country <> 'US' THEN 1 ELSE 0 END) /
        COUNT(*) * 100,
    2) AS cross_border_pct
FROM vw_transactions_enriched
WHERE is_invalid_country = 0;   -- exclude unmapped countries from rat