"""
data_transformation.py

Cleans and standardises raw payment transaction data.
Produces a staging Parquet file ready for MySQL load and BI export.

Responsibilities:
  - Enforce schema and data types
  - Normalise currency, country, status, payment_method values
  - Detect and isolate duplicate transaction_ids
  - Add data quality boolean flags
  - Preserve financial precision using Decimal throughout
  - Never silently coerce or impute without an explicit decision

Output: data/analytics/transactions_fact.parquet
"""

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from pathlib import Path
import pandas as pd

# ─────────────────────────────────────────────
# File paths
# ─────────────────────────────────────────────
RAW_CSV            = Path("data/raw/payment_transactions_large.csv")
STAGING_PARQUET    = Path("data/analytics/transactions_fact.parquet")
DUPLICATE_REPORT   = Path("data/analytics/duplicate_transactions.csv")

STAGING_PARQUET.parent.mkdir(parents=True, exist_ok=True)

# ─────────────────────────────────────────────
# 1. Controlled vocabulary maps
# ─────────────────────────────────────────────

# BUG FIX: load_data.py only mapped ~10 country variants.
# The actual data contains 35+ variants. Every known variant
# is mapped here so the BI export is clean before Power BI sees it.
COUNTRY_MAP: dict[str, str] = {
    # United States
    "us": "US", "usa": "US", "u.s.": "US", "u.s.a.": "US",
    "united states": "US", "united states of america": "US",
    # Canada
    "ca": "CA", "can": "CA", "canada": "CA",
    # United Kingdom
    "gb": "GB", "uk": "GB", "united kingdom": "GB",
    "england": "GB", "scotland": "GB", "wales": "GB", "britain": "GB",
    # Germany
    "de": "DE", "germany": "DE", "deutschland": "DE",
    # France
    "fr": "FR", "france": "FR",
    # Spain
    "es": "ES", "spain": "ES", "españa": "ES",
    # Italy
    "it": "IT", "italy": "IT", "italia": "IT",
    # Japan
    "jp": "JP", "japan": "JP",
    # Brazil
    "br": "BR", "brazil": "BR", "brasil": "BR",
    # India
    "in": "IN", "india": "IN",
    # Australia
    "au": "AU", "aus": "AU", "australia": "AU",
    # Mexico
    "mx": "MX", "mexico": "MX",
    # China
    "cn": "CN", "china": "CN",
    # Other valid ISO codes pass through (handled below)
}

# BUG FIX: load_data.py mapped 'complete' → 'completed' but missed
# 'success', 'failure', 'cancelled'. All raw variants consolidated here
# so downstream SQL and Power BI never see duplicate semantic values.
STATUS_MAP: dict[str, str] = {
    "complete":  "completed",
    "success":   "completed",
    "failure":   "failed",
    "cancelled": "canceled",   # normalise British spelling to single form
}

# Currency: only casing issues in this dataset — uppercasing handles it.
# No aliasing needed beyond that.

# ─────────────────────────────────────────────
# 2. Decimal helpers
# ─────────────────────────────────────────────

def to_decimal(value) -> Decimal | None:
    """
    Convert a value to a fixed-precision Decimal (2dp, ROUND_HALF_UP).
    Returns None for null / unparseable input.
    Never casts through float — avoids IEEE 754 rounding errors.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


# ─────────────────────────────────────────────
# 3. Load
# ─────────────────────────────────────────────

def load_raw(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Raw file not found: {path}")
    df = pd.read_csv(path, dtype=str)   # read everything as string first
    print(f"Loaded {len(df):,} rows from {path}")
    return df


# ─────────────────────────────────────────────
# 4. Validate critical fields
# ─────────────────────────────────────────────

def validate_critical(df: pd.DataFrame) -> None:
    """
    Hard-fail if primary-key or timestamp columns contain nulls.
    These cannot be imputed — a missing transaction_id is unrecoverable.
    """
    if df["transaction_id"].isna().any():
        raise ValueError("CRITICAL: transaction_id contains NULL values. Pipeline halted.")
    if df["timestamp"].isna().all():
        # All-null timestamp column suggests a load error, not normal missingness
        raise ValueError("CRITICAL: timestamp column is entirely NULL. Pipeline halted.")


# ─────────────────────────────────────────────
# 5. Duplicate detection
# ─────────────────────────────────────────────

def handle_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """
    Identify duplicate transaction_ids, write a report, and deduplicate.
    Retains the first occurrence — assumes earlier rows are more reliable
    (consistent with source system ordering by created_at).
    """
    dupes = df[df.duplicated(subset=["transaction_id"], keep=False)].copy()

    if dupes.empty:
        print("No duplicate transaction_ids detected.")
        return df

    print(f"  WARNING: {len(dupes):,} rows share a duplicate transaction_id "
          f"({dupes['transaction_id'].nunique():,} affected IDs).")

    dupes.to_csv(DUPLICATE_REPORT, index=False)
    print(f"   Duplicate report written → {DUPLICATE_REPORT}")

    df = df.drop_duplicates(subset=["transaction_id"], keep="first")
    print(f"   After deduplication: {len(df):,} rows remain.")
    return df


# ─────────────────────────────────────────────
# 6. Type casting and normalisation
# ─────────────────────────────────────────────

def cast_and_normalise(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # ── transaction_id ──────────────────────────────
    df["transaction_id"] = df["transaction_id"].astype(str).str.strip()

    # ── timestamp ───────────────────────────────────
    # Parse to UTC-aware datetime; unparseable → NaT (flagged below)
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)

    # ── customer_id ─────────────────────────────────
    df["customer_id"] = df["customer_id"].astype(str).str.strip().replace("nan", None)

    # ── merchant_name ───────────────────────────────
    df["merchant_name"] = df["merchant_name"].astype(str).str.strip().replace("nan", None)

    # ── amount & processing_fee (Decimal, never float) ──
    df["amount"]         = df["amount"].apply(to_decimal)
    df["processing_fee"] = df["processing_fee"].apply(to_decimal)

    # ── currency ────────────────────────────────────
    # BUG FIX: mixed casing (usd/USD/eur/EUR) made it into the BI CSV
    # because normalisation was applied inconsistently between scripts.
    # Single authoritative normalisation here; all downstream scripts
    # read from staging Parquet so they inherit the clean value.
    df["currency"] = (
        df["currency"]
        .astype(str).str.strip().str.upper()
        .replace("NAN", None)
    )
    # Invalidate anything that is not a 3-character ISO 4217 code
    df.loc[df["currency"].str.len() != 3, "currency"] = None

    # ── payment_method ──────────────────────────────
    df["payment_method"] = (
        df["payment_method"]
        .astype(str).str.strip().str.lower()
        .replace("nan", None)
    )

    # ── status ──────────────────────────────────────
    # BUG FIX: 'success', 'complete', 'failure', 'cancelled' were left as
    # raw variants in the BI export. Consolidated here to four canonical
    # values: completed, failed, canceled, pending, refund, reversed,
    # declined, error, expired, timeout, processing, unknown.
    df["status"] = (
        df["status"]
        .astype(str).str.strip().str.lower()
        .replace("nan", None)
    )
    df["status"] = df["status"].replace(STATUS_MAP)

    # ── card_last4 ──────────────────────────────────
    df["card_last4"] = (
        df["card_last4"]
        .astype(str).str.strip().str.zfill(4)   # preserve leading zeros
        .replace("nan", None).replace("0000", None)  # zfill artefact on null
    )

    # ── billing_country ─────────────────────────────
    # BUG FIX: load_data.py mapping covered only ~10 variants.
    # 28 additional variants (Italia, JAPAN, Deutschland, etc.) were
    # passing through to the BI CSV uncleaned.
    raw_country = df["billing_country"].astype(str).str.strip().replace("nan", None)
    df["billing_country"] = (
        raw_country
        .str.lower()                     # normalise for map lookup
        .map(lambda v: COUNTRY_MAP.get(v, v) if pd.notna(v) else None)
        .str.upper()
    )
    # Any remaining non-ISO-2 value → XX (unknown)
    df.loc[
        df["billing_country"].notna() & (df["billing_country"].str.len() != 2),
        "billing_country"
    ] = "XX"

    # ── contact fields (no imputation, trim only) ────
    for col in ["ip_address", "email", "phone"]:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip().replace("nan", None)

    return df


# ─────────────────────────────────────────────
# 7. Data quality flags
# ─────────────────────────────────────────────

def add_quality_flags(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add boolean quality flags as explicit columns.
    These make data quality observable in SQL and Power BI
    without requiring callers to re-derive them from nulls.
    """
    df = df.copy()

    df["is_missing_timestamp"]    = df["timestamp"].isna().astype(int)
    df["is_anonymous_customer"]   = df["customer_id"].isna().astype(int)
    df["is_missing_amount"]       = df["amount"].isna().astype(int)
    df["is_missing_currency"]     = df["currency"].isna().astype(int)
    df["is_missing_status"]       = df["status"].isna().astype(int)
    df["is_invalid_country"]      = (
        df["billing_country"].isna() | (df["billing_country"] == "XX")
    ).astype(int)

    # Financially valid: has amount, currency, and a non-null status
    df["is_financially_valid"] = (
        df["amount"].notna() &
        df["currency"].notna() &
        df["status"].notna()
    ).astype(int)

    # BUG FIX: sentinel fill for timestamp happens HERE, after flagging.
    # Previously the sentinel was only in load_data.py, which is NOT called
    # by run_export.py — so 83% of timestamps were NaN in the BI CSV.
    # Filling after the flag ensures the flag accurately reflects source truth.
    df["timestamp"] = df["timestamp"].fillna(pd.Timestamp("1900-01-01 00:00:00", tz="UTC"))

    return df


# ─────────────────────────────────────────────
# 8. Quality summary
# ─────────────────────────────────────────────

def print_quality_summary(df: pd.DataFrame) -> None:
    n = len(df)
    flag_cols = [c for c in df.columns if c.startswith("is_")]
    print("\n── Data Quality Summary ──────────────────────")
    print(f"  Total records:          {n:>8,}")
    for col in flag_cols:
        count = df[col].sum()
        print(f"  {col:<30} {count:>6,}  ({count/n*100:5.1f}%)")
    print("─────────────────────────────────────────────\n")


# ─────────────────────────────────────────────
# 9. Write staging Parquet
# ─────────────────────────────────────────────

def write_staging(df: pd.DataFrame, path: Path) -> None:
    """
    Serialize to Parquet.
    Decimal columns are cast to string first — Parquet has no native
    Decimal type and float conversion would defeat the precision policy.
    """
    df = df.copy()
    for col in ["amount", "processing_fee"]:
        df[col] = df[col].apply(
            lambda v: str(v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if v is not None else None
        )
    df.to_parquet(path, index=False)
    print(f"Staging Parquet written → {path}  ({len(df):,} rows)")


# ─────────────────────────────────────────────
# 10. Main
# ─────────────────────────────────────────────

def main() -> None:
    df = load_raw(RAW_CSV)
    validate_critical(df)
    df = handle_duplicates(df)
    df = cast_and_normalise(df)
    df = add_quality_flags(df)
    print_quality_summary(df)
    write_staging(df, STAGING_PARQUET)
    print("Transformation complete.")


if __name__ == "__main__":
    main()