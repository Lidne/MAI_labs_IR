"""Разрешённое обнаружение HTML статей MDPI/Frontiers через Sitemap namespace."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

import yaml
from pymongo.errors import PyMongoError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lab02_crawler"))
from main import Crawler, CrawlError, load_config
from storage import open_store

NAMESPACE = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
FRONTIERS_FAMILIES = ("fimmu", "fmicb", "fcell", "fphys", "fnins", "fmed", "fonc", "fgene", "fcimb", "fnut")
MDPI_PATH = re.compile(r"^/1422-0067/[0-9]+/[0-9]+/[0-9]+/?$")
FRONTIERS_PATH = re.compile(r"^/journals/[^/]+/articles/10\.3389/(" + "|".join(FRONTIERS_FAMILIES) + r")\.[0-9]{4}\.[0-9]+/full$")
PROBES = {
    "mdpi": ["https://www.mdpi.com/1422-0067/19/11/3292", "https://www.mdpi.com/1422-0067/21/1/1"],
    "frontiers": ["https://www.frontiersin.org/journals/neuroscience/articles/10.3389/fnins.2010.00058/full",
                  "https://www.frontiersin.org/journals/immunology/articles/10.3389/fimmu.2018.00366/full"]}


def article_url(value, source):
    parts = urlsplit(value)
    host = "www.mdpi.com" if source == "mdpi" else "www.frontiersin.org"
    pattern = MDPI_PATH if source == "mdpi" else FRONTIERS_PATH
    return parts.scheme == "https" and parts.netloc == host and not parts.query and not parts.fragment and bool(pattern.fullmatch(parts.path))


def sitemap_locations(body, index=False):
    root = ET.fromstring(body)
    expected = "sitemapindex" if index else "urlset"
    if root.tag != "{" + NAMESPACE["s"] + "}" + expected:
        raise ValueError("неподдерживаемый Sitemap root/namespace")
    return [node.text.strip() for node in root.findall("s:sitemap/s:loc" if index else "s:url/s:loc", NAMESPACE) if node.text]


def source_config(source, out):
    if source == "mdpi":
        return {"id": source, "seeds": ["https://www.mdpi.com/sitemap.xml"], "allowed_hosts": ["www.mdpi.com"],
                "allowed_path_prefixes": ["/sitemap", "/1422-0067/"], "follow_links": False, "encoding": "utf-8"}
    return {"id": source, "seeds": ["https://www.frontiersin.org/articles/sitemap-index.xml"], "allowed_hosts": ["www.frontiersin.org"],
            "allowed_path_prefixes": ["/articles/", "/journals/"], "follow_links": False, "encoding": "utf-8"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("mdpi", "frontiers"), required=True)
    parser.add_argument("--stage", choices=("probe", "discover"), default="probe")
    parser.add_argument("--out", default="artifacts/corpus/biomed-pilot")
    parser.add_argument("--max-sitemap-mib", type=int, default=8, help="предел только XML-карт; HTML остаётся8MiB")
    parser.add_argument("--mongo-db", help="отдельная база MongoDB для событий обнаружения")
    args = parser.parse_args()
    if not 1 <= args.max_sitemap_mib <= 64:
        parser.error("max-sitemap-mib должен быть в пределах1–64MiB")
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    source = source_config(args.source, out)
    config_path = out / (args.source + "-discovery.yaml")
    storage = ({"driver": "mongo", "database": args.mongo_db} if args.mongo_db else
               {"driver": "sqlite", "path": str(out / (args.source + "-discovery.sqlite"))})
    config_path.write_text(yaml.safe_dump({"db": storage,
        "logic": {"mode": "crawl", "delay_seconds": 2.5, "request_timeout_seconds": 45, "max_attempts": 1,
                  "max_response_bytes": args.max_sitemap_mib * 1048576 if args.stage == "discover" else 8388608,
                  "user_agent": "MAI-IR-StudentCrawler/1.0"}, "sources": [source]}), encoding="utf-8")
    config = load_config(config_path)
    crawler = Crawler(config, open_store(config))
    ledger_path = out / (args.source + "-discovery.json")
    records = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
    previous = {record["url"]: record for record in records}
    state_path = out / (args.source + "-discovery-state.json")
    if state_path.exists():
        state = json.loads(state_path.read_text())
        if state.get("paused"):
            raise ValueError("источник был остановлен после отказа: " + state.get("reason", ""))
        remaining = state.get("last_response_at", 0) + 3 - time.time()
        if remaining > 0:
            time.sleep(remaining)

    def fetch(url):
        cached = previous.get(url)
        if cached and cached.get("status") == 200:
            path = out / cached["file"]
            body = path.read_bytes()
            if hashlib.sha256(body).hexdigest() != cached["sha256"]:
                raise ValueError("повреждён сохранённый HTTP-ответ: " + str(path))
            return body
        try:
            final, status, headers, body = crawler.fetch(url, source, {})
            digest = hashlib.sha256(body).hexdigest()
            filename = args.source + "-" + digest[:16] + (".xml" if urlsplit(final).path.endswith(".xml") else ".html")
            (out / filename).write_bytes(body)
            record = {"url": url, "final_url": final, "status": status, "content_type": headers.get("Content-Type"),
                      "bytes": len(body), "sha256": digest, "file": filename, "response_at": time.time()}
            records.append(record)
            previous[url] = record
            ledger_path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            state_path.write_text(json.dumps({"last_response_at": time.time(), "paused": False}) + "\n")
            print(json.dumps(record), flush=True)
            return body
        except CrawlError as error:
            records.append({"url": url, "error": str(error), "timestamp": time.time(), "pause_source": error.pause_source})
            ledger_path.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            state_path.write_text(json.dumps({"last_response_at": time.time(), "paused": error.pause_source,
                                             "reason": str(error)}) + "\n")
            raise

    try:
        if args.stage == "probe":
            for url in PROBES[args.source]:
                fetch(url)
        else:
            index = fetch(source["seeds"][0])
            maps = sitemap_locations(index, index=True)
            if args.source == "mdpi":
                maps = [url for url in maps if re.fullmatch(r"https://www\.mdpi\.com/sitemap/sitemap\.ijms(?:_[0-9]+)?\.xml", url)]
            else:
                maps = [url for url in maps if re.fullmatch(r"https://www\.frontiersin\.org/articles/articles-sitemap_[0-9]+\.xml", url)]
                maps = sorted(maps, key=lambda url: int(re.search(r"_([0-9]+)\.xml$", url).group(1)))[:2]
            if not maps:
                raise ValueError("проверенные карты не обнаружены в текущем индексе")
            candidates = set()
            statistics = []
            for url in maps:
                locations = sitemap_locations(fetch(url))
                accepted = {value for value in locations if article_url(value, args.source)}
                candidates.update(accepted)
                statistics.append({"sitemap": url, "url_loc_entries": len(locations), "article_url_candidates": len(accepted)})
            ordered = sorted(candidates)
            (out / (args.source + "-candidates.json")).write_text(json.dumps({"source": args.source, "sitemaps": statistics,
                "unique_candidate_count": len(ordered), "scope": "MDPI: перечисленные IJMS maps; Frontiers: первые две реально обнаруженные карты, нижняя граница всего архива",
                "urls": ordered}, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"source": args.source, "unique_candidate_count": len(ordered), "sitemaps": statistics}), flush=True)
        return 0
    except (CrawlError, ValueError, ET.ParseError) as error:
        print("Обнаружение остановлено: " + str(error), file=sys.stderr)
        return 2
    finally:
        crawler.session.close()
        crawler.store.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, PyMongoError) as error:
        print("Ошибка обнаружения: " + str(error), file=sys.stderr)
        sys.exit(2)
