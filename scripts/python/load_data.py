import os
from pathlib import Path

from dotenv import load_dotenv
import pandas as pd
from sqlalchemy import create_engine, text

load_dotenv()

# ─────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────

DB_USER     = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_HOST     = os.getenv("DB_HOST")
DB_NAME     = "payment_transactions"
TABLE_NAME  = "transactions"

STAGING_PARQUET  = Path("data/analytics/transactions_fact.parquet")
DUPLICATE_REPORT = Path("data/analytics/duplicate_transactions.csv")

# ─────────────────────────────────────────────
# Note on country/currency normalisation
# ─────────────────────────────────────────────
# BUG FIX: The original load_data.py applied country and currency
# normalisation HERE, after the Parquet was already written.
# This meant the BI CSV (which is generated from the same Parquet
# via run_export.py) never received those fixes — dirty country names
# and mixed-case currencies passed through to Power BI.
#
# All normalisation is now applied in data_transformation.py and written
# into the Parquet. This file reads the already-clean Parquet and loads
# it as-is, with no re-transformation needed.
# ─────────────────────────────────────────────


def get_engine():
    if not all([DB_USER, DB_PASSWORD, DB_HOST]):
        raise EnvironmentError(
            "Missing database credentials. "
            "Ensure DB_USER, DB_PASSWORD, and DB_HOST are set in your .env file."
        )
    return create_engine(
        f"mysql+mysqlconnector://{DB_USER}:{DB_PASSWORD}@{DB_HOST}/{DB_NAME}"
    )


def load_staging(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Staging Parquet not found: {path}\n"
            "Run data_transformation.py first."
        )
    df = pd.read_parquet(path)
    print(f"Staging loaded: {len(df):,} rows")
    return df


def verify_no_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """
    Final duplicate check before database insert.
    The Parquet should already be deduplicated by data_transformation.py,
    but this guards against any re-processing that may have introduced dupes.
    """
    dupes = df[df.duplicated(subset=["transaction_id"], keep=False)]

    if dupes.empty:
        print("No duplicate transaction_ids in staging data.")
        return df

    print(f"  WARNING: {len(dupes):,} duplicate rows detected before DB load.")
    dupes.to_csv(DUPLICATE_REPORT, index=False)
    print(f"   Report written → {DUPLICATE_REPORT}")

    df = df.sort_values("timestamp", na_position="first")
    df = df.drop_duplicates(subset=["transaction_id"], keep="last")
    print(f"   After deduplication: {len(df):,} rows will be inserted.")
    return df


def print_quality_summary(df: pd.DataFrame) -> None:
    n = len(df)
    flag_cols = [c for c in df.columns if c.startswith("is_")]
    print("\n── Pre-load Data Quality Summary ────────────")
    print(f"  Total records:          {n:>8,}")
    for col in flag_cols:
        if col in df.columns:
            count = int(df[col].sum())
            print(f"  {col:<32} {count:>6,}  ({count/n*100:5.1f}%)")
    print("─────────────────────────────────────────────")


def load_to_mysql(df: pd.DataFrame, engine) -> None:
    print(f"\nInserting {len(df):,} records into {DB_NAME}.{TABLE_NAME}...")
    try:
        df.to_sql(
            TABLE_NAME,
            con=engine,
            if_exists="append",
            index=False,
            chunksize=5000,
        )
        print(f"  INSERT complete.")

        with engine.connect() as conn:
            total = conn.execute(text(f"SELECT COUNT(*) FROM {TABLE_NAME}")).scalar()
            print(f"  Total rows now in {TABLE_NAME}: {total:,}")

        # Quick quality spot-check in the database
        with engine.connect() as conn:
            print("\n── Database Quality Check ───────────────────")
            checks = {
                "Missing timestamps":  f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE is_missing_timestamp = 1",
                "Invalid countries":   f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE is_invalid_country = 1",
                "Financially valid":   f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE is_financially_valid = 1",
                "Anonymous customers": f"SELECT COUNT(*) FROM {TABLE_NAME} WHERE is_anonymous_customer = 1",
            }
            for label, query in checks.items():
                result = conn.execute(text(query)).scalar()
                print(f"  {label:<25} {result:>8,}")
            print("─────────────────────────────────────────────")

    except Exception as e:
        print(f"\n  ERROR: Database load failed.\n   {e}")
        raise


def main() -> None:
    print("── Payment Transactions DB Load ─────────────")

    engine = get_engine()

    print("\n[1/4] Loading staging Parquet...")
    df = load_staging(STAGING_PARQUET)

    print("\n[2/4] Verifying no duplicates...")
    df = verify_no_duplicates(df)

    print("\n[3/4] Data quality summary...")
    print_quality_summary(df)

    print("\n[4/4] Loading to MySQL...")
    load_to_mysql(df, engine)

    print("\n  Load complete.")


if __name__ == "__main__":
    main()