"""Migrate local SQLite data to Turso cloud database.

Usage:
    TURSO_DATABASE_URL=libsql://... TURSO_AUTH_TOKEN=... python migrate_to_turso.py

This script:
  1. Reads all data from the local SQLite database (data/quanttrend.db)
  2. Creates the schema in Turso
  3. Bulk-inserts all rows

Run this ONCE to seed the cloud database. After that, GitHub Actions handles
incremental updates via fetch_realtime.py.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import time

# Force local SQLite for reading (unset Turso vars temporarily)
_turso_url = os.environ.pop("TURSO_DATABASE_URL", None)
_turso_token = os.environ.pop("TURSO_AUTH_TOKEN", None)

import db as local_db
import libsql_experimental as libsql


def main():
    if not _turso_url or not _turso_token:
        print("ERROR: Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN env vars.")
        sys.exit(1)

    print(f"Source: {local_db.DB_PATH}")
    print(f"Target: {_turso_url}")

    # Connect to local SQLite
    src = sqlite3.connect(str(local_db.DB_PATH))
    src.row_factory = sqlite3.Row

    # Connect to Turso
    dst = libsql.connect(_turso_url, auth_token=_turso_token)

    # 1. Create schema
    print("\nCreating schema in Turso...")
    schema_stmts = [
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
    for stmt in schema_stmts:
        dst.execute(stmt)
    dst.commit()
    print("Schema created.")

    # 2. Migrate stocks
    print("\nMigrating stocks...")
    stocks = src.execute("SELECT * FROM stocks").fetchall()
    for s in stocks:
        dst.execute(
            """INSERT INTO stocks (id, symbol, yahoo_ticker, company_name, industry, isin, indices)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   symbol=excluded.symbol, yahoo_ticker=excluded.yahoo_ticker,
                   company_name=excluded.company_name, industry=excluded.industry,
                   isin=excluded.isin, indices=excluded.indices""",
            (s["id"], s["symbol"], s["yahoo_ticker"], s["company_name"],
             s["industry"], s["isin"], s["indices"]),
        )
    dst.commit()
    print(f"  {len(stocks)} stocks migrated.")

    # 3. Migrate prices_daily (in chunks)
    print("\nMigrating prices_daily...")
    CHUNK = 5000
    total_prices = src.execute("SELECT COUNT(*) FROM prices_daily").fetchone()[0]
    print(f"  {total_prices:,} total rows to migrate")

    offset = 0
    t0 = time.time()
    while offset < total_prices:
        rows = src.execute(
            "SELECT * FROM prices_daily ORDER BY stock_id, date LIMIT ? OFFSET ?",
            (CHUNK, offset),
        ).fetchall()
        if not rows:
            break
        dst.executemany(
            """INSERT INTO prices_daily (stock_id, date, open, high, low, close, adj_close, volume)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(stock_id, date) DO UPDATE SET
                   open=excluded.open, high=excluded.high, low=excluded.low,
                   close=excluded.close, adj_close=excluded.adj_close, volume=excluded.volume""",
            [(r["stock_id"], r["date"], r["open"], r["high"], r["low"],
              r["close"], r["adj_close"], r["volume"]) for r in rows],
        )
        dst.commit()
        offset += CHUNK
        pct = min(100, offset / total_prices * 100)
        elapsed = time.time() - t0
        print(f"  {offset:>8,} / {total_prices:,} ({pct:.0f}%)  [{elapsed:.0f}s]")

    # 4. Migrate meta
    print("\nMigrating meta...")
    meta = src.execute("SELECT * FROM meta").fetchall()
    for m in meta:
        dst.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (m["key"], m["value"]),
        )
    dst.commit()
    print(f"  {len(meta)} meta entries migrated.")

    # 5. Migrate fundamentals
    print("\nMigrating fundamentals...")
    funda = src.execute("SELECT * FROM fundamentals").fetchall()
    for f in funda:
        dst.execute(
            """INSERT INTO fundamentals (stock_id, score, coverage, data, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(stock_id) DO UPDATE SET
                   score=excluded.score, coverage=excluded.coverage,
                   data=excluded.data, updated_at=excluded.updated_at""",
            (f["stock_id"], f["score"], f["coverage"], f["data"], f["updated_at"]),
        )
    dst.commit()
    print(f"  {len(funda)} fundamentals migrated.")

    src.close()
    dst.close()

    elapsed = time.time() - t0
    print(f"\nMigration complete in {elapsed:.0f}s.")


if __name__ == "__main__":
    main()
