"""Локальное MongoDB-хранилище робота."""
from contextlib import contextmanager
import os

from pymongo import ASCENDING, MongoClient
from pymongo.read_concern import ReadConcern
from pymongo.write_concern import WriteConcern


class MongoStore:
    def __init__(self, name, *, importing=False):
        uri = os.environ.get("MONGO_URI", "mongodb://127.0.0.1:27017/?replicaSet=ir&directConnection=true")
        self.client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self.db = self.client[name]
        self.session = None
        try:
            self.db.command("ping")
            state = self.db.metadata.find_one({"_id": "migration"})
            if not importing and state and state["state"] != "ready":
                raise ValueError("импорт MongoDB не завершён")
        except Exception:
            self.client.close()
            raise

    def initialize(self):
        self.db.frontier.create_index([("source", ASCENDING), ("status", ASCENDING),
                                       ("next_attempt_at", ASCENDING), ("discovered_at", ASCENDING), ("_id", ASCENDING)])
        self.db.frontier.create_index([("status", ASCENDING), ("next_attempt_at", ASCENDING)])
        self.db.documents.create_index("checked_at")
        self.db.events.create_index("timestamp")
        for key in ("doi", "body_hash"):
            self.db.collection_decisions.create_index(key, unique=True,
                partialFilterExpression={key: {"$type": "string"}, "reason": {"$type": "null"}})

    def close(self):
        self.client.close()

    @contextmanager
    def transaction(self):
        with self.client.start_session() as session:
            self.session = session
            try:
                with session.start_transaction(read_concern=ReadConcern("snapshot"), write_concern=WriteConcern("majority")):
                    yield
            finally:
                self.session = None

    def count(self, table):
        return self.db[table].count_documents({}, hint="_id_", session=self.session)

    def event(self, values):
        self.db.events.insert_one(values, session=self.session)

    def enqueue(self, url, source, status, discovered_at):
        row = dict(url=url, source=source, status=status, discovered_at=discovered_at,
                   attempts=0, next_attempt_at=0, last_error=None)
        return int(self.db.frontier.update_one({"_id": url}, {"$setOnInsert": row}, upsert=True,
                                              session=self.session).upserted_id is not None)

    def schedule(self, url, at):
        self.db.frontier.update_one({"_id": url, "status": "queued", "attempts": 0},
                                    {"$set": {"next_attempt_at": at}}, session=self.session)

    def existing_frontier_urls(self, urls):
        return {row["_id"] for row in self.db.frontier.find({"_id": {"$in": urls}}, {"_id": 1}, session=self.session)}

    def document(self, url):
        return self.db.documents.find_one({"_id": url}, session=self.session)

    def replace_document(self, values):
        self.db.documents.replace_one({"_id": values["url"]}, values, upsert=True, session=self.session)

    def patch_document(self, url, **values):
        self.db.documents.update_one({"_id": url}, {"$set": values}, session=self.session)

    def patch_frontier(self, url, **values):
        self.db.frontier.update_one({"_id": url}, {"$set": values}, session=self.session)

    def alias(self, url, final):
        self.db.aliases.replace_one({"_id": url}, {"url": url, "final_url": final}, upsert=True, session=self.session)

    def recover(self):
        self.db.frontier.update_many({"status": "in_progress"}, [{"$set": {
            "status": "queued", "attempts": {"$max": [{"$subtract": ["$attempts", 1]}, 0]}, "next_attempt_at": 0}}],
                                     session=self.session)

    def recheck(self, threshold):
        query = {"checked_at": {"$lte": threshold}}
        for row in self.db.documents.find(query, {"_id": 1}, session=self.session):
            self.patch_frontier(row["_id"], status="queued", attempts=0, next_attempt_at=0)

    def next(self, source, now):
        return self.db.frontier.find_one({"status": "queued", "source": source, "next_attempt_at": {"$lte": now}},
                                         sort=[("next_attempt_at", 1), ("discovered_at", 1), ("_id", 1)])

    def next_time(self):
        row = self.db.frontier.find_one({"status": "queued"}, sort=[("next_attempt_at", 1)])
        return row["next_attempt_at"] if row else None

    def pause_source(self, source, error):
        self.db.frontier.update_many({"source": source, "status": "queued"},
                                     {"$set": {"status": "blocked", "last_error": error}}, session=self.session)

    def check_disk(self, minimum):
        stats = self.db.command("dbStats")
        if "fsTotalSize" in stats and stats["fsTotalSize"] - stats["fsUsedSize"] < minimum:
            raise OSError("Остановка по диску MongoDB: очередь сохранена")

    def collection_settings(self, settings, legacy_version=None):
        self.initialize()
        row = self.db.metadata.find_one({"_id": "collection"})
        if row is None:
            if self.count("documents"):
                raise ValueError("в MongoDB есть HTML без решений отбора; используйте скрипт миграции")
            self.db.metadata.insert_one({"_id": "collection", "settings": settings})
        elif row["settings"] != settings:
            raise ValueError("параметры отбора MongoDB изменились")
        return settings

    def accepted_counts(self):
        rows = self.db.collection_decisions.aggregate([
            {"$match": {"reason": None}}, {"$group": {"_id": "$source", "count": {"$sum": 1}}}])
        return {row["_id"]: row["count"] for row in rows}

    def has_decision(self, key, value):
        # Include both predicates from the partial index so MongoDB can use it.
        query = {"reason": {"$type": "null"}, key: {"$eq": value, "$type": "string"}}
        return self.db.collection_decisions.find_one(query, {"_id": 1}, session=self.session) is not None

    def record_decision(self, url, source, reason, body_hash, doi, result):
        extracted = {key: value for key, value in result.items() if key != "body"}
        self.db.collection_decisions.insert_one({"_id": url, "source": source, "reason": reason,
                                                 "body_hash": body_hash, "doi": doi, "extracted": extracted},
                                                session=self.session)

    def special_rejections(self):
        query = {"reason": {"$in": ["duplicate_doi", "duplicate_content", "second_source_required", "target_reached"]}}
        for row in self.db.collection_decisions.find(query).sort("_id", 1):
            yield row["_id"], row["reason"]

    def progress(self):
        event = self.db.events.find_one(sort=[("timestamp", -1)])
        groups = self.db.frontier.aggregate([{"$group": {"_id": "$status", "count": {"$sum": 1}}}])
        eligible = self.accepted_counts()
        return {"documents": self.count("documents"), "last_progress_at": event["timestamp"] if event else None,
                "frontier": {row["_id"]: row["count"] for row in groups},
                "eligible": eligible, "eligible_total": sum(eligible.values())}
