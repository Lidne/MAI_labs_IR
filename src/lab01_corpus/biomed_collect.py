"""Resume a bounded MDPI + Frontiers crawl until the eligible article target."""
import argparse
from collections import Counter
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys

import yaml
from pymongo.errors import PyMongoError

from export import EXTRACTION_VERSION, LEGACY_EXTRACTION_VERSION, qualify, read_exclusions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab02_crawler"))
from main import Crawler, load_config
from storage import open_store


MINIMUM_WORDS = 2000
SOURCES = {"mdpi", "frontiers"}


class ArticleCollector(Crawler):
    keep_saved_documents = True

    def __init__(self, config, database, target, rules, rules_digest):
        super().__init__(config, database)
        self.target = target
        self.rules = rules
        settings = json.dumps([EXTRACTION_VERSION, MINIMUM_WORDS, target, rules_digest])
        saved = self.store.collection_settings(settings, LEGACY_EXTRACTION_VERSION)
        self.extraction_version = json.loads(saved)[0]
        self.accepted = Counter(self.store.accepted_counts())
        self.total = self.accepted.total()

    def document_saved(self, url, source, raw_html, *, soup=None):
        result, reason, doi = qualify(raw_html, source, url, self.rules["urls"], MINIMUM_WORDS,
                                      self.extraction_version, soup=soup)
        body_hash = result.get("text_sha256")
        if not reason:
            if doi and self.store.has_decision("doi", doi):
                reason = "duplicate_doi"
            elif self.store.has_decision("body_hash", body_hash):
                reason = "duplicate_content"
            elif self.total >= self.target:
                reason = "target_reached"
            elif self.total == self.target - 1 and self.accepted[source] == self.total:
                reason = "second_source_required"
        self.store.record_decision(url, source, reason, body_hash, doi, result)
        if not reason:
            self.accepted[source] += 1
            self.total += 1
            if self.total % 100 == 0 or self.total == self.target:
                self.event(url, "eligible_progress", f"{self.total}/{self.target}")

    def document_limit_reached(self):
        return self.total >= self.target or super().document_limit_reached()

    def write_export_rules(self, path):
        rules = {"version": 1, "urls": dict(self.rules["urls"])}
        # Keep the winners chosen during collection when export walks URLs in lexical order.
        for url, reason in self.store.special_rejections():
            rules["urls"][url] = {"reason": reason, "note": "Решение, сохранённое при остановке по целевому объёму."}
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(rules, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config/crawler-biomed-mongo.yaml"))
    parser.add_argument("--target", type=int)
    parser.add_argument("--exclusions", type=Path)
    args = parser.parse_args()
    config = load_config(args.config.resolve(), default_delay_seconds=1.0)
    target = args.target if args.target is not None else config["logic"].get("eligible_target", 31000)
    if target < 2:
        parser.error("для двух источников нужно не менее двух статей")
    if config["logic"].get("mode", "crawl") != "crawl" or {source["id"] for source in config["sources"]} != SOURCES:
        parser.error("сборщик требует режим crawl и источники mdpi и frontiers")
    rules_bytes, rules = read_exclusions(args.exclusions)
    path = config["database_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with Path(str(path) + ".lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if Path(str(path) + ".frozen.json").exists():
            raise ValueError("замороженная БД не изменяется")
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()) + "\n")
        lock.flush()
        with closing(open_store(config)) as database:
            collector = ArticleCollector(config, database, target, rules, hashlib.sha256(rules_bytes).hexdigest())

            def stop(signum, frame):
                collector.stopping = True

            signal.signal(signal.SIGINT, stop)
            signal.signal(signal.SIGTERM, stop)
            try:
                if collector.total < target:
                    collector.run()
            finally:
                collector.session.close()
            export_rules = Path(str(path) + ".export-exclusions.json")
            complete = collector.total == target and set(collector.accepted) == SOURCES
            if complete:
                collector.write_export_rules(export_rules)
            print(json.dumps({"status": "complete" if complete else "interrupted" if collector.stopping else "target_not_reached",
                              "database": config.get("mongo_database", str(path)), "eligible": collector.total, "sources": dict(collector.accepted),
                              "target": target, "export_exclusions": str(export_rules) if complete else None},
                             ensure_ascii=False), flush=True)
            return 0 if complete else 130 if collector.stopping else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, sqlite3.Error, PyMongoError, yaml.YAMLError) as error:
        print("Сбор остановлен: " + str(error), file=sys.stderr)
        sys.exit(2)
