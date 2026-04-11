"""Add analysis columns to trade_execution_log"""
import psycopg2, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

conn = psycopg2.connect(
    host=os.getenv('DB_HOST','localhost'), port=int(os.getenv('DB_PORT','5432')),
    dbname=os.getenv('DB_NAME','trading_db'),
    user=os.getenv('DB_USER','postgres'), password=os.getenv('DB_PASSWORD','kskraju')
)
cur = conn.cursor()

alters = [
    "ALTER TABLE trade_execution_log ADD COLUMN IF NOT EXISTS analysis TEXT",
    "ALTER TABLE trade_execution_log ADD COLUMN IF NOT EXISTS analysis_generated_at TIMESTAMP",
    "ALTER TABLE trade_execution_log ADD COLUMN IF NOT EXISTS analysis_provider VARCHAR(30)",
    "ALTER TABLE trade_execution_log ADD COLUMN IF NOT EXISTS sr_context JSONB",
]
for sql in alters:
    cur.execute(sql)
    print(f"OK: {sql[:70]}")

conn.commit()

cur.execute(
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_name='trade_execution_log' "
    "AND column_name IN ('analysis','analysis_generated_at','analysis_provider','sr_context') "
    "ORDER BY column_name"
)
print("Verified columns:", [r[0] for r in cur.fetchall()])
conn.close()
print("Migration complete")
