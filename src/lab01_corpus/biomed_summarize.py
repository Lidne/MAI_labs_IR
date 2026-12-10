"""Аудит HTML-пилота: длины после отбора, DOI, размеры, примеры для проверки."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sqlite3
import statistics
import time
import math

from biomed_extract import extract_biomed


def p90(values):
    return sorted(values)[math.ceil(0.9 * len(values)) - 1] if values else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="artifacts/corpus/biomed-pilot")
    args = parser.parse_args()
    out = Path(args.out)
    summary = {"created_at": time.time(), "full_corpus": False, "sources": {}, "free_disk_bytes": shutil.disk_usage(out).free}
    documents = []
    global_dois, global_hashes = set(), set()
    for source in ("mdpi", "frontiers"):
        path = out / (source + ".sqlite")
        if not path.exists():
            continue
        counts, accepted_lengths, raw_sizes, accepted_raw_sizes = [], [], [], []
        reasons, types, journals, years = Counter(), Counter(), Counter(), Counter()
        text_bytes = accepted = downloaded = http_bytes = accepted_text_bytes = doi_duplicates = body_duplicates = 0
        with sqlite3.connect("file:" + str(path.resolve()) + "?mode=ro", uri=True) as database:
            database.row_factory = sqlite3.Row
            database.execute("BEGIN")
            for row in database.execute("SELECT * FROM documents ORDER BY url"):
                downloaded += 1
                result = extract_biomed(row["raw_html"], source)
                reason = result.get("reason")
                raw_size = len(row["raw_html"].encode("utf-8"))
                raw_sizes.append(raw_size)
                http_bytes += row["raw_bytes_size"]
                types[result.get("article_type") or "unknown"] += 1
                journals[result.get("journal") or "unknown"] += 1
                if not reason:
                    counts.append(result["word_count"])
                    text_bytes += len(result["text"].encode("utf-8"))
                    if result["word_count"] < 2000:
                        reason = "too_short"
                    elif result["doi"] in global_dois:
                        reason = "duplicate_doi"
                        doi_duplicates += 1
                    elif result["text_sha256"] in global_hashes:
                        reason = "duplicate_content"
                        body_duplicates += 1
                    else:
                        accepted += 1
                        accepted_lengths.append(result["word_count"])
                        accepted_raw_sizes.append(raw_size)
                        accepted_text_bytes += len(result["text"].encode("utf-8"))
                        global_dois.add(result["doi"])
                        global_hashes.add(result["text_sha256"])
                if reason:
                    reasons[reason] += 1
                date = result.get("published_at_raw") or ""
                if len(date) >= 4 and date[:4].isdigit():
                    years[date[:4]] += 1
                documents.append({"url": row["url"], "source": source, "doi": result.get("doi"),
                    "title": result.get("title"), "journal": result.get("journal"), "article_type": result.get("article_type"),
                    "language": result.get("language"), "published_at_raw": result.get("published_at_raw"),
                    "word_count": result.get("word_count"), "raw_html_bytes": raw_size,
                    "text_bytes": len(result.get("text", "").encode("utf-8")),
                    "reason": reason, "sections": result.get("body_sections"), "topic_evidence": result.get("topic_evidence"),
                    "body_start": result.get("body", "")[:900], "body_end": result.get("body", "")[-900:],
                    "text_sha256": result.get("text_sha256")})
            frontier = dict(database.execute("SELECT status,count(*) FROM frontier GROUP BY status"))
            errors = [dict(row) for row in database.execute("SELECT url,status,attempts,last_error FROM frontier WHERE status IN ('failed','blocked')")]
        summary["sources"][source] = {"downloaded": downloaded, "extracted": len(counts), "accepted_unique": accepted,
            "body_word_definition": "ASCII letter sequences with internal hyphen/apostrophe: \\b[A-Za-z]+(?:[-'][A-Za-z]+)*\\b",
            "word_count_min": min(counts) if counts else None, "word_count_median": statistics.median(counts) if counts else None,
            "word_count_max": max(counts) if counts else None,
            "accepted_word_count_median": statistics.median(accepted_lengths) if accepted_lengths else None,
            "raw_html_bytes": sum(raw_sizes), "raw_html_mean_bytes": statistics.mean(raw_sizes) if raw_sizes else None,
            "raw_html_p90_bytes": p90(raw_sizes),
            "raw_html_max_bytes": max(raw_sizes) if raw_sizes else None, "http_body_bytes": http_bytes,
            "accepted_raw_html_bytes": sum(accepted_raw_sizes), "accepted_raw_html_mean_bytes": statistics.mean(accepted_raw_sizes) if accepted_raw_sizes else None,
            "accepted_raw_html_p90_bytes": p90(accepted_raw_sizes),
            "accepted_fraction": accepted / downloaded if downloaded else None,
            "text_bytes": text_bytes, "accepted_text_bytes": accepted_text_bytes, "rejections": dict(reasons),
            "duplicate_dois": doi_duplicates, "duplicate_bodies": body_duplicates, "article_types": dict(types),
            "journals": dict(journals), "publication_years": dict(sorted(years.items())), "frontier": frontier, "http_errors": errors}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "documents.json").write_text(json.dumps(documents, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
