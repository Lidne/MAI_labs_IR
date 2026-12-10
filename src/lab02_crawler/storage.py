"""Согласованное состояние очереди и документов робота."""
import sqlite3


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS documents (
        url TEXT PRIMARY KEY, raw_html TEXT NOT NULL, source TEXT NOT NULL,
        crawled_at INTEGER NOT NULL, checked_at INTEGER NOT NULL,
        etag TEXT, last_modified TEXT, content_sha256 TEXT NOT NULL,
        http_status INTEGER NOT NULL, raw_bytes_size INTEGER NOT NULL, encoding TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS frontier (
        url TEXT PRIMARY KEY, source TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('queued','in_progress','done','failed','blocked')),
        attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at REAL NOT NULL DEFAULT 0,
        last_error TEXT, discovered_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS aliases (url TEXT PRIMARY KEY, final_url TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY, timestamp REAL NOT NULL, url TEXT, event TEXT NOT NULL, detail TEXT);
    CREATE INDEX IF NOT EXISTS frontier_ready ON frontier(source,status,next_attempt_at,discovered_at,url);
    """)
    return db
