import psycopg2

print("🔍 Checking PostgreSQL connection...")

try:
    conn = psycopg2.connect(
        host="localhost",
        port=5432,
        user="postgres",
        password="kskraju",
        dbname="trading_db"
    )
    cur = conn.cursor()
    cur.execute("SELECT version();")
    version = cur.fetchone()
    print("✅ Connected!")
    print("PostgreSQL Version:", version[0])
    cur.close()
    conn.close()

except Exception as e:
    print("❌ Error occurred:")
    print(e)