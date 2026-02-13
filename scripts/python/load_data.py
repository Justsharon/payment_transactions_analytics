import os
from dotenv import load_dotenv

load_dotenv()

import pandas as pd
from sqlalchemy import create_engine, text

# Database configuration
db_user = os.getenv('DB_USER')
db_password = os.getenv('DB_PASSWORD')
db_host = os.getenv('DB_HOST')
db_name = 'payment_transactions'
table_name = 'transactions'
parquet_file_path = 'data/analytics/transactions_fact.parquet'

# Create database engine
engine = create_engine(f"mysql+mysqlconnector://{db_user}:{db_password}@{db_host}/{db_name}")

# Load data
df = pd.read_parquet(parquet_file_path)
print(f"Loaded {len(df)} records from {parquet_file_path}")

# ============================================
# CHECK FOR DUPLICATES IN SOURCE DATA
# ============================================
duplicates = df[df.duplicated(subset=['transaction_id'], keep=False)]
if len(duplicates) > 0:
    print(f"\n⚠ WARNING: Found {len(duplicates)} duplicate transaction IDs in source data!")
    print("\nDuplicate transaction IDs:")
    print(duplicates['transaction_id'].value_counts().head(10))
    
    # Show details of one duplicate example
    print("\nExample duplicate records:")
    example_id = duplicates['transaction_id'].value_counts().index[0]
    print(df[df['transaction_id'] == example_id])
    
    # Remove duplicates - keep the first occurrence
    print(f"\nRemoving duplicates... keeping first occurrence of each transaction_id")
    df = df.drop_duplicates(subset=['transaction_id'], keep='first')
    print(f"After removing duplicates: {len(df)} records remain")
else:
    print("No duplicate transaction IDs found in source data")

# ============================================
# DATA QUALITY HANDLING
# ============================================

# 1. Handle missing timestamps
if 'is_missing_timestamp' not in df.columns:
    df['is_missing_timestamp'] = df['timestamp'].isna().astype(int)

print(f"\nRecords with missing timestamp: {df['is_missing_timestamp'].sum()}")
df['timestamp'] = df['timestamp'].fillna(pd.Timestamp('1900-01-01 00:00:00'))

# 2. Standardize country codes
country_mapping = {
    'can': 'CA', 'CAN': 'CA', 'Canada': 'CA',
    'usa': 'US', 'USA': 'US', 'United States': 'US', 'US': 'US',
    'uk': 'GB', 'UK': 'GB', 'United Kingdom': 'GB', 
    'England': 'GB', 'Scotland': 'GB', 'Wales': 'GB', 'GB': 'GB',
    'China': 'CN', 'CHINA': 'CN', 'CN': 'CN',
    'australia': 'AU', 'Australia': 'AU', 'aus': 'AU', 'AU': 'AU',
    'MEXICO': 'MX', 'Mexico': 'MX', 'MX': 'MX',
    'eur': 'XX', 'EUR': 'XX',
}

# Flag invalid country codes BEFORE cleaning
if 'is_invalid_country' not in df.columns:
    df['is_invalid_country'] = (
        (df['billing_country'].isna()) | 
        (df['billing_country'].str.strip().str.len() != 2) |
        (~df['billing_country'].str.strip().str.upper().isin([
            'AU', 'CA', 'CN', 'GB', 'US', 'MX', 'DE', 'FR', 'IT', 
            'ES', 'JP', 'BR', 'IN', 'NZ', 'SG', 'KR'
        ]))
    ).astype(int)

print(f"Records with invalid country codes: {df['is_invalid_country'].sum()}")

# Clean country codes
df['billing_country'] = df['billing_country'].fillna('XX')
df['billing_country'] = df['billing_country'].str.strip()
df['billing_country'] = df['billing_country'].replace(country_mapping)
df['billing_country'] = df['billing_country'].str.upper()
df['billing_country'] = df['billing_country'].str[:2]
df.loc[df['billing_country'].str.len() != 2, 'billing_country'] = 'XX'

# 3. Clean currency codes
if df['currency'].notna().any():
    df['currency'] = df['currency'].str.strip().str.upper()
    df.loc[(df['currency'].notna()) & (df['currency'].str.len() != 3), 'currency'] = None

# 4. Clean merchant names
if df['merchant_name'].notna().any():
    df['merchant_name'] = df['merchant_name'].str.strip()

# 5. Clean status values
if df['status'].notna().any():
    df['status'] = df['status'].str.strip().str.lower()
    status_mapping = {
        'complete': 'completed',
        'Complete': 'completed',
        'COMPLETE': 'completed',
    }
    df['status'] = df['status'].replace(status_mapping)

# 6. Clean email addresses
if df['email'].notna().any():
    df['email'] = df['email'].str.strip().str.lower()

# ============================================
# DATA VALIDATION SUMMARY
# ============================================
print("\n=== Data Quality Summary ===")
print(f"Total records to insert: {len(df)}")
print(f"Missing timestamps: {df['is_missing_timestamp'].sum()} ({df['is_missing_timestamp'].sum()/len(df)*100:.1f}%)")
print(f"Invalid country codes: {df['is_invalid_country'].sum()} ({df['is_invalid_country'].sum()/len(df)*100:.1f}%)")
print(f"Missing amounts: {df['is_missing_amount'].sum()} ({df['is_missing_amount'].sum()/len(df)*100:.1f}%)")
print(f"Missing currency: {df['is_missing_currency'].sum()} ({df['is_missing_currency'].sum()/len(df)*100:.1f}%)")
print(f"Missing status: {df['is_missing_status'].sum()} ({df['is_missing_status'].sum()/len(df)*100:.1f}%)")
print(f"Anonymous customers: {df['is_anonymous_customer'].sum()} ({df['is_anonymous_customer'].sum()/len(df)*100:.1f}%)")
print(f"Financially valid: {df['is_financially_valid'].sum()} ({df['is_financially_valid'].sum()/len(df)*100:.1f}%)")

# ============================================
# LOAD TO DATABASE
# ============================================
print("\nInserting data...")
try:
    df.to_sql(table_name, con=engine, if_exists='append', index=False, chunksize=5000)
    print(f"\n✓ SUCCESS: Data loaded into {db_name}.{table_name}")
    print(f"✓ {len(df)} records inserted")
    
    # Verify final count
    with engine.connect() as conn:
        result = conn.execute(text(f"SELECT COUNT(*) FROM {table_name}"))
        total_count = result.scalar()
        print(f"✓ Total records in database: {total_count}")
        
    # Show sample data quality metrics
    with engine.connect() as conn:
        print("\n=== Database Data Quality Metrics ===")
        
        # Missing timestamps
        result = conn.execute(text(f"SELECT COUNT(*) FROM {table_name} WHERE is_missing_timestamp = 1"))
        print(f"Records with missing timestamps: {result.scalar()}")
        
        # Invalid countries
        result = conn.execute(text(f"SELECT COUNT(*) FROM {table_name} WHERE is_invalid_country = 1"))
        print(f"Records with invalid countries: {result.scalar()}")
        
        # Financially valid
        result = conn.execute(text(f"SELECT COUNT(*) FROM {table_name} WHERE is_financially_valid = 1"))
        print(f"Financially valid records: {result.scalar()}")
        
except Exception as e:
    print(f"\n✗ ERROR: Failed to load data")
    print(f"Error details: {str(e)}")
    raise

print("\n Data load completed successfully!")