"""Объединение согласованных сырых БД разных пилотов для общего экспорта."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab02_crawler"))
from storage import connect

FIELDS = ("url", "raw_html", "source", "crawled_at", "checked_at", "etag", "last_modified",
          "content_sha256", "http_status", "raw_bytes_size", "encoding")


def merge(inputs, destination):
    destination = Path(destination)
    if destination.exists():
        raise ValueError("готовый результат не перезаписывается")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=destination.name + ".tmp-", dir=destination.parent))
    output = connect(staging / "crawl.sqlite")
    provenance = []
    try:
        for input_path in inputs:
            digest = hashlib.sha256()
            count = inserted = duplicates = 0
            with sqlite3.connect("file:" + str(Path(input_path).resolve()) + "?mode=ro", uri=True) as source:
                source.row_factory = sqlite3.Row
                source.execute("BEGIN")
                # A read transaction sees one consistent SQLite state, including WAL.
                with output:
                    for row in source.execute("SELECT " + ",".join(FIELDS) + " FROM documents ORDER BY CAST(url AS BLOB)"):
                        count += 1
                        values = tuple(row[key] for key in FIELDS)
                        digest.update(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")
                        previous = output.execute("SELECT source,content_sha256 FROM documents WHERE url=?", (row["url"],)).fetchone()
                        if previous:
                            if previous["source"] != row["source"] or previous["content_sha256"] != row["content_sha256"]:
                                raise ValueError("различающиеся версии одного URL: " + row["url"])
                            duplicates += 1
                            continue
                        output.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)", values)
                        output.execute("INSERT INTO frontier(url,source,status,attempts,discovered_at) VALUES(?,?,'done',0,?)",
                                       (row["url"], row["source"], row["crawled_at"]))
                        inserted += 1
                source.rollback()
            provenance.append({"input": str(input_path), "documents_observed": count, "inserted": inserted,
                               "same_version_duplicates": duplicates, "ordered_document_rows_sha256": digest.hexdigest()})
        count = output.execute("SELECT count(*) FROM documents").fetchone()[0]
        output.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        output.close()
        with (staging / "crawl.sqlite").open("rb") as stream:
            database_sha = hashlib.file_digest(stream, "sha256").hexdigest()
        (staging / "manifest.json").write_text(json.dumps({"version": 1, "created_at": int(time.time()),
            "document_count": count, "inputs": provenance, "database_sha256": database_sha,
            "scope": "Согласованные raw documents для экспорта. Это не состояние возобновления роботов; их исходные БД/очереди сохранены отдельно."},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        staging.rename(destination)
        return {"document_count": count, "database": str(destination / "crawl.sqlite"), "database_sha256": database_sha}
    except Exception:
        output.close()
        (staging / "FAILED.txt").write_text("Результат не опубликован. Исходные БД не менялись.\n", encoding="utf-8")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", action="append", required=True, help="повторить для каждой исходной БД")
    parser.add_argument("--out", required=True, help="новый каталог crawl.sqlite + manifest")
    args = parser.parse_args()
    try:
        print(json.dumps(merge(args.db, args.out), ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, sqlite3.Error) as error:
        print("Ошибка объединения: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
