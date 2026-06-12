"""Database access layer — supports both local SQLite and Turso (cloud libSQL).

When TURSO_DATABASE_URL and TURSO_AUTH_TOKEN env vars are set, connects to the
remote Turso database. Otherwise falls back to a local SQLite file at DB_PATH.

The public API (init_db, upsert_*, get_*, etc.) is identical in both modes so
the rest of the codebase never needs to know which backend is active.

IMPORTANT: All query parameters MUST be tuples (not lists) because libsql_experimental
requires PyTuple. Tuples also work with sqlite3, so this is safe in both modes.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Dict, Iterable, List, Optional, Sequence

from config import DB_PATH, USE_TURSO, TURSO_DATABASE_URL, TURSO_AUTH_TOKEN

SCHEMA_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS stocks (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        symbol        TEXT NOT NULL UNIQUE,
        yahoo_ticker  TEXT NOT NULL,
        company_name  TEXT,
        industry      TEXT,
        isin          TEXT,
        indices       TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS prices_daily (
        stock_id  INTEGER NOT NULL,
        date      TEXT NOT NULL,
        open      REAL,
        high      REAL,
        low       REAL,
        close     REAL,
        adj_close REAL,
        volume    INTEGER,
        PRIMARY KEY (stock_id, date),
        FOREIGN KEY (stock_id) REFERENCES stocks(id) ON DELETE CASCADE
    )""",
    "CREATE INDEX IF NOT EXISTS idx_prices_date ON prices_daily(date)",
    """CREATE TABLE IF NOT EXISTS meta (
        key   TEXT PRIMARY KEY,
        value TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS fundamentals (
        stock_id   INTEGER PRIMARY KEY,
        score      REAL,
        coverage   INTEGER,
        data       TEXT,
        updated_at TEXT,
        FOREIGN KEY (stock_id) REFERENCES stocks(id) ON DELETE CASCADE
    )""",
]


def _get_turso_client():
    """Create a libSQL client for Turso."""
    import libsql_experimental as libsql
    return libsql.connect(TURSO_DATABASE_URL, auth_token=TURSO_AUTH_TOKEN)


@contextmanager
def get_conn():
    """Context manager yielding a database connection (Turso or local SQLite)."""
    if USE_TURSO:
        conn = _get_turso_client()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(str(DB_PATH))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
        except sqlite3.OperationalError:
            pass
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    with get_conn() as conn:
        if USE_TURSO:
            for stmt in SCHEMA_STATEMENTS:
                conn.execute(stmt)
        else:
            conn.executescript(";\n".join(SCHEMA_STATEMENTS) + ";")


def _row_to_dict(row) -> dict:
    """Convert a row to dict, handling both sqlite3.Row and libsql dict rows."""
    if isinstance(row, dict):
        return dict(row)
    return dict(row)  # sqlite3.Row supports dict()


# -- stocks -----------------------------------------------------------------
def upsert_stocks(universe: Iterable[Dict]) -> None:
    with get_conn() as conn:
        for s in universe:
            conn.execute(
                """
                INSERT INTO stocks (symbol, yahoo_ticker, company_name, industry, isin, indices)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    yahoo_ticker = excluded.yahoo_ticker,
                    company_name = excluded.company_name,
                    industry     = excluded.industry,
                    isin         = excluded.isin,
                    indices      = excluded.indices
                """,
                (
                    s["symbol"],
                    s["yahoo_ticker"],
                    s.get("company_name"),
                    s.get("industry"),
                    s.get("isin"),
                    ",".join(s.get("indices", [])),
                ),
            )


def list_stocks(index: Optional[str] = None, search: Optional[str] = None) -> List[Dict]:
    sql = "SELECT * FROM stocks"
    clauses, params = [], []
    if index:
        clauses.append("indices LIKE ?")
        params.append(f"%{index}%")
    if search:
        clauses.append("(company_name LIKE ? OR symbol LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%"])
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY company_name"
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    out = []
    for r in rows:
        d = _row_to_dict(r)
        d["indices"] = d["indices"].split(",") if d.get("indices") else []
        out.append(d)
    return out


def get_stock_by_symbol(symbol: str) -> Optional[Dict]:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM stocks WHERE symbol = ?", (symbol,)).fetchone()
    if not r:
        return None
    d = _row_to_dict(r)
    d["indices"] = d["indices"].split(",") if d.get("indices") else []
    return d


# -- prices -----------------------------------------------------------------
def upsert_prices(stock_id: int, bars: Iterable[Dict]) -> int:
    """Upsert a list of OHLCV bars. Returns number of rows written."""
    rows = [
        (
            stock_id,
            b["date"],
            b.get("open"),
            b.get("high"),
            b.get("low"),
            b.get("close"),
            b.get("adj_close"),
            b.get("volume"),
        )
        for b in bars
    ]
    if not rows:
        return 0
    with get_conn() as conn:
        conn.executemany(
            """
            INSERT INTO prices_daily
                (stock_id, date, open, high, low, close, adj_close, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(stock_id, date) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, adj_close=excluded.adj_close,
                volume=excluded.volume
            """,
            rows,
        )
    return len(rows)


def get_prices(symbol: str, start: Optional[str] = None, end: Optional[str] = None) -> List[Dict]:
    sql = """
        SELECT p.date, p.open, p.high, p.low, p.close, p.adj_close, p.volume
        FROM prices_daily p
        JOIN stocks s ON s.id = p.stock_id
        WHERE s.symbol = ?
    """
    params: List = [symbol]
    if start:
        sql += " AND p.date >= ?"
        params.append(start)
    if end:
        sql += " AND p.date <= ?"
        params.append(end)
    sql += " ORDER BY p.date"
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [_row_to_dict(r) for r in rows]


def get_recent_bars(stock_id: int, limit: int = 320) -> List[Dict]:
    """Return the most recent `limit` bars for a stock, oldest -> newest."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT date, open, high, low, close, adj_close, volume
            FROM prices_daily WHERE stock_id = ?
            ORDER BY date DESC LIMIT ?
            """,
            (stock_id, limit),
        ).fetchall()
    return [_row_to_dict(r) for r in reversed(rows)]


def latest_price_date(stock_id: int) -> Optional[str]:
    with get_conn() as conn:
        r = conn.execute(
            "SELECT MAX(date) AS d FROM prices_daily WHERE stock_id = ?", (stock_id,)
        ).fetchone()
    d = _row_to_dict(r) if r else {}
    return d.get("d") or None


def price_coverage() -> List[Dict]:
    """Per-stock summary: bar count and date range."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT s.symbol, s.company_name,
                   COUNT(p.date) AS bars,
                   MIN(p.date) AS first_date,
                   MAX(p.date) AS last_date
            FROM stocks s
            LEFT JOIN prices_daily p ON p.stock_id = s.id
            GROUP BY s.id
            ORDER BY s.company_name
            """
        ).fetchall()
    return [_row_to_dict(r) for r in rows]


# -- fundamentals -----------------------------------------------------------
def upsert_fundamental(stock_id: int, score: Optional[float], coverage: Optional[int],
                       data_json: str, updated_at: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO fundamentals (stock_id, score, coverage, data, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(stock_id) DO UPDATE SET score=excluded.score, "
            "coverage=excluded.coverage, data=excluded.data, updated_at=excluded.updated_at",
            (stock_id, score, coverage, data_json, updated_at),
        )


def get_fundamentals_map() -> Dict[int, Dict]:
    """stock_id -> {score, coverage, data, updated_at}."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM fundamentals").fetchall()
    return {_row_to_dict(r)["stock_id"]: _row_to_dict(r) for r in rows}


def get_fundamental(stock_id: int) -> Optional[Dict]:
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM fundamentals WHERE stock_id = ?", (stock_id,)).fetchone()
    return _row_to_dict(r) if r else None


# -- meta -------------------------------------------------------------------
def set_meta(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def get_meta(key: str) -> Optional[str]:
    with get_conn() as conn:
        r = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    if not r:
        return None
    return _row_to_dict(r).get("value")


if __name__ == "__main__":
    init_db()
    if USE_TURSO:
        print(f"Initialised Turso database at {TURSO_DATABASE_URL}")
    else:
        print(f"Initialised SQLite database at {DB_PATH}")
