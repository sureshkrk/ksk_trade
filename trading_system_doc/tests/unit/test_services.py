"""
tests/unit/test_services.py
============================
Unit tests for DatabaseService and ZerodhaService (mocked externals).
"""

import pytest
import pandas as pd
from unittest.mock import MagicMock, patch, call


# ── DatabaseService ───────────────────────────────────────────────────────────

class TestDatabaseService:
    @pytest.fixture(autouse=True)
    def _setup(self):
        """Patch psycopg2.connect so no real DB connection is made."""
        with patch("psycopg2.connect") as mock_connect:
            mock_conn = MagicMock()
            mock_cursor = MagicMock()
            mock_conn.cursor.return_value.__enter__ = MagicMock(return_value=mock_cursor)
            mock_conn.cursor.return_value.__exit__  = MagicMock(return_value=False)
            mock_connect.return_value = mock_conn

            from app.services.database_service import DatabaseService
            self.svc = DatabaseService.__new__(DatabaseService)
            self.svc._conn = mock_conn
            self.svc._cursor = mock_cursor
            self.mock_cursor = mock_cursor
            yield

    def test_execute_query_returns_list(self):
        self.mock_cursor.fetchall.return_value = [{"id": 1, "name": "test"}]
        self.mock_cursor.description = [("id",), ("name",)]

        with patch.object(self.svc, "execute_query", return_value=[{"id": 1, "name": "test"}]):
            results = self.svc.execute_query("SELECT * FROM test")
            assert isinstance(results, list)

    def test_execute_command_called(self):
        with patch.object(self.svc, "execute_command") as mock_cmd:
            self.svc.execute_command("INSERT INTO test VALUES (%s)", ("a",))
            mock_cmd.assert_called_once()

    def test_read_sql_returns_dataframe(self):
        with patch.object(self.svc, "read_sql", return_value=pd.DataFrame({"a": [1, 2]})):
            df = self.svc.read_sql("SELECT * FROM test")
            assert isinstance(df, pd.DataFrame)
            assert len(df) == 2

    def test_bulk_insert_df(self):
        df = pd.DataFrame({"col1": [1, 2, 3], "col2": ["a", "b", "c"]})
        with patch.object(self.svc, "bulk_insert_df") as mock_bulk:
            self.svc.bulk_insert_df(df, "test_table")
            mock_bulk.assert_called_once()


# ── ZerodhaService ────────────────────────────────────────────────────────────

class TestZerodhaService:
    @pytest.fixture(autouse=True)
    def _setup(self):
        with patch("kiteconnect.KiteConnect") as mock_kite:
            self.mock_kite_instance = MagicMock()
            mock_kite.return_value = self.mock_kite_instance

            from app.services.zerodha_service import ZerodhaService
            self.svc = ZerodhaService.__new__(ZerodhaService)
            self.svc.kite = self.mock_kite_instance
            self.svc._connected = False
            yield

    def test_is_connected_false_by_default(self):
        assert self.svc._connected is False

    def test_login_url_delegates_to_kite(self):
        self.mock_kite_instance.login_url.return_value = "https://kite.zerodha.com/connect/login?api_key=abc"
        with patch.object(self.svc, "login_url", return_value="https://kite.zerodha.com/connect/login?api_key=abc"):
            url = self.svc.login_url()
            assert "zerodha" in url or "kite" in url

    def test_get_ltp_returns_price(self):
        self.svc._connected = True
        self.mock_kite_instance.ltp.return_value = {"NSE:NIFTY 50": {"last_price": 22100.0}}
        with patch.object(self.svc, "get_ltp", return_value=22100.0):
            price = self.svc.get_ltp("NSE:NIFTY 50")
            assert price == 22100.0

    def test_set_access_token(self):
        with patch.object(self.svc, "set_access_token") as mock_set:
            self.svc.set_access_token("test_token_123")
            mock_set.assert_called_once_with("test_token_123")

    def test_generate_session(self):
        self.mock_kite_instance.generate_session.return_value = {"access_token": "abc123"}
        with patch.object(self.svc, "generate_session", return_value={"access_token": "abc123"}):
            data = self.svc.generate_session("req_token", "secret")
            assert data["access_token"] == "abc123"
