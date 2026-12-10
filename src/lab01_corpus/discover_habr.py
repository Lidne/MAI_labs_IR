"""Стратификация хабов по наблюдаемым страницам без перебора ID статей."""
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab02_crawler"))
from main import Crawler, CrawlError, load_config
from storage import connect


def main():
    out = Path("artifacts/corpus/expanded-pilot").resolve()
    initial = json.loads((out / "discovery.json").read_text(encoding="utf-8"))
    source = {"id": "habr", "allowed_hosts": ["habr.com"], "allowed_path_prefixes": ["/ru/"],
              "seeds": ["https://habr.com/ru/hubs/space/articles/"]}
    config = {"db": {"driver": "sqlite", "path": str(out / "habr-discovery.sqlite")},
              "logic": {"mode": "crawl", "delay_seconds": 10, "max_attempts": 1, "request_timeout_seconds": 30}, "sources": [source]}
    config_path = out / "habr-discovery.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    crawler = Crawler(load_config(config_path), connect(out / "habr-discovery.sqlite"))
    records = []
    for hub in ("space", "astronomy"):
        first = next(record for record in initial if record["source"] == "habr" and f"/hubs/{hub}/" in record["url"])
        last_page = max(int(match.group(1)) for link in first["pagination_urls"] if (match := re.search(r"/page([0-9]+)/", link)))
        pages = sorted({1 + index * (last_page - 1) // 10 for index in range(11)})
        for page in pages:
            url = f"https://habr.com/ru/hubs/{hub}/articles/" + (f"page{page}/" if page > 1 else "")
            try:
                if page == 1:
                    body = (out / first["file"]).read_bytes()
                    filename = first["file"]
                else:
                    _, _, _, body = crawler.fetch(url, source, {})
                    filename = "habr-list-" + hashlib.sha256(body).hexdigest()[:12] + ".html"
                    (out / filename).write_bytes(body)
                soup = BeautifulSoup(body.decode("utf-8", "strict"), "html.parser")
                articles = sorted({urljoin(url, link["href"]) for link in soup.select("a.tm-title__link[href]")
                                   if re.search(r"/articles/[0-9]+/$", link["href"])})
                record = {"hub": hub, "page": page, "last_page_observed": last_page, "url": url,
                          "timestamp": int(time.time()), "file": filename, "sha256": hashlib.sha256(body).hexdigest(),
                          "article_urls": articles, "article_count": len(articles)}
            except (CrawlError, UnicodeError) as error:
                record = {"hub": hub, "page": page, "url": url, "error": str(error)}
            records.append(record)
            (out / "habr-discovery.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({key: value for key, value in record.items() if key != "article_urls"}, ensure_ascii=False), flush=True)
    crawler.session.close()
    crawler.store.close()


if __name__ == "__main__":
    main()
