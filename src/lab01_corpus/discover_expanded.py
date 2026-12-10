"""Ограниченное read-only исследование новых источников с общей HTTP-политикой."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab02_crawler"))
from main import Crawler, CrawlError, load_config
from storage import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="artifacts/corpus/expanded-pilot")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sources = [
        {"id": "habr", "allowed_hosts": ["habr.com"], "allowed_path_prefixes": ["/ru/"],
         "seeds": ["https://habr.com/ru/hubs/space/articles/", "https://habr.com/ru/hubs/astronomy/articles/"]},
        {"id": "elementy", "allowed_hosts": ["elementy.ru"], "allowed_path_prefixes": ["/"],
         "seeds": ["https://elementy.ru/novosti_nauki?theme=21095", "https://elementy.ru/nauchno-populyarnaya_biblioteka"]}
    ]
    config = {"db": {"driver": "sqlite", "path": str(out / "discovery.sqlite")},
              "logic": {"mode": "crawl", "delay_seconds": 2, "request_timeout_seconds": 25, "max_attempts": 1},
              "sources": sources}
    path = out / "discovery.yaml"
    path.write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf-8")
    crawler = Crawler(load_config(path), connect(out / "discovery.sqlite"))
    records = []
    for source in sources:
        for url in source["seeds"]:
            stamp = int(time.time())
            try:
                final, status, headers, body = crawler.fetch(url, source, {})
                digest = hashlib.sha256(body).hexdigest()
                filename = source["id"] + "-" + digest[:12] + ".html"
                (out / filename).write_bytes(body)
                html = body.decode("utf-8", "strict")
                soup = BeautifulSoup(html, "html.parser")
                links = sorted({urljoin(final, tag["href"]) for tag in soup.select("a[href]")})
                if source["id"] == "habr":
                    docs = [link for link in links if re.fullmatch(r"https://habr\.com/ru/(?:articles/[0-9]+/|companies/[^/]+/articles/[0-9]+/)", link)]
                    pagination = [link for link in links if "/hubs/" in link and re.search(r"/page[0-9]+/", link)]
                else:
                    docs = [link for link in links if re.search(r"/(novosti_nauki|nauchno-populyarnaya_biblioteka)/[0-9]+/", link)]
                    pagination = [link for link in links if re.search(r"[?&]page=|[?&]dis=|/page/", link)]
                record = {"source": source["id"], "url": url, "final_url": final, "timestamp": stamp,
                          "status": status, "sha256": digest, "file": filename, "bytes": len(body),
                          "title": soup.title.get_text(" ", strip=True) if soup.title else None,
                          "document_urls": docs, "pagination_urls": pagination,
                          "all_internal_links": [link for link in links if source["allowed_hosts"][0] in link]}
            except (CrawlError, UnicodeError) as error:
                record = {"source": source["id"], "url": url, "timestamp": stamp, "error": str(error)}
            records.append(record)
            (out / "discovery.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({key: value for key, value in record.items() if key != "all_internal_links"}, ensure_ascii=False), flush=True)
    crawler.session.close()
    crawler.store.close()


if __name__ == "__main__":
    main()
