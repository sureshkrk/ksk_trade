"""
Database Service
================
Thread-safe PostgreSQL connection manager using SQLAlchemy + psycopg2 pool.
All application code should use the `db` singleton exported from this module.

MVC Role: Service layer (accessed by Controllers, Pipelines, Graph nodes).
"""

import pandas as pd
import psycopg2
from psycopg2 import pool
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import QueuePool
from contextlib import contextmanager
from typing import Optional, List, Dict, Any, Generator
from loguru import logger
import sys

from config.settings import config

logger.remove()
logger.add(sys.stdout, level=config.logging.level)
logger.add(config.logging.file_path, rotation="1 day", retention="30 days", level=config.logging.level)


class DatabaseService:
    """Thread-safe database manager with SQLAlchemy + psycopg2 pool."""

    def __init__(self):
        self._engine = None
        self._Session = None
        self._pool = None
        self._connect()

    # ── Initialisation ────────────────────────────────────────────────────────

    def _connect(self):
        try:
            self._engine = create_engine(
                config.database.connection_string,
                poolclass=QueuePool,
                pool_size=10,
                max_overflow=20,
                pool_pre_ping=True,
                echo=False,
            )
            self._Session = sessionmaker(bind=self._engine)
            self._pool = psycopg2.pool.ThreadedConnectionPool(
                minconn=2,
                maxconn=10,
                host=config.database.host,
                port=config.database.port,
                dbname=config.database.name,
                user=config.database.user,
                password=config.database.password,
            )
            logger.info("DatabaseService: connection pool ready")
        except Exception as exc:
            logger.error(f"DatabaseService: init failed – {exc}")
            raise

    # ── Context managers ─────────────────────────────────────────────────────

    @contextmanager
    def get_connection(self):
        """Raw psycopg2 connection from pool (auto-commit / rollback)."""
        conn = self._pool.getconn()
        try:
            yield conn
            conn.commit()
        except Exception as exc:
            conn.rollback()
            logger.error(f"DB connection error: {exc}")
            raise
        finally:
            self._pool.putconn(conn)

    @contextmanager
    def get_session(self) -> Generator[Session, None, None]:
        """SQLAlchemy session (auto-commit / rollback)."""
        session = self._Session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ── Query helpers ─────────────────────────────────────────────────────────

    def execute_query(self, query: str, params: Optional[tuple] = None) -> List[Dict]:
        """Execute a SELECT query; return list of dicts."""
        with self.get_connection() as conn:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]

    def execute_command(self, query: str, params: Optional[tuple] = None) -> int:
        """Execute INSERT/UPDATE/DELETE; return rowcount."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                return cur.rowcount

    def execute_many(self, query: str, params_list: List[tuple]) -> int:
        """Bulk INSERT using executemany."""
        with self.get_connection() as conn:
            with conn.cursor() as cur:
                cur.executemany(query, params_list)
                return cur.rowcount

    def read_sql(self, query: str, params: Optional[tuple] = None) -> pd.DataFrame:
        """Execute SELECT and return a pandas DataFrame."""
        with self._engine.connect() as conn:
            return pd.read_sql(text(query), conn, params=params)

    def bulk_insert_df(self, df: pd.DataFrame, table: str) -> int:
        """Insert a DataFrame into a table using COPY (fast path)."""
        if df.empty:
            return 0
        with self.get_connection() as conn:
            from io import StringIO
            buf = StringIO()
            df.to_csv(buf, index=False, header=False)
            buf.seek(0)
            cols = ", ".join(df.columns)
            with conn.cursor() as cur:
                cur.copy_expert(
                    f"COPY {table} ({cols}) FROM STDIN WITH CSV",
                    buf,
                )
                return cur.rowcount

    def table_exists(self, table_name: str) -> bool:
        rows = self.execute_query(
            "SELECT 1 FROM information_schema.tables WHERE table_name = %s",
            (table_name,),
        )
        return bool(rows)


# ---------------------------------------------------------------------------
# Module-level singleton — import `db` everywhere
# ---------------------------------------------------------------------------
db = DatabaseService()
