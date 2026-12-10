"""Неизменяемая сырая SQLite без второй физической копии большого HTML-корпуса."""
import fcntl
import json
import os
from pathlib import Path
import sqlite3


class FrozenRaw:
    def __init__(self, database, target):
        self.database = Path(database).resolve()
        if not self.database.is_file():
            raise FileNotFoundError("Сырая БД не найдена: " + str(self.database))
        self.target = Path(target)
        self.marker = Path(str(self.database) + ".frozen.json")
        self.lock = Path(str(self.database) + ".lock").open("a+")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not self.marker.exists():
                # После остановки писателя переносим все зафиксированные WAL-страницы в основной файл.
                connection = sqlite3.connect(self.database)
                try:
                    result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                    if result[0] != 0:
                        raise ValueError("WAL занят: нельзя заморозить сырую БД")
                finally:
                    connection.close()
            os.link(self.database, self.target)
        except Exception:
            self.close()
            raise

    def publish(self, raw_sha256, corpus_sha256):
        value = {"version": 1, "immutable": True, "raw_sha256": raw_sha256,
                 "snapshot_sha256": corpus_sha256}
        if self.marker.exists():
            previous = json.loads(self.marker.read_text(encoding="utf-8"))
            if previous.get("raw_sha256") != raw_sha256:
                raise ValueError("Замороженная сырая БД была изменена")
        else:
            with self.marker.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")
                stream.flush()
                os.fsync(stream.fileno())
        # Этот маркер защищает и прямой путь source.sqlite внутри готового снимка.
        marker = Path(str(self.target) + ".frozen.json")
        with marker.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return marker

    def close(self):
        if self.lock:
            self.lock.close()
            self.lock = None
