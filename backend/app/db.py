"""SQLite persistence. One file database; path set by BAHICHECK_DB_PATH."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "bahicheck.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT    NOT NULL,
    name_key    TEXT    NOT NULL UNIQUE,
    is_sample   INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);

-- Ledger entries are append-only. A mistake is corrected with a reversal row
-- (reverses_id -> original) instead of editing or deleting the original.
CREATE TABLE IF NOT EXISTS transactions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id        INTEGER REFERENCES customers(id),
    type               TEXT    NOT NULL CHECK (type IN ('credit', 'repayment', 'sale')),
    method             TEXT    NOT NULL CHECK (method IN ('credit', 'cash', 'upi')),
    amount_paise       INTEGER NOT NULL CHECK (amount_paise > 0),
    description        TEXT,
    source             TEXT    NOT NULL CHECK (source IN ('voice', 'text', 'manual', 'sample')),
    transcript         TEXT,
    occurred_at        INTEGER NOT NULL,
    created_at         INTEGER NOT NULL,
    client_request_id  TEXT UNIQUE,
    reverses_id        INTEGER UNIQUE REFERENCES transactions(id),
    void_reason        TEXT,
    is_sample          INTEGER NOT NULL DEFAULT 0,
    CHECK ((type = 'credit' AND method = 'credit')
           OR (type IN ('repayment', 'sale') AND method IN ('cash', 'upi'))),
    CHECK (type = 'sale' OR customer_id IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS ix_txn_occurred ON transactions (occurred_at);
CREATE INDEX IF NOT EXISTS ix_txn_customer ON transactions (customer_id);

-- Entries that count towards balances and totals: not a reversal, not reversed.
CREATE VIEW IF NOT EXISTS active_transactions AS
SELECT t.* FROM transactions t
WHERE t.reverses_id IS NULL
  AND NOT EXISTS (SELECT 1 FROM transactions r WHERE r.reverses_id = t.id);
"""


def db_path() -> Path:
    return Path(os.environ.get("BAHICHECK_DB_PATH", str(DEFAULT_DB_PATH)))


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


@contextmanager
def write_tx(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Explicit IMMEDIATE transaction: all-or-nothing writes."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
