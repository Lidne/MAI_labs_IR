"""Чтение MongoDB в переносимый SQLite-файл формата снимка v1."""
from contextlib import closing
import fcntl
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab02_crawler"))
from main import load_config
from storage import DOCUMENT_FIELDS, connect, open_store


def copy_mongo(config_path, sqlite):
    config = load_config(Path(config_path).resolve())
    if config["db"]["driver"] != "mongo":
        raise ValueError("для --mongo-config ожидается MongoDB")
    path = config["database_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with Path(str(path) + ".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        with closing(open_store(config)) as store, closing(connect(sqlite.execute("PRAGMA database_list").fetchone()[2], wal=False)) as copy:
            tables = {
                "documents": DOCUMENT_FIELDS,
                "frontier": ("url", "source", "status", "attempts", "next_attempt_at", "last_error", "discovered_at"),
                "aliases": ("url", "final_url"),
                "events": ("timestamp", "url", "event", "detail"),
            }
            with copy:
                for table, fields in tables.items():
                    placeholders = ",".join("?" for _ in fields)
                    with store.db[table].find(sort=[("_id", 1)]) as rows:
                        copy.executemany(f"INSERT INTO {table} ({','.join(fields)}) VALUES({placeholders})",
                                         (tuple(row[field] for field in fields) for row in rows))
