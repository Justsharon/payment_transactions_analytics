#!/usr/bin/env python3
"""
run_export.py
Full Linux-to-BI export pipeline for payment transactions.
Handles duplicates, enforces BI CSV contract, writes export-ready CSV.
"""

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import pandas as pd
from export_func import export_transactions_bi_csv  # your refined export function


# -----------------------------
# 1. File paths
# -----------------------------
STAGING_PARQUET = Path("data/analytics/transactions_fact.parquet")
BI_CSV_OUTPUT = Path("data/analytics/transactions_bi.csv")
DUPLICATE_REPORT = Path("data/analytics/duplicate_transactions.csv")


# -----------------------------
# 2. Load staging Parquet
# -----------------------------
def load_staging(parquet_path: Path) -> pd.DataFrame:
    if not parquet_path.exists() or parquet_path.stat().st_size == 0:
        raise FileNotFoundError(f"Staging Parquet missing or empty: {parquet_path}")
    try:
        df = pd.read_parquet(parquet_path)
    except Exception as e:
        raise ValueError(f"Failed to read Parquet: {e}")
    return df


# -----------------------------
# 3. Preprocess for BI contract
# -----------------------------
def preprocess_for_bi(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    # 3.1 Rename timestamp if needed and ensure datetime
    if "timestamp" not in df.columns:
        df["timestamp"] = pd.NaT
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)

    # 3.2 Ensure all BI flags exist
    BI_FLAGS = [
        "is_anonymous_customer",
        "is_financially_valid",
        "is_missing_currency",
        "is_missing_status",
    ]
    for flag in BI_FLAGS:
        if flag not in df.columns:
            df[flag] = False

    # 3.3 Ensure all other contract columns exist
    CONTRACT_COLUMNS = [
        "transaction_id",
        "timestamp",
        "customer_id",
        "merchant_name",
        "amount",
        "currency",
        "payment_method",
        "status",
        "card_last4",
        "billing_country",
        "processing_fee",
        *BI_FLAGS,
    ]
    for col in CONTRACT_COLUMNS:
        if col not in df.columns:
            if col.startswith("is_"):
                df[col] = False
            elif col in ["amount", "processing_fee"]:
                df[col] = None
            else:
                df[col] = ""

    # 3.4 Drop extra columns automatically
    df = df[CONTRACT_COLUMNS]

    # 3.5 Detect duplicates
    duplicates = df[df.duplicated(subset=["transaction_id"], keep=False)]
    if not duplicates.empty:
        print(f"Warning: {duplicates.shape[0]} duplicate transaction_id rows detected.")
        duplicates.to_csv(DUPLICATE_REPORT, index=False)
        print(f"Duplicate report written to {DUPLICATE_REPORT}")
        # Keep only last occurrence for export
        df = df.sort_values("timestamp").drop_duplicates(subset=["transaction_id"], keep="last")

    return df


# -----------------------------
# 4. Main execution
# -----------------------------
def main():
    print("Loading staging Parquet...")
    df = load_staging(STAGING_PARQUET)
    print(f"Staging loaded: {df.shape[0]} rows, {df.shape[1]} columns")

    print("Preprocessing for BI export...")
    df = preprocess_for_bi(df)

    print("Exporting to BI CSV...")
    export_transactions_bi_csv(df, BI_CSV_OUTPUT)
    print(f"BI CSV successfully written to {BI_CSV_OUTPUT}")


# -----------------------------
# 5. Entry point
# -----------------------------
if __name__ == "__main__":
    main()
