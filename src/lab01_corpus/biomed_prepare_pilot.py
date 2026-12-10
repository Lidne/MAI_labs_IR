"""Детерминированная выборка реальных sitemap URL для ограниченного пилота."""
import argparse
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
import yaml

from biomed_discover import article_url, FRONTIERS_FAMILIES


def evenly_spaced(values, count):
    if len(values) <= count:
        return values
    return [values[index * (len(values) - 1) // (count - 1)] for index in range(count)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("mdpi", "frontiers"), required=True)
    parser.add_argument("--count", type=int, default=120)
    parser.add_argument("--out", default="artifacts/corpus/biomed-pilot")
    parser.add_argument("--mongo-db", help="база MongoDB для нового пилота")
    args = parser.parse_args()
    if not 100 <= args.count <= 200:
        parser.error("пилот допускает100–200 статей источника")
    out = Path(args.out).resolve()
    ledger = json.loads((out / (args.source + "-candidates.json")).read_text())
    urls = [url for url in ledger["urls"] if article_url(url, args.source)]
    strata = {}
    if args.source == "mdpi":
        ordered = sorted(urls, key=lambda url: tuple(int(part) for part in urlsplit(url).path.split("/")[2:] if part))
        chosen = evenly_spaced(ordered, args.count)
        strata = {"method": "равномерные позиции по(volume,issue,article), весь перечисленный IJMS-пул", "population": len(ordered)}
        hosts, prefixes = ["www.mdpi.com"], ["/1422-0067/"]
        pattern = r"^/1422-0067/[0-9]+/[0-9]+/[0-9]+/?$"
    else:
        chosen = []
        for index, family in enumerate(FRONTIERS_FAMILIES):
            family_urls = sorted((url for url in urls if "/" + family + "." in url),
                                 key=lambda url: tuple(int(part) for part in re.search(r"\.([0-9]{4})\.([0-9]+)/full$", url).groups()))
            count = args.count // len(FRONTIERS_FAMILIES) + (index < args.count % len(FRONTIERS_FAMILIES))
            sample = evenly_spaced(family_urls, count)
            chosen.extend(sample)
            strata[family] = {"population": len(family_urls), "selected": len(sample)}
        hosts, prefixes = ["www.frontiersin.org"], ["/journals/"]
        pattern = r"^/journals/[^/]+/articles/10\.3389/(?:" + "|".join(FRONTIERS_FAMILIES) + r")\.[0-9]{4}\.[0-9]+/full$"
    source = {"id": args.source, "seeds": chosen, "allowed_hosts": hosts, "allowed_path_prefixes": prefixes,
              "document_pattern": pattern, "follow_links": False, "encoding": "utf-8"}
    storage = ({"driver": "mongo", "database": args.mongo_db} if args.mongo_db else
               {"driver": "sqlite", "path": os.path.relpath(out / (args.source + ".sqlite"), Path("config").resolve())})
    config = {"db": storage,
              "logic": {"mode": "crawl", "delay_seconds": 2.5, "request_timeout_seconds": 45, "max_documents": args.count,
                        "max_frontier_urls": 1000, "max_requests": args.count * 3 + 10, "max_attempts": 2,
                        "max_response_bytes": 8388608, "user_agent": "MAI-IR-StudentCrawler/1.0"}, "sources": [source]}
    config_path = (out / ("crawler-" + args.source + "-mongo.yaml") if args.mongo_db else
                   Path("config") / ("crawler-biomed-pilot-" + args.source + ".yaml"))
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    (out / (args.source + "-selection.json")).write_text(json.dumps({"source": args.source, "selected": len(chosen),
        "strata": strata, "urls": chosen}, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"source": args.source, "selected": len(chosen), "config": str(config_path), "strata": strata}, indent=2))


if __name__ == "__main__":
    main()
