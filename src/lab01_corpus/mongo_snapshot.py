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


def accepted_documents(config_path, version, minimum, rules, audit, rejected):
    """Read metadata and decisions at the same MongoDB cluster time."""
    import hashlib
    import json
    from export import read_exclusions

    config = load_config(Path(config_path).resolve())
    if config["db"]["driver"] != "mongo":
        raise ValueError("ожидается MongoDB")
    with Path(str(config["database_path"]) + ".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        with closing(open_store(config)) as store, store.client.start_session(snapshot=True) as session:
            db = store.db
            settings = db.metadata.find_one({"_id": "collection"}, session=session)
            if not settings:
                raise ValueError("нет настроек сбора")
            adapter, threshold, target, policy = json.loads(settings["settings"])
            original, saved = read_exclusions()
            if (adapter != version or threshold != minimum or rules["urls"] != saved["urls"]
                    or hashlib.sha256(original).hexdigest() != policy):
                raise ValueError("настройки экспорта отличаются от условий сбора")
            project = {"url": 1, "source": 1, "crawled_at": 1, "content_sha256": 1,
                       "raw_bytes_size": 1, "html_size": {"$strLenBytes": "$raw_html"}}
            documents = {r["_id"]: r for r in db.documents.aggregate([{"$project": project}], session=session)}
            dois, hashes = set(), set()
            for decision in db.collection_decisions.find(session=session).sort("_id", 1):
                url = decision["_id"]
                row = documents.pop(url, None)
                if not row or row["url"] != url or row["source"] != decision["source"]:
                    raise ValueError("решение без соответствующего документа " + url)
                result = decision["extracted"]
                reason = decision["reason"]
                if reason is not None:
                    rejected[reason] += 1
                    audit.write(json.dumps({"url": url, "source": row["source"], "reason": reason,
                                            "word_count": result.get("word_count")}) + "\n")
                    continue
                body = result["text"].removeprefix(result["title"] + "\n")
                digest = hashlib.sha256(" ".join(body.split()).encode()).hexdigest()
                doi = decision["doi"]
                if (not doi or doi != result["doi"].strip().lower() or result["language"] != "en"
                        or result["word_count"] < minimum or url in rules["urls"]
                        or row["source"] not in ("mdpi", "frontiers") or body == result["text"]
                        or digest != decision["body_hash"] or digest != result["text_sha256"]
                        or doi in dois or digest in hashes):
                    raise ValueError("некорректное решение или дубликат " + url)
                dois.add(doi)
                hashes.add(digest)
                yield row, result
            if documents or len(dois) != target:
                raise ValueError("неполный набор решений или не достигнута цель сбора")
