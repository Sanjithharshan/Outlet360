"""Lightweight SQLite connection and query helpers for Outlet360."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Any, Iterator

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT_DIR / "outlet360.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

_VISIT_MIGRATION_COLUMNS: dict[str, str] = {
    "started_at": "TEXT NOT NULL DEFAULT ''",
    "completed_at": "TEXT",
    "status": "TEXT NOT NULL DEFAULT 'IN_PROGRESS'",
    "checklist_json": "TEXT",
    "outcome": "TEXT",
    "outcome_json": "TEXT",
    "gps_accuracy_m": "REAL",
    "location_status": "TEXT NOT NULL DEFAULT 'unavailable'",
}


@contextmanager
def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with foreign keys, WAL mode, and Row factory set."""
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    """Create operational tables/indexes and apply lightweight column migrations."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with get_connection(db_path) as conn:
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(visits);").fetchall()
        }
        if existing_cols:
            for col_name, col_def in _VISIT_MIGRATION_COLUMNS.items():
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE visits ADD COLUMN {col_name} {col_def};")
        conn.executescript(schema_sql)


def fetch_df(
    query: str,
    params: tuple[Any, ...] = (),
    db_path: Path | str = DEFAULT_DB_PATH,
) -> pd.DataFrame:
    """Execute a SELECT query and return results as a Pandas DataFrame."""
    with get_connection(db_path) as conn:
        return pd.read_sql_query(query, conn, params=params)


def execute(
    query: str,
    params: tuple[Any, ...] = (),
    db_path: Path | str = DEFAULT_DB_PATH,
) -> int:
    """Execute an INSERT/UPDATE/DELETE statement and return lastrowid."""
    with get_connection(db_path) as conn:
        cursor = conn.execute(query, params)
        return int(cursor.lastrowid)
