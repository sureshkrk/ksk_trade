"""
Database Manager for Trading Application
Handles all database operations with connection pooling
"""

import psycopg2
from psycopg2 import pool, extras
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import QueuePool
from contextlib import contextmanager
from typing import Optional, List, Dict, Any, Generator
import pandas as pd
from loguru import logger
import sys

from config.settings import config

# Configure logger
logger.remove()
logger.add(sys.stdout, level=config.logging.level)
logger.add(config.logging.file_path, rotation="1 day", retention="30 days", level=config.logging.level)


class DatabaseManager:
    """Database connection and operations manager"""
    
    def __init__(self):
        self.connection_string = config.database.connection_string
        self.engine = None
        self.Session = None
        self.connection_pool = None
        self._initialize()
    
    def _initialize(self):
        """Initialize database connections"""
        try:
            # SQLAlchemy engine with connection pooling
            self.engine = create_engine(
                self.connection_string,
                poolclass=QueuePool,
                pool_size=10,
                max_overflow=20,
                pool_pre_ping=True,
                echo=False
            )
            
            # Session factory
            self.Session = sessionmaker(bind=self.engine)
            
            # psycopg2 connection pool for direct operations
            self.connection_pool = psycopg2.pool.ThreadedConnectionPool(
                minconn=2,
                maxconn=10,
                host=config.database.host,
                port=config.database.port,
                dbname=config.database.name,
                user=config.database.user,
                password=config.database.password
            )
            
            logger.info("Database connection initialized successfully")
            
        except Exception as e:
            logger.error(f"Failed to initialize database: {e}")
            raise
    
    @contextmanager
    def get_connection(self):
        """Get a connection from the pool"""
        conn = self.connection_pool.getconn()
        try:
            yield conn
            conn.commit()
        except Exception as e:
            conn.rollback()
            logger.error(f"Database operation failed: {e}")
            raise
        finally:
            self.connection_pool.putconn(conn)
    
    @contextmanager
    def get_session(self) -> Generator[Session, None, None]:
        """
        Provide a transactional scope around a series of operations.
        This handles session creation, commit, rollback, and closing.
        """
        session = self.Session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    
    def execute_query(self, query: str, params: Optional[tuple] = None) -> List[Dict]:
        """Execute SELECT query and return results"""
        try:
            with self.get_connection() as conn:
                with conn.cursor(cursor_factory=extras.RealDictCursor) as cursor:
                    cursor.execute(query, params)
                    results = cursor.fetchall()
                    return [dict(row) for row in results]
        except Exception as e:
            logger.error(f"Query execution failed: {e}")
            raise
    
    def execute_many(self, query: str, data: List[tuple]):
        """Execute INSERT/UPDATE for multiple rows"""
        try:
            with self.get_connection() as conn:
                with conn.cursor() as cursor:
                    extras.execute_batch(cursor, query, data, page_size=1000)
                    logger.info(f"Inserted/Updated {len(data)} rows")
        except Exception as e:
            logger.error(f"Batch execution failed: {e}")
            raise
    
    def execute_update(self, query: str, params: Optional[tuple] = None) -> int:
        """Execute INSERT/UPDATE/DELETE and return affected rows"""
        try:
            with self.get_connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(query, params)
                    return cursor.rowcount
        except Exception as e:
            logger.error(f"Update execution failed: {e}")
            raise
    
    def bulk_insert_df(self, df: pd.DataFrame, table_name: str, if_exists: str = 'append'):
        """Bulk insert pandas DataFrame"""
        try:
            df.to_sql(
                table_name,
                self.engine,
                if_exists=if_exists,
                index=False,
                method='multi',
                chunksize=1000
            )
            logger.info(f"Inserted {len(df)} rows into {table_name}")
        except Exception as e:
            logger.error(f"Bulk insert failed for {table_name}: {e}")
            raise
    
    def read_sql(self, query: str, params: Optional[Dict] = None) -> pd.DataFrame:
        """Execute query and return as DataFrame"""
        try:
            return pd.read_sql(query, self.engine, params=params)
        except Exception as e:
            logger.error(f"Read SQL failed: {e}")
            raise
    
    def upsert(self, table_name: str, df: pd.DataFrame, conflict_columns: List[str]):
        """
        Upsert (INSERT ON CONFLICT UPDATE) operation
        
        Args:
            table_name: Target table name
            df: DataFrame with data
            conflict_columns: Columns to check for conflicts
        """
        try:
            if df.empty:
                logger.warning(f"Empty dataframe for {table_name}, skipping upsert")
                return
            
            # Get column names
            columns = df.columns.tolist()
            conflict_cols = ', '.join(conflict_columns)
            
            # Build update clause (all columns except conflict columns)
            update_cols = [col for col in columns if col not in conflict_columns]
            update_clause = ', '.join([f"{col} = EXCLUDED.{col}" for col in update_cols])
            
            # Build insert query
            cols_str = ', '.join(columns)
            placeholders = ', '.join(['%s'] * len(columns))
            
            query = f"""
                INSERT INTO {table_name} ({cols_str})
                VALUES ({placeholders})
                ON CONFLICT ({conflict_cols})
                DO UPDATE SET {update_clause}
            """
            
            # Convert DataFrame to list of tuples
            data = [tuple(row) for row in df.values]
            
            # Execute batch insert
            self.execute_many(query, data)
            logger.info(f"Upserted {len(data)} rows into {table_name}")
            
        except Exception as e:
            logger.error(f"Upsert failed for {table_name}: {e}")
            raise
    
    def table_exists(self, table_name: str) -> bool:
        """Check if table exists"""
        query = """
            SELECT EXISTS (
                SELECT FROM information_schema.tables 
                WHERE table_schema = 'public' 
                AND table_name = %s
            )
        """
        result = self.execute_query(query, (table_name,))
        return result[0]['exists']
    
    def get_row_count(self, table_name: str) -> int:
        """Get row count for a table"""
        query = f"SELECT COUNT(*) as count FROM {table_name}"
        result = self.execute_query(query)
        return result[0]['count']
    
    def get_latest_timestamp(self, table_name: str, timestamp_column: str = 'candle_time') -> Optional[str]:
        """Get latest timestamp from table"""
        query = f"SELECT MAX({timestamp_column}) as max_ts FROM {table_name}"
        result = self.execute_query(query)
        return result[0]['max_ts']
    
    def truncate_table(self, table_name: str):
        """Truncate table (use with caution!)"""
        query = f"TRUNCATE TABLE {table_name} RESTART IDENTITY CASCADE"
        self.execute_update(query)
        logger.warning(f"Truncated table: {table_name}")
    
    def create_schema_if_not_exists(self, schema_file: str):
        """Create database schema from SQL file"""
        try:
            with open(schema_file, 'r') as f:
                schema_sql = f.read()
            
            with self.get_connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(schema_sql)
            
            logger.info("Database schema created successfully")
        except Exception as e:
            logger.error(f"Schema creation failed: {e}")
            raise
    
    def test_connection(self) -> bool:
        """Test database connection"""
        try:
            with self.get_connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute("SELECT 1")
                    logger.info("Database connection test successful")
                    return True
        except Exception as e:
            logger.error(f"Database connection test failed: {e}")
            return False
    
    def close(self):
        """Close all connections"""
        try:
            if self.connection_pool:
                self.connection_pool.closeall()
            if self.engine:
                self.engine.dispose()
            logger.info("Database connections closed")
        except Exception as e:
            logger.error(f"Error closing connections: {e}")


# Global database manager instance
db = DatabaseManager()


# Convenience functions
def get_db():
    """Get database manager instance"""
    return db


def execute_query(query: str, params: Optional[tuple] = None) -> List[Dict]:
    """Convenience function for executing queries"""
    return db.execute_query(query, params)


def read_sql(query: str, params: Optional[Dict] = None) -> pd.DataFrame:
    """Convenience function for reading SQL as DataFrame"""
    return db.read_sql(query, params)


if __name__ == "__main__":
    # Test database connection
    print("Testing database connection...")
    if db.test_connection():
        print("✓ Database connection successful")
        
        # Test some operations
        try:
            # Get row counts for some tables
            tables = ['user_master', 'strategy_master', 'trading_calendar']
            for table in tables:
                if db.table_exists(table):
                    count = db.get_row_count(table)
                    print(f"✓ {table}: {count} rows")
                else:
                    print(f"✗ {table}: table not found")
        except Exception as e:
            print(f"✗ Error: {e}")
    else:
        print("✗ Database connection failed")