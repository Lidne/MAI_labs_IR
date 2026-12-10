"""Выбор воспроизводимого стратифицированного пилота из обнаруженной очереди."""
import argparse
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit
import yaml


def evenly_spaced(values, count):
    values = sorted(set(values), key=lambda value: value.encode("utf-8"))
    if len(values) <= count:
        return values
    return [values[index * (len(values) - 1) // (count - 1)] for index in range(count)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="artifacts/corpus/pilot/crawl.sqlite")
    parser.add_argument("--config", default="config/crawler.yaml")
    parser.add_argument("--out", default="artifacts/corpus/pilot-stratified")
    parser.add_argument("--per-source", type=int, default=120)
    args = parser.parse_args()
    if args.per_source < 2:
        parser.error("per-source должен быть >=2")
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    config = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    config["db"]["path"] = str(out / "crawl.sqlite")
    config["logic"].update({"max_requests": 450, "max_documents": args.per_source * len(config["sources"]), "max_attempts": 1})
    selection = {"method": "равномерные позиции отсортированных UTF-8 URL; NK отдельно articles/news; без экстраполяции на невидимые URL",
                 "per_source": args.per_source, "sources": {}}
    with sqlite3.connect("file:" + str(Path(args.db).resolve()) + "?mode=ro", uri=True) as database:
        for source in config["sources"]:
            candidates = [row[0] for row in database.execute("SELECT url FROM frontier WHERE source=?", (source["id"],))
                          if re.fullmatch(source["document_pattern"], urlsplit(row[0]).path)]
            if source["id"] == "in_space":
                candidates = [url for url in candidates if urlsplit(url).path.strip("/") not in
                              ("about", "contact", "contacts", "privacy", "privacy-policy", "terms", "advertising", "subscribe", "search")]
            if source["id"] == "novosti_kosmonavtiki":
                articles = [url for url in candidates if "/articles/" in url]
                news = [url for url in candidates if "/news/" in url]
                chosen = evenly_spaced(articles, args.per_source // 2) + evenly_spaced(news, args.per_source - args.per_source // 2)
                strata = {"articles_population": len(articles), "news_population": len(news)}
            else:
                chosen = evenly_spaced(candidates, args.per_source)
                strata = {}
            source["seeds"] = chosen
            source["follow_links"] = False
            selection["sources"][source["id"]] = {"discovered_document_candidates": len(candidates),
                "selected": len(chosen), "url_first": min(candidates) if candidates else None,
                "url_last": max(candidates) if candidates else None, "strata": strata, "urls": chosen}
    (out / "crawler-pilot.yaml").write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    (out / "selection.json").write_text(json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: {k: v for k, v in value.items() if k != "urls"} for key, value in selection["sources"].items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
