"""Импорт согласованной SQLite в новую локальную MongoDB с повторным отбором."""
import argparse
from contextlib import closing
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

import yaml
from pymongo.errors import PyMongoError

from biomed_collect import ArticleCollector, SOURCES
from export import read_exclusions
from main import load_config
from mongo_storage import MongoStore


def copy_table(sqlite, mongo, name, id_column):
    rows = sqlite.execute(f"SELECT * FROM {name}")
    while batch := rows.fetchmany(500):
        mongo.db[name].insert_many([{"_id": row[id_column], **dict(row)} for row in batch])


def migrate(sqlite_path, config, target, exclusions):
    rules_bytes, rules = read_exclusions(exclusions)
    path = config["database_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    uri = sqlite_path.resolve().as_uri() + "?mode=ro"
    with Path(str(path) + ".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(uri, uri=True)) as sqlite, closing(MongoStore(config["mongo_database"], importing=True)) as mongo:
            if mongo.db.list_collection_names():
                raise ValueError("выберите пустую базу MongoDB; существующий импорт и данные сохраняются")
            sqlite.row_factory = sqlite3.Row
            sqlite.execute("BEGIN")
            raw_count = sqlite.execute("SELECT count(*) FROM documents").fetchone()[0]
            if sqlite.execute("SELECT 1 FROM documents WHERE source NOT IN ('mdpi','frontiers') LIMIT 1").fetchone():
                raise ValueError("импорт ожидает биомедицинскую SQLite")
            mongo.db.metadata.insert_one({"_id": "migration", "state": "importing", "sqlite": str(sqlite_path)})
            collector = ArticleCollector(config, mongo, target, rules, hashlib.sha256(rules_bytes).hexdigest())
            try:
                for index, row in enumerate(sqlite.execute("SELECT * FROM documents ORDER BY rowid")):
                    if index % 100 == 0:
                        collector.check_disk()
                    with mongo.transaction():
                        mongo.replace_document(dict(row))
                        collector.document_saved(row["url"], row["source"], row["raw_html"])
                for table, id_column in (("frontier", "url"), ("aliases", "url"), ("events", "id")):
                    copy_table(sqlite, mongo, table, id_column)
                expected = {name: sqlite.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                            for name in ("documents", "frontier", "aliases", "events")}
                expected["collection_decisions"] = raw_count
                for name, count in expected.items():
                    if name == "events":
                        actual = mongo.db.events.count_documents({"id": {"$exists": True}})
                    else:
                        actual = mongo.count(name)
                    if actual != count:
                        raise ValueError(f"не совпадает число записей в {name}: {actual} вместо {count}")
                mongo.db.metadata.update_one({"_id": "migration"}, {"$set": {"state": "ready", "counts": expected}})
                return {"status": "ready", "database": mongo.db.name, "copied": expected,
                        "eligible": collector.total, "sources": dict(collector.accepted), "target": target}
            finally:
                collector.session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/raw/biomed.sqlite"))
    parser.add_argument("--config", type=Path, default=Path("config/crawler-biomed-mongo.yaml"))
    parser.add_argument("--target", type=int)
    parser.add_argument("--exclusions", type=Path)
    args = parser.parse_args()
    config = load_config(args.config)
    target = args.target if args.target is not None else config["logic"].get("eligible_target", 31000)
    if config["db"]["driver"] != "mongo" or {source["id"] for source in config["sources"]} != SOURCES or target < 2:
        parser.error("нужен MongoDB-конфиг с MDPI и Frontiers и цель не менее двух статей")
    result = migrate(args.db, config, target, args.exclusions)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sqlite3.Error, PyMongoError, yaml.YAMLError) as error:
        sys.exit("Импорт не завершён: " + str(error))
