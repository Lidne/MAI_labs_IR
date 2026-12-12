"""Согласованное состояние очереди и документов робота."""
import sqlite3


DOCUMENT_FIELDS = ("url", "raw_html", "source", "crawled_at", "checked_at", "etag",
                   "last_modified", "content_sha256", "http_status", "raw_bytes_size", "encoding")


def connect(path, *, wal=True):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=" + ("WAL" if wal else "DELETE"))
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


class SQLiteStore:
    def __init__(self, db):
        self.db = db

    def transaction(self):
        return self.db

    def initialize(self):
        pass

    def close(self):
        self.db.close()

    def count(self, table):
        return self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def event(self, values):
        self.db.execute("INSERT INTO events(timestamp,url,event,detail) VALUES(:timestamp,:url,:event,:detail)", values)

    def enqueue(self, url, source, status, discovered_at):
        return self.db.execute("INSERT OR IGNORE INTO frontier(url,source,status,discovered_at) VALUES(?,?,?,?)",
                               (url, source, status, discovered_at)).rowcount

    def schedule(self, url, at):
        self.db.execute("UPDATE frontier SET next_attempt_at=? WHERE url=? AND status='queued' AND attempts=0", (at, url))

    def existing_frontier_urls(self, urls):
        placeholders = ",".join("?" for _ in urls)
        return {row[0] for row in self.db.execute(f"SELECT url FROM frontier WHERE url IN ({placeholders})", urls)}

    def document(self, url):
        return self.db.execute("SELECT * FROM documents WHERE url=?", (url,)).fetchone()

    def replace_document(self, values):
        placeholders = ",".join(":" + field for field in DOCUMENT_FIELDS)
        update = ",".join(f"{field}=excluded.{field}" for field in DOCUMENT_FIELDS if field != "url")
        self.db.execute(f"INSERT INTO documents VALUES({placeholders}) ON CONFLICT(url) DO UPDATE SET {update}", values)

    def patch_document(self, url, **values):
        self._patch("documents", url, values)

    def patch_frontier(self, url, **values):
        self._patch("frontier", url, values)

    def _patch(self, table, url, values):
        fields = ",".join(f"{field}=:{field}" for field in values)
        self.db.execute(f"UPDATE {table} SET {fields} WHERE url=:url", {**values, "url": url})

    def alias(self, url, final):
        self.db.execute("INSERT OR REPLACE INTO aliases VALUES(?,?)", (url, final))

    def recover(self):
        self.db.execute("UPDATE frontier SET status='queued',attempts=max(attempts-1,0),next_attempt_at=0 WHERE status='in_progress'")

    def recheck(self, threshold):
        self.db.execute("""UPDATE frontier SET status='queued',attempts=0,next_attempt_at=0
                           WHERE url IN (SELECT url FROM documents WHERE checked_at<=?)""", (threshold,))

    def next(self, source, now):
        return self.db.execute("""SELECT * FROM frontier WHERE status='queued' AND source=? AND next_attempt_at<=?
                                  ORDER BY next_attempt_at,discovered_at,url LIMIT 1""", (source, now)).fetchone()

    def next_time(self):
        return self.db.execute("SELECT min(next_attempt_at) FROM frontier WHERE status='queued'").fetchone()[0]

    def pause_source(self, source, error):
        self.db.execute("UPDATE frontier SET status='blocked',last_error=? WHERE source=? AND status='queued'", (error, source))

    def collection_settings(self, settings, legacy_version=None):
        import json
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS collection_settings(settings TEXT PRIMARY KEY)")
            self.db.execute("""CREATE TABLE IF NOT EXISTS collection_decisions(
                url TEXT PRIMARY KEY, source TEXT NOT NULL, reason TEXT,
                body_hash TEXT UNIQUE, doi TEXT UNIQUE)""")
            stored = self.db.execute("SELECT settings FROM collection_settings").fetchone()
            if stored is None:
                self.db.execute("INSERT INTO collection_settings VALUES(?)", (settings,))
            else:
                saved, requested = json.loads(stored["settings"]), json.loads(settings)
                if saved[1:] != requested[1:] or saved[0] not in (requested[0], legacy_version):
                    raise ValueError("параметры отбора изменились; нужна отдельная БД")
                settings = stored["settings"]
            if self.db.execute("""SELECT 1 FROM documents LEFT JOIN collection_decisions USING(url)
                                  WHERE collection_decisions.url IS NULL LIMIT 1""").fetchone():
                raise ValueError("в БД есть HTML без решений отбора; нужна отдельная БД")
        return settings

    def accepted_counts(self):
        return dict(self.db.execute("SELECT source,count(*) FROM collection_decisions WHERE reason IS NULL GROUP BY source"))

    def has_decision(self, key, value):
        return self.db.execute(f"SELECT 1 FROM collection_decisions WHERE {key}=?", (value,)).fetchone() is not None

    def record_decision(self, url, source, reason, body_hash, doi, result):
        self.db.execute("INSERT INTO collection_decisions VALUES(?,?,?,?,?)",
                        (url, source, reason, body_hash if not reason else None, doi if not reason else None))

    def special_rejections(self):
        return self.db.execute("""SELECT url,reason FROM collection_decisions
            WHERE reason IN ('duplicate_doi','duplicate_content','second_source_required') ORDER BY url""")


def open_store(config):
    if config["db"]["driver"] == "mongo":
        from mongo_storage import MongoStore
        return MongoStore(config["mongo_database"])
    return SQLiteStore(connect(config["database_path"]))
