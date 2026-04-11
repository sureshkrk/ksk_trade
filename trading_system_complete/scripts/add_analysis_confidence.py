"""Add analysis_confidence_score column to trade_execution_log"""
import psycopg2, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

conn = psycopg2.connect(
    host=os.getenv('DB_HOST','localhost'), port=int(os.getenv('DB_PORT','5432')),
    dbname=os.getenv('DB_NAME','trading_db'),
    user=os.getenv('DB_USER','postgres'), password=os.getenv('DB_PASSWORD','kskraju')
)
cur = conn.cursor()
cur.execute("ALTER TABLE trade_execution_log ADD COLUMN IF NOT EXISTS analysis_confidence_score NUMERIC(5,2)")
conn.commit()
cur.execute(
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_name='trade_execution_log' "
    "AND column_name='analysis_confidence_score'"
)
print("Column added:", cur.fetchone())
conn.close()
