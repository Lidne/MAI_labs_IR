"""Аудит ограниченных дополнительных пилотов без сетевых запросов."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics

from expanded_extract import extract_expanded


def main():
    out = Path("artifacts/corpus/expanded-pilot")
    summary = {"scope": "Ограниченный пилот; не полный корпус", "sources": {}}
    documents = []
    for source in ("habr", "elementy"):
        path = out / (source + ".sqlite")
        if not path.exists():
            continue
        with sqlite3.connect("file:" + str(path.resolve()) + "?mode=ro", uri=True) as database:
            database.row_factory = sqlite3.Row
            database.execute("BEGIN")
            rows = database.execute("SELECT * FROM documents ORDER BY url")
            counts, reasons, hashes = [], Counter(), set()
            raw_bytes = http_bytes = text_bytes = accepted = duplicated = downloaded = 0
            for row in rows:
                downloaded += 1
                result = extract_expanded(row["raw_html"], source)
                reason = result.get("reason")
                if not reason:
                    counts.append(result["word_count"])
                    if result["word_count"] < 2000:
                        reason = "too_short"
                    elif result["text_sha256"] in hashes:
                        reason = "duplicate_content"
                        duplicated += 1
                    else:
                        accepted += 1
                        hashes.add(result["text_sha256"])
                if reason:
                    reasons[reason] += 1
                raw_bytes += len(row["raw_html"].encode("utf-8"))
                http_bytes += row["raw_bytes_size"]
                text_bytes += len(result.get("text", "").encode("utf-8"))
                documents.append({"url": row["url"], "source": source, "title": result.get("title"),
                    "body_words": result.get("word_count"), "published_at_raw": result.get("published_at_raw"),
                    "text_start": result.get("body", "")[:600], "text_end": result.get("body", "")[-600:],
                    "text_sha256": result.get("text_sha256"), "raw_sha256": row["content_sha256"],
                    "reason": reason, "automatic_length_candidate": reason is None})
            summary["sources"][source] = {"downloaded": downloaded, "extracted": len(counts),
                "length_candidates_unique": accepted, "manual_topic_review_complete": False,
                "median_words": statistics.median(counts) if counts else None,
                "mean_words": statistics.mean(counts) if counts else None,
                "length_bins": dict(Counter("<500" if n < 500 else "500-999" if n < 1000 else "1000-1999" if n < 2000 else ">=2000" for n in counts)),
                "rejections": dict(reasons), "raw_html_bytes": raw_bytes, "http_body_bytes": http_bytes,
                "text_bytes": text_bytes, "duplicate_long_bodies": duplicated,
                "frontier": dict(database.execute("SELECT status,count(*) FROM frontier GROUP BY status"))}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "documents.json").write_text(json.dumps(documents, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
