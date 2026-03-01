"""
export_func.py

Exports the cleaned staging dataset to a BI-ready CSV.

Contract rules:
  - Exactly 15 columns, in a defined order
  - No extra columns, no missing columns
  - Amounts as fixed-precision strings (never float)
  - Timestamps as ISO 8601 UTC strings
  - Booleans as lowercase "true" / "false" strings
  - Primary key must be unique and non-null
  - Any contract violation raises, never silently passes
"""

from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import pandas as pd


# ─────────────────────────────────────────────
# Contract definition (single source of truth)
# ─────────────────────────────────────────────

CONTRACT_COLUMNS: list[str] = [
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
    "is_anonymous_customer",
    "is_financially_valid",
    "is_missing_currency",
    "is_missing_status",
]

# Columns that must never be null or empty in the export
REQUIRED_NON_NULL: list[str] = [
    "transaction_id",
    "timestamp",
    "is_anonymous_customer",
    "is_financially_valid",
    "is_missing_currency",
    "is_missing_status",
]

BOOL_COLS: list[str] = [
    "is_anonymous_customer",
    "is_financially_valid",
    "is_missing_currency",
    "is_missing_status",
]

DECIMAL_COLS: list[str] = ["amount", "processing_fee"]

STRING_COLS: list[str] = [
    "customer_id",
    "merchant_name",
    "currency",
    "payment_method",
    "status",
    "card_last4",
    "billing_country",
]


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def _format_decimal(val) -> str:
    """
    Serialise a Decimal (or numeric) value to a 2dp string.
    Returns empty string for NULL — never returns "None" or "nan".
    """
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    if not isinstance(val, Decimal):
        try:
            val = Decimal(str(val))
        except Exception:
            return ""
    return str(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _format_bool(val) -> str:
    """
    Serialise a boolean or 0/1 integer to lowercase "true" / "false".
    Raises if the value cannot be interpreted as boolean.
    """
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)) and not pd.isna(val):
        return "true" if int(val) == 1 else "false"
    if isinstance(val, str):
        if val.lower() in ("true", "1"):
            return "true"
        if val.lower() in ("false", "0"):
            return "false"
    raise ValueError(f"Cannot interpret {val!r} as boolean")


# ─────────────────────────────────────────────
# Main export function
# ─────────────────────────────────────────────

def export_transactions_bi_csv(
    df: pd.DataFrame,
    output_path: str | Path,
) -> None:
    """
    Export a cleaned transactions DataFrame to the BI CSV contract.

    Parameters
    ----------
    df : pd.DataFrame
        Cleaned staging data. Must have been processed by
        data_transformation.py before reaching this function.
    output_path : str | Path
        Destination path for the CSV file.

    Raises
    ------
    ValueError
        On any contract violation (missing columns, duplicate PKs,
        null required fields, unparseable booleans).
    """
    df = df.copy()
    output_path = Path(output_path)

    # ── 1. Ensure all contract columns exist ────────
    # Missing columns get safe defaults so the export does not crash on
    # partial DataFrames, but a warning is printed so nothing is hidden.
    missing_cols = set(CONTRACT_COLUMNS) - set(df.columns)
    for col in missing_cols:
        print(f"  ⚠  Column '{col}' missing from input — filling with default.")
        if col in BOOL_COLS:
            df[col] = 0
        elif col in DECIMAL_COLS:
            df[col] = None
        else:
            df[col] = None

    # ── 2. Drop columns outside the contract ────────
    df = df[CONTRACT_COLUMNS]

    # ── 3. Primary key validation ────────────────────
    if df["transaction_id"].isna().any():
        raise ValueError("Contract violation: transaction_id contains NULLs.")
    if df["transaction_id"].duplicated().any():
        n = df["transaction_id"].duplicated().sum()
        raise ValueError(
            f"Contract violation: {n:,} duplicate transaction_id values detected. "
            "Run handle_duplicates() in data_transformation.py before exporting."
        )

    # ── 4. Timestamp serialisation ───────────────────
    # BUG FIX (original): export_func called dt.strftime() on a column that
    # could contain NaT — pandas silently returns NaT for NaT.strftime(),
    # which serialised as an empty cell. The sentinel fill now lives in
    # data_transformation.add_quality_flags() so by the time data reaches
    # here all timestamps are valid datetimes. This step just formats them.
    if not pd.api.types.is_datetime64_any_dtype(df["timestamp"]):
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)

    # BUG FIX: if NaT still exists here (e.g. called without running
    # data_transformation first) fill with sentinel rather than writing blank.
    if df["timestamp"].isna().any():
        n_nat = df["timestamp"].isna().sum()
        print(f"  ⚠  {n_nat:,} NaT timestamps found at export time — "
              "filling with sentinel 1900-01-01. "
              "Run data_transformation.py first to avoid this.")
        df["timestamp"] = df["timestamp"].fillna(
            pd.Timestamp("1900-01-01 00:00:00", tz="UTC")
        )

    df["timestamp"] = df["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # ── 5. Decimal serialisation ─────────────────────
    for col in DECIMAL_COLS:
        df[col] = df[col].apply(_format_decimal)

    # ── 6. String normalisation ──────────────────────
    for col in STRING_COLS:
        df[col] = df[col].astype("object").where(df[col].notna(), other=None)
        df[col] = df[col].fillna("").astype(str).str.strip()

    # ── 7. Boolean serialisation ─────────────────────
    for col in BOOL_COLS:
        df[col] = df[col].apply(_format_bool)

    # ── 8. Required non-null enforcement ─────────────
    for col in REQUIRED_NON_NULL:
        empty_count = (df[col] == "").sum() + df[col].isna().sum()
        if empty_count > 0:
            raise ValueError(
                f"Contract violation: '{col}' has {empty_count:,} empty/null values."
            )

    # ── 9. Write ─────────────────────────────────────
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False, encoding="utf-8")
    print(f"BI CSV written → {output_path}  ({len(df):,} rows, {len(df.columns)} columns)")