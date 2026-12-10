"""Ограниченная проверка источников через тот же робот и аудит длин."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys
import time
import re
import shutil
from datetime import datetime
import yaml

from extract import extract


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/crawler.yaml")
    parser.add_argument("--out", default="artifacts/corpus/pilot")
    parser.add_argument("--max-requests", type=int, default=160)
    parser.add_argument("--analyze-only", action="store_true", help="не запускать робот, только анализ сохранённой БД")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    config_file = out / "crawler-pilot.yaml"
    input_config = config_file if args.analyze_only and config_file.exists() else Path(args.config)
    config = yaml.safe_load(input_config.read_text(encoding="utf-8"))
    config["db"]["path"] = str(out / "crawl.sqlite")
    config["logic"]["max_requests"] = args.max_requests
    config["logic"]["max_documents"] = 120
    config["logic"]["max_attempts"] = 1
    config["logic"]["request_timeout_seconds"] = 20
    # Include known publications: a sitemap-first breadth scan alone is not a pilot.
    known = {"novosti_kosmonavtiki": ["https://novosti-kosmonavtiki.ru/articles/213472/"],
             "astronet": ["https://www.astronet.ru/db/msg/1211721"],
             "in_space": ["https://in-space.ru/james-webb-obnaruzhil-neobychnoe-raspredelenie-uglekislogo-gaza-na-evrope/"]}
    if not args.analyze_only:
        for source in config["sources"]:
            source["seeds"] = known.get(source["id"], []) + source["seeds"]
        config_file.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    returncode = None
    if not args.analyze_only:
        with (out / "crawl.log").open("a", encoding="utf-8") as log:
            run = subprocess.run([sys.executable, str(Path(__file__).parents[1] / "lab02_crawler/main.py"), str(config_file)], stdout=log, stderr=log)
            returncode = run.returncode
    database = sqlite3.connect(out / "crawl.sqlite")
    database.row_factory = sqlite3.Row
    records = []
    for row in database.execute("SELECT * FROM documents ORDER BY source,url"):
        result = extract(row["raw_html"], row["source"])
        records.append({"url": row["url"], "source": row["source"], "raw_bytes_size": row["raw_bytes_size"],
                        "raw_html_bytes": len(row["raw_html"].encode()), "word_count": result.get("word_count"),
                        "reason": result.get("reason"), "title": result.get("title"),
                        "published_at_raw": result.get("published_at_raw"),
                        "text_sha256": result.get("text_sha256"),
                        "text_bytes": len(result.get("text", "").encode("utf-8")),
                        "text_start": result.get("body", "")[:500], "text_end": result.get("body", "")[-500:]})
    summary = {"timestamp": int(time.time()), "crawler_returncode": returncode, "documents": len(records),
               "max_requests": args.max_requests, "sources": {}, "full_corpus_approved": False}
    for source in config["sources"]:
        selected = [row for row in records if row["source"] == source["id"]]
        lengths = [row["word_count"] for row in selected if row["word_count"] is not None]
        bins = Counter()
        for count in lengths:
            bins["<500" if count < 500 else "500-999" if count < 1000 else "1000-1999" if count < 2000 else ">=2000"] += 1
        summary["sources"][source["id"]] = {"downloaded": len(selected), "extracted": len(lengths),
            "length_bins": dict(bins), "median_body_words": statistics.median(lengths) if lengths else None,
            "mean_body_words": statistics.mean(lengths) if lengths else None,
            "frontier": dict(database.execute("SELECT status,count(*) FROM frontier WHERE source=? GROUP BY status", (source["id"],)).fetchall())}
        dates = []
        for row in selected:
            value = row.get("published_at_raw")
            if not value:
                continue
            for date_format in (None, "%d.%m.%Y %H:%M"):
                try:
                    parsed = datetime.fromisoformat(value) if date_format is None else datetime.strptime(value, date_format)
                    dates.append(parsed.date().isoformat())
                    break
                except ValueError:
                    pass
        item = summary["sources"][source["id"]]
        item["publication_dates_observed"] = {"min": min(dates) if dates else None, "max": max(dates) if dates else None, "parsed_count": len(dates)}
        item["rejections"] = dict(Counter(row["reason"] for row in selected if row.get("reason")))
        item["raw_html_bytes"] = sum(row["raw_html_bytes"] for row in selected)
        item["http_body_bytes"] = sum(row["raw_bytes_size"] for row in selected)
        item["text_bytes"] = sum(row["text_bytes"] for row in selected)
        hashes = [row["text_sha256"] for row in selected if row.get("text_sha256")]
        item["exact_duplicate_bodies"] = len(hashes) - len(set(hashes))
        pattern = source.get("document_pattern")
        if pattern:
            from urllib.parse import urlsplit
            summary["sources"][source["id"]]["candidate_document_urls"] = sum(
                bool(re.search(pattern, urlsplit(row[0]).path)) for row in database.execute("SELECT url FROM frontier WHERE source=?", (source["id"],)))
    summary["errors"] = [dict(row) for row in database.execute("SELECT url,event,detail FROM events WHERE event IN ('failed','blocked')")]
    summary["free_disk_bytes"] = shutil.disk_usage(out).free
    (out / "documents.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    database.close()
    return returncode or 0


if __name__ == "__main__":
    sys.exit(main())
