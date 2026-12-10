"""Ограниченный пилот Хабра по стратифицированным страницам двух хабов."""
import json
from pathlib import Path
import re
import yaml


def main():
    out = Path("artifacts/corpus/expanded-pilot").resolve()
    records = json.loads((out / "habr-discovery.json").read_text(encoding="utf-8"))
    by_hub = {}
    for hub in ("space", "astronomy"):
        urls = sorted({url for record in records if record["hub"] == hub for url in record.get("article_urls", [])},
                      key=lambda url: int(re.search(r"/articles/([0-9]+)/", url).group(1)))
        by_hub[hub] = urls
    chosen = {}
    for urls in by_hub.values():
        for index in range(min(50, len(urls))):
            url = urls[index * (len(urls) - 1) // 49]
            identity = re.search(r"/articles/([0-9]+)/", url).group(1)
            chosen.setdefault(identity, url)
    union = sorted(set(by_hub["space"] + by_hub["astronomy"]))
    for url in union:
        if len(chosen) >= 100:
            break
        chosen.setdefault(re.search(r"/articles/([0-9]+)/", url).group(1), url)
    config = {"db": {"driver": "sqlite", "path": str(out / "habr.sqlite")},
        "logic": {"mode": "crawl", "delay_seconds": 10, "request_timeout_seconds": 30, "max_documents": 100,
                  "max_requests": 150, "max_attempts": 1, "user_agent": "MAI-IR-StudentCrawler/1.0"},
        "sources": [{"id": "habr", "seeds": list(chosen.values()), "allowed_hosts": ["habr.com"],
                     "allowed_path_prefixes": ["/ru/articles/", "/ru/companies/"],
                     "document_pattern": '^/ru/(?:articles/[0-9]+/|companies/[^/]+/articles/[0-9]+/)$',
                     "follow_links": False, "encoding": "utf-8"}]}
    (out / "habr-pilot.yaml").write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    summary = {"selected_distinct_article_ids": len(chosen), "strata": {}, "urls": list(chosen.values())}
    for hub in by_hub:
        last = max((record for record in records if record["hub"] == hub and "article_count" in record), key=lambda record: record["page"])
        summary["strata"][hub] = {"pages_sampled": sum(record["hub"] == hub for record in records),
            "discovered_urls_lower_bound": len(by_hub[hub]), "last_page_observed": last["page"],
            "last_page_cards": last["article_count"], "pagination_capacity_estimate": (last["page"] - 1) * 20 + last["article_count"]}
    (out / "habr-selection.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "urls"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
