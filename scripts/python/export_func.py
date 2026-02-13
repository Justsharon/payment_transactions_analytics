from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import pandas as pd

def export_transactions_bi_csv(
    df: pd.DataFrame,
    output_path: str | Path,
) -> None:
    """
    Export transactions dataset to BI-facing CSV enforcing strict schema and formatting rules.
    Extra columns in the DataFrame are automatically dropped to conform to the BI contract.
    """

    # -----------------------------
    # 1. Define contract (authoritative)
    # -----------------------------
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
        "is_anonymous_customer",
        "is_financially_valid",
        "is_missing_currency",
        "is_missing_status",
    ]

    REQUIRED_NON_NULL = [
        "transaction_id",
        "timestamp",
        "is_anonymous_customer",
        "is_financially_valid",
        "is_missing_currency",
        "is_missing_status",
    ]

    # -----------------------------
    # 2. Keep only contract columns
    # -----------------------------
    df = df.copy()
    missing_cols = set(CONTRACT_COLUMNS) - set(df.columns)
    for col in missing_cols:
        # Fill missing required columns with safe defaults
        if col.startswith("is_"):
            df[col] = False
        elif col in ["amount", "processing_fee"]:
            df[col] = None
        else:
            df[col] = ""

    df = df[CONTRACT_COLUMNS]

    # -----------------------------
    # 3. Primary key validation
    # -----------------------------
    if df["transaction_id"].isna().any():
        raise ValueError("transaction_id contains NULLs")
    if df["transaction_id"].duplicated().any():
        raise ValueError("Duplicate transaction_id values detected")

    # -----------------------------
    # 4. Timestamp enforcement
    # -----------------------------
    if not pd.api.types.is_datetime64_any_dtype(df["timestamp"]):
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce", utc=True)

    df["timestamp"] = df["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # -----------------------------
    # 5. Decimal formatting helpers
    # -----------------------------
    def format_decimal(val: Decimal | None) -> str:
        if val is None or pd.isna(val):
            return ""
        if not isinstance(val, Decimal):
            val = Decimal(str(val))
        return str(val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    for col in ["amount", "processing_fee"]:
        df[col] = df[col].apply(format_decimal)

    # -----------------------------
    # 6. String normalization
    # -----------------------------
    STRING_COLS = [
        "customer_id",
        "merchant_name",
        "currency",
        "payment_method",
        "status",
        "card_last4",
        "billing_country",
    ]
    for col in STRING_COLS:
        df[col] = df[col].astype("string").fillna("").str.strip()

    # -----------------------------
    # 7. Boolean normalization
    # -----------------------------
    BOOL_COLS = [
        "is_anonymous_customer",
        "is_financially_valid",
        "is_missing_currency",
        "is_missing_status",
    ]
    for col in BOOL_COLS:
        df[col] = df[col].map({True: "true", False: "false"})

    # -----------------------------
    # 8. Required non-null enforcement
    # -----------------------------
    for col in REQUIRED_NON_NULL:
        if (df[col] == "").any():
            raise ValueError(f"{col} contains empty values")

    # -----------------------------
    # 9. Final CSV write
    # -----------------------------
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(
        output_path,
        index=False,
        encoding="utf-8",
    )
