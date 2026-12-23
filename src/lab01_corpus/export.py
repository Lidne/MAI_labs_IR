"""Экспорт согласованного SQLite snapshot в неизменяемый корпус v1."""
import argparse
from collections import Counter
import hashlib
from itertools import chain
import json
from pathlib import Path
import sqlite3
import statistics
import struct
import sys
import tempfile
import time
from pymongo.errors import PyMongoError

from extract import EXTRACTION_VERSION, LEGACY_EXTRACTION_VERSION, SYNTHETIC_SOURCE, extract


def read_exclusions(exclusions=None):
    exclusion_path = Path(exclusions) if exclusions is not None else Path(__file__).resolve().parents[2] / "config/sources-exclusions.json"
    exclusion_bytes = exclusion_path.read_bytes() if exclusion_path.exists() else b'{"version":1,"urls":{}}\n'
    if exclusions is not None and not exclusion_path.exists():
        raise ValueError("файл исключений не найден")
    exclusion_rules = json.loads(exclusion_bytes)
    if not isinstance(exclusion_rules, dict) or exclusion_rules.get("version") != 1 or not isinstance(exclusion_rules.get("urls"), dict):
        raise ValueError("неверный формат исключений")
    for url, rule in exclusion_rules["urls"].items():
        if not isinstance(rule, dict) or not isinstance(rule.get("reason"), str) or not isinstance(rule.get("note"), str):
            raise ValueError("исключение требует reason и note: " + url)
    return exclusion_bytes, exclusion_rules


def qualify(raw_html, source, url, rules, minimum_words, extraction_version=EXTRACTION_VERSION, *, soup=None):
    result = extract(raw_html, source, extraction_version, soup=soup)
    reason = result.get("reason")
    if url in rules:
        reason = rules[url]["reason"]
    if not reason and ("\0" in url or "\0" in source):
        reason = "nul_field"
    if not reason and result["word_count"] < minimum_words:
        reason = "too_short"
    doi = result.get("doi")
    if doi is not None:
        if not isinstance(doi, str):
            raise ValueError("DOI должен быть строкой")
        doi = doi.strip().lower() or None
    return result, reason, doi


def write_record(binary, metadata, doc_id, row, result, html_size):
    fields = [result["title"], row["url"], row["source"], result["text"]]
    encoded = [field.encode("utf-8") for field in fields]
    if any(len(field) > 0xffffffff for field in encoded[:3]):
        raise ValueError("поле корпуса превышает u32")
    binary.write(struct.pack("<IIIIQ", doc_id, *(len(field) for field in encoded)))
    binary.write(b"".join(encoded))
    metadata.write(json.dumps({"doc_id": doc_id, "url": row["url"], "title": result["title"],
        "source": row["source"], "word_count": result["word_count"], "text_bytes": len(encoded[3]),
        "published_at_raw": result.get("published_at_raw"),
        "author_raw": result.get("author_raw"),
        "doi": result.get("doi"), "journal": result.get("journal"),
        "article_type": result.get("article_type"), "language": result.get("language"),
        "raw_html_bytes": html_size, "raw_bytes_size": row["raw_bytes_size"],
        "content_sha256": row["content_sha256"], "text_sha256": result["text_sha256"],
        "crawled_at": row["crawled_at"]}, ensure_ascii=False) + "\n")


def export(database, destination, minimum_words=2000, require_full=False, exclusions=None, freeze_raw=False,
           extraction_version=EXTRACTION_VERSION, *, mongo_config=None, supplement=None, decisions=False):
    if decisions and (not mongo_config or freeze_raw or supplement):
        raise ValueError("--decisions требует --mongo-config")
    destination = Path(destination)
    if destination.exists():
        raise ValueError("готовый снимок не перезаписывается: " + str(destination))
    if minimum_words < 0:
        raise ValueError("min-words должен быть неотрицательным")
    if supplement is not None and (freeze_raw or require_full):
        raise ValueError("Дополнение требует копии БД и допускает только смешанный снимок")
    exclusion_bytes, exclusion_rules = read_exclusions(exclusions)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=destination.name + ".tmp-", dir=destination.parent))
    (staging / "exclusions.json").write_bytes(exclusion_bytes)
    if decisions:
        from mongo_snapshot import accepted_documents
        rejected, sources = Counter(), Counter()
        lengths = []
        raw = http = size = 0
        with (staging / "corpus.bin").open("wb") as binary, (staging / "documents.jsonl").open("w", encoding="utf-8") as metadata, (staging / "rejections.jsonl").open("w", encoding="utf-8") as audit:
            binary.write(bytes(32))
            rows = accepted_documents(mongo_config, extraction_version, minimum_words, exclusion_rules, audit, rejected)
            for number, (row, result) in enumerate(rows, 1):
                write_record(binary, metadata, number, row, result, row["html_size"])
                sources[row["source"]] += 1
                raw += row["html_size"]
                http += row["raw_bytes_size"]
                size += len(result["text"].encode())
                lengths.append(result["word_count"])
            binary.seek(0)
            binary.write(struct.pack("<8sIIQQ", b"IRCORP01", 1, 32, len(lengths), 0))
        full = 30000 <= len(lengths) <= 50000 and minimum_words >= 2000 and len(sources) == 2
        if not lengths or (require_full and not full):
            raise ValueError("недостаточный корпус MongoDB")
        return publish(staging, destination, extraction_version, True, len(lengths), sources, minimum_words,
                       full, rejected, raw, http, size, lengths, mongo_config, None, 0, True)
    frozen = None
    snapshot = None
    try:
        if freeze_raw:
            from raw_freeze import FrozenRaw
            frozen = FrozenRaw(database, staging / "source.sqlite")
            snapshot = sqlite3.connect((staging / "source.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
        else:
            snapshot = sqlite3.connect(staging / "source.sqlite")
            if mongo_config:
                from mongo_snapshot import copy_mongo
                copy_mongo(mongo_config, snapshot)
            else:
                source = sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)
                try:
                    source.backup(snapshot)
                finally:
                    source.close()
    except Exception:
        if snapshot:
            snapshot.close()
        if frozen:
            frozen.close()
        raise
    snapshot.row_factory = sqlite3.Row
    accepted_count = 0
    rejected = Counter()
    source_counts = Counter()
    raw_bytes = http_bytes = text_bytes = 0
    lengths = []
    try:
        snapshot.execute("CREATE TEMP TABLE accepted(url TEXT PRIMARY KEY, extracted TEXT NOT NULL, text_sha256 TEXT UNIQUE NOT NULL, doi TEXT UNIQUE)")
        # The UTF-8 URL index supplies byte order without sorting gigabytes of HTML.
        utf8 = snapshot.execute("PRAGMA encoding").fetchone()[0] == "UTF-8"
        url_order = "documents.url" if utf8 else "CAST(documents.url AS BLOB)"
        rows = chain(
            snapshot.execute(f"SELECT * FROM documents WHERE source <> ? ORDER BY {url_order}", (SYNTHETIC_SOURCE,)),
            snapshot.execute(f"SELECT * FROM documents WHERE source = ? ORDER BY {url_order}", (SYNTHETIC_SOURCE,)),
        )
        if supplement is not None:
            rows = chain(rows, supplement(snapshot, source_counts))
        with (staging / "rejections.jsonl").open("w", encoding="utf-8", newline="\n") as audit:
            for row in rows:
                result, reason, doi = qualify(row["raw_html"], row["source"], row["url"],
                                              exclusion_rules["urls"], minimum_words, extraction_version)
                if not reason and doi and snapshot.execute("SELECT 1 FROM accepted WHERE doi=?", (doi,)).fetchone():
                    reason = "duplicate_doi"
                if not reason and snapshot.execute("SELECT 1 FROM accepted WHERE text_sha256=?", (result["text_sha256"],)).fetchone():
                    reason = "duplicate_content"
                if reason:
                    if supplement is not None and row["source"] == SYNTHETIC_SOURCE:
                        raise ValueError(f"Отклонён сгенерированный документ {row['url']}: {reason}")
                    rejected[reason] += 1
                    audit.write(json.dumps({"url": row["url"], "source": row["source"], "reason": reason,
                                            "word_count": result.get("word_count")}, ensure_ascii=False) + "\n")
                    continue
                snapshot.execute("INSERT INTO accepted VALUES(?,?,?,?)", (row["url"], json.dumps(result, ensure_ascii=False), result["text_sha256"], doi))
                accepted_count += 1
                source_counts[row["source"]] += 1
                raw_bytes += len(row["raw_html"].encode("utf-8"))
                http_bytes += row["raw_bytes_size"]
                text_bytes += len(result["text"].encode("utf-8"))
                lengths.append(result["word_count"])
        if not accepted_count:
            raise ValueError("ни одного пригодного документа; пустой снимок не публикуется")
        synthetic_count = source_counts.get(SYNTHETIC_SOURCE, 0)
        full_corpus = (not synthetic_count and 30000 <= accepted_count <= 50000 and
                       len(source_counts) >= 2 and minimum_words >= 2000)
        if require_full and synthetic_count:
            raise ValueError("--require-full принимает только корпус из оригинальных статей")
        if require_full and not full_corpus:
            raise ValueError("полный корпус требует 30000–50000 статей, >=2000 слов и >=2 источников")
        biomed_sources = {"mdpi", "frontiers", SYNTHETIC_SOURCE}
        is_biomed = bool(set(source_counts) & biomed_sources)
        if is_biomed and not set(source_counts) <= biomed_sources:
            raise ValueError("Биомедицинские и прежние документы нельзя смешивать в одном снимке")
        with (staging / "corpus.bin").open("wb") as binary, (staging / "documents.jsonl").open("w", encoding="utf-8", newline="\n") as metadata:
            binary.write(struct.pack("<8sIIQQ", b"IRCORP01", 1, 32, accepted_count, 0))
            selected = snapshot.execute(f"SELECT documents.*,accepted.extracted FROM documents JOIN accepted USING(url) ORDER BY {url_order}")
            for doc_id, row in enumerate(selected, 1):
                result = json.loads(row["extracted"])
                html_size = len(row["raw_html"].encode("utf-8"))
                write_record(binary, metadata, doc_id, row, result, html_size)
        snapshot.commit()
        snapshot.close()
        return publish(staging, destination, extraction_version, is_biomed, accepted_count, source_counts,
                       minimum_words, full_corpus, rejected, raw_bytes, http_bytes, text_bytes, lengths,
                       mongo_config, frozen, synthetic_count, False)
    except Exception:
        snapshot.close()
        # Preserve the raw database and rejection audit on failed export for diagnosis.
        (staging / "FAILED.txt").write_text("Экспорт не опубликован. См. исходную БД и rejections.jsonl.\n", encoding="utf-8")
        if frozen:
            frozen.close()
        raise


def publish(staging, destination, extraction_version, is_biomed, accepted_count, source_counts,
                       minimum_words, full_corpus, rejected, raw_bytes, http_bytes, text_bytes, lengths,
                       mongo_config, frozen, synthetic_count, decisions):
    with (staging / "corpus.bin").open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = {"version": 1, "extraction_version": extraction_version,
        "topic": "Биология, молекулярные науки и биомедицина" if is_biomed else "Исследование космоса: космические аппараты, миссии и астрономические открытия",
        "language": "en" if is_biomed else "ru", "stem_profile": "stem-en-v1" if is_biomed else "stem-ru-v1",
        "created_at": int(time.time()), "document_count": accepted_count, "sources": dict(source_counts),
        "snapshot_sha256": digest, "minimum_body_words": minimum_words,
        "full_corpus": full_corpus,
        "rejections": dict(rejected), "raw_html_bytes": raw_bytes, "http_body_bytes": http_bytes,
        "text_bytes": text_bytes, "mean_raw_html_bytes": raw_bytes / accepted_count,
        "mean_text_bytes": text_bytes / accepted_count, "body_words": {"min": min(lengths),
            "median": statistics.median(lengths), "max": max(lengths), "mean": statistics.mean(lengths)},
        "raw_database": "source.sqlite", "exclusions": "exclusions.json",
        "raw_storage": "mongo_to_sqlite" if mongo_config else "frozen_hardlink" if frozen else "sqlite_backup",
        "restore": "Экспортировать source.sqlite тем же export.py с --min-words из manifest и --exclusions exclusions.json; сетевой доступ не нужен"}
    files = ["corpus.bin", "documents.jsonl", "rejections.jsonl", "exclusions.json"]
    if decisions:
        manifest.update(raw_storage="mongodb", raw_database=None,
                        restore="Повторить экспорт --mongo-config с --decisions из неизменённой MongoDB")
    else:
        files.append("source.sqlite")
    if synthetic_count:
        manifest["synthetic_document_count"] = synthetic_count
        manifest["original_document_count"] = accepted_count - synthetic_count
    manifest["sha256"] = {}
    for name in files:
        with (staging / name).open("rb") as stream:
            manifest["sha256"][name] = hashlib.file_digest(stream, "sha256").hexdigest()
    if frozen:
        marker = frozen.publish(manifest["sha256"]["source.sqlite"], digest)
        manifest["sha256"][marker.name] = hashlib.sha256(marker.read_bytes()).hexdigest()
    (staging / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    staging.rename(destination)
    if frozen:
        frozen.close()
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    parser.add_argument("--decisions", action="store_true", help="читать решения MongoDB без копии HTML")
    source.add_argument("--db")
    source.add_argument("--mongo-config", help="YAML робота с MongoDB")
    parser.add_argument("--out", required=True)
    parser.add_argument("--min-words", type=int, default=2000, help="2000 по умолчанию; меньший порог только для явно подписанных фикстур/пилота")
    parser.add_argument("--require-full", action="store_true")
    parser.add_argument("--exclusions", help="сохранённые ручные исключения; по умолчанию config/sources-exclusions.json")
    parser.add_argument("--freeze-raw", action="store_true", help="Остановленная БД навсегда становится неизменяемой; hardlink экономит вторую копию HTML")
    parser.add_argument("--extraction-version", choices=(EXTRACTION_VERSION, LEGACY_EXTRACTION_VERSION), default=EXTRACTION_VERSION)
    args = parser.parse_args()
    try:
        if args.mongo_config and args.freeze_raw:
            parser.error("--freeze-raw поддерживает только SQLite")
        print(json.dumps(export(args.db, args.out, args.min_words, args.require_full, args.exclusions, args.freeze_raw,
                                args.extraction_version, mongo_config=args.mongo_config, decisions=args.decisions), ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, sqlite3.Error, PyMongoError, UnicodeError) as error:
        print("Ошибка экспорта: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
