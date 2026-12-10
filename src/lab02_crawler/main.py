"""Однопроцессный возобновляемый HTTP-робот. Аргумент: YAML-конфиг."""
import codecs
import email.utils
import fcntl
import hashlib
import json
from pathlib import Path
import re
import signal
import shutil
import sqlite3
import sys
import time
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode
import xml.etree.ElementTree as ET

import requests
import yaml
from bs4 import BeautifulSoup
from protego import Protego

from storage import connect


def normalize_url(value, base=None, tracking=()):
    parts = urlsplit(urljoin(base or "", value))
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise ValueError("URL должен быть HTTP/HTTPS без учётных данных")
    host = parts.hostname.lower()
    port = parts.port
    if ":" in host:
        host = "[" + host + "]"
    if port and not (parts.scheme.lower() == "http" and port == 80 or parts.scheme.lower() == "https" and port == 443):
        host += ":" + str(port)
    path_parts = []
    for part in (parts.path or "/").split("/"):
        if part == "..":
            if path_parts:
                path_parts.pop()
        elif part != ".":
            path_parts.append(part)
    path = "/".join(path_parts) or "/"
    if parts.path.endswith(("/.", "/..")) and not path.endswith("/"):
        path += "/"
    query = parts.query
    if tracking:
        query = urlencode([(key, val) for key, val in parse_qsl(query, keep_blank_values=True) if key not in tracking])
    return urlunsplit((parts.scheme.lower(), host, path, query, ""))


def load_config(path):
    with path.open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream)
    if not isinstance(config, dict) or not all(key in config for key in ("db", "logic", "sources")):
        raise ValueError("нужны секции db, logic, sources")
    db, logic, sources = config["db"], config["logic"], config["sources"]
    if not isinstance(db, dict) or db.get("driver") != "sqlite" or not isinstance(db.get("path"), str):
        raise ValueError("db: нужны driver sqlite и path")
    if not isinstance(logic, dict) or logic.get("mode", "crawl") not in ("crawl", "recheck"):
        raise ValueError("logic.mode: crawl или recheck")
    defaults = {"delay_seconds": 2.0, "recheck_after_seconds": 604800, "max_documents": 35000,
                "max_frontier_urls": 300000, "request_timeout_seconds": 30, "max_attempts": 3,
                "max_response_bytes": 8388608, "max_redirects": 5, "max_requests": 0, "min_free_disk_bytes": 0}
    for key, default in defaults.items():
        logic.setdefault(key, default)
        value = logic[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError("неверный числовой параметр " + key)
        if key not in ("delay_seconds", "recheck_after_seconds", "max_requests", "min_free_disk_bytes") and value <= 0:
            raise ValueError("параметр должен быть положительным: " + key)
        if key not in ("delay_seconds", "recheck_after_seconds", "request_timeout_seconds") and not isinstance(value, int):
            raise ValueError("параметр должен быть целым: " + key)
    logic.setdefault("user_agent", "MAI-IR-StudentCrawler/1.0")
    if not isinstance(logic["user_agent"], str) or not logic["user_agent"]:
        raise ValueError("нужен user_agent")
    if not isinstance(sources, list) or not sources:
        raise ValueError("нужны источники")
    ids = set()
    for source in sources:
        if not isinstance(source, dict) or not all(source.get(k) for k in ("id", "seeds", "allowed_hosts", "allowed_path_prefixes")):
            raise ValueError("источник: нужны id,seeds,allowed_hosts,allowed_path_prefixes")
        if not isinstance(source["id"], str):
            raise ValueError("id источника должен быть строкой")
        if source["id"] in ids:
            raise ValueError("повтор id источника")
        ids.add(source["id"])
        for key in ("seeds", "allowed_hosts", "allowed_path_prefixes"):
            if not isinstance(source[key], list) or not all(isinstance(v, str) and v for v in source[key]):
                raise ValueError("ожидался список строк " + key)
        if any(host.endswith(".invalid") for host in source["allowed_hosts"]):
            raise ValueError("источники .invalid не допускаются")
        if not isinstance(source.get("follow_links", True), bool):
            raise ValueError("follow_links должен быть boolean")
        for key in ("encoding", "document_pattern", "sitemap_pattern"):
            if key in source and not isinstance(source[key], str):
                raise ValueError(key + " должен быть строкой")
        for key in ("tracking_parameters", "crawl_path_patterns"):
            if key in source and (not isinstance(source[key], list) or not all(isinstance(value, str) for value in source[key])):
                raise ValueError(key + " должен быть списком строк")
        try:
            codecs.lookup(source.get("encoding", "utf-8"))
            for key in ("document_pattern", "sitemap_pattern"):
                if key in source:
                    re.compile(source[key])
            for pattern in source.get("crawl_path_patterns", []):
                re.compile(pattern)
        except (LookupError, re.error) as error:
            raise ValueError("неверная кодировка или шаблон источника: " + str(error)) from error
        for seed in source["seeds"]:
            normalize_url(seed)
    config["database_path"] = (path.parent / db["path"]).resolve()
    return config


class CrawlError(Exception):
    def __init__(self, message, retry=False, blocked=False, delay=0, pause_source=False):
        super().__init__(message)
        self.retry, self.blocked, self.delay = retry, blocked, delay
        self.pause_source = pause_source


class Crawler:
    keep_saved_documents = False

    def __init__(self, config, db):
        self.config, self.db = config, db
        self.logic = config["logic"]
        self.sources = {source["id"]: source for source in config["sources"]}
        self.session = requests.Session()
        self.session.headers["User-Agent"] = self.logic["user_agent"]
        self.next_allowed, self.robots = {}, {}
        self.stopping = False
        self.requests = 0
        self.source_cursor = 0
        self.frontier_count = self.db.execute("SELECT count(*) FROM frontier").fetchone()[0]

    def event(self, url, event, detail=""):
        now = time.time()
        self.db.execute("INSERT INTO events(timestamp,url,event,detail) VALUES(?,?,?,?)", (now, url, event, detail))
        print(json.dumps({"timestamp": now, "url": url, "event": event, "detail": detail}, ensure_ascii=False), flush=True)

    def allowed(self, url, source):
        parts = urlsplit(url)
        if re.search(r"\.(?:jpg|jpeg|png|gif|webp|svg|pdf|zip|gz|mp4|mp3|woff2?|css|js)(?:\.html)?$", parts.path, re.I):
            return False
        if parts.path.startswith(("/wp-admin/", "/wp-content/", "/tag/", "/author/", "/category/")):
            return False
        if parts.path.strip("/") in ("about", "contact", "contacts", "privacy", "privacy-policy", "terms", "advertising", "subscribe", "search"):
            return False
        if any(key in ("s", "url", "p") for key, _ in parse_qsl(parts.query)):
            return False
        patterns = source.get("crawl_path_patterns")
        if patterns and not any(re.fullmatch(pattern, parts.path) for pattern in patterns):
            return False
        return parts.hostname in source["allowed_hosts"] and any(parts.path.startswith(p) for p in source["allowed_path_prefixes"])

    def wait(self, origin, delay):
        remaining = self.next_allowed.get(origin, 0) - time.monotonic()
        while remaining > 0:
            if self.stopping:
                raise CrawlError("остановка", retry=True)
            time.sleep(min(remaining, 0.2))
            remaining = self.next_allowed.get(origin, 0) - time.monotonic()
        self.next_allowed[origin] = time.monotonic() + delay

    def raw_request(self, url, delay, headers=None):
        parts = urlsplit(url)
        origin = parts.scheme + "://" + parts.netloc
        self.wait(origin, delay)
        self.check_disk()
        self.requests += 1
        try:
            started = time.monotonic()
            response = self.session.get(url, headers=headers or {}, timeout=self.logic["request_timeout_seconds"],
                                        allow_redirects=False, stream=True)
            with response:
                body = bytearray()
                for chunk in response.iter_content(65536):
                    if self.stopping:
                        raise CrawlError("остановка", retry=True)
                    if time.monotonic() - started > self.logic["request_timeout_seconds"]:
                        raise CrawlError("response_deadline", retry=True)
                    body.extend(chunk)
                    if len(body) > self.logic["max_response_bytes"]:
                        raise CrawlError("response_too_large")
                return response.status_code, response.headers.copy(), bytes(body)
        except requests.RequestException as error:
            raise CrawlError("network: " + str(error), retry=True) from error

    def check_disk(self):
        minimum = self.logic["min_free_disk_bytes"]
        if minimum:
            available = shutil.disk_usage(self.config["database_path"].parent).free
            if available < minimum:
                raise OSError(f"Остановка по диску: свободно {available} байт, требуется минимум {minimum}; очередь сохранена")

    def policy(self, url):
        parts = urlsplit(url)
        origin = parts.scheme + "://" + parts.netloc
        if origin not in self.robots:
            status, headers, body = self.raw_request(origin + "/robots.txt", self.logic["delay_seconds"])
            if status == 404:
                parser = Protego.parse("")
            elif status == 200:
                parser = Protego.parse(body.decode("utf-8", "strict"))
            elif status in (401, 403):
                raise CrawlError("robots_denied", blocked=True, pause_source=True)
            else:
                raise CrawlError("robots_unavailable: " + str(status), retry=True)
            delay = max(self.logic["delay_seconds"], parser.crawl_delay(self.logic["user_agent"]) or 0)
            self.robots[origin] = (parser, delay)
            self.next_allowed[origin] = max(self.next_allowed.get(origin, 0), time.monotonic() + delay)
            self.event(url, "robots", json.dumps({"status": status, "delay": delay, "body": body.decode("utf-8", "replace")}))
            self.db.commit()
        return self.robots[origin]

    def fetch(self, url, source, validators):
        current = url
        for _ in range(self.logic["max_redirects"] + 1):
            if not self.allowed(current, source):
                raise CrawlError("redirect_outside_source", blocked=True)
            parser, delay = self.policy(current)
            if not parser.can_fetch(current, self.logic["user_agent"]):
                raise CrawlError("robots_disallow", blocked=True)
            status, headers, body = self.raw_request(current, delay, validators if current == url else {})
            if status in (301, 302, 303, 307, 308):
                if "Location" not in headers:
                    raise CrawlError("redirect_without_location")
                current = normalize_url(headers["Location"], current, source.get("tracking_parameters", []))
                continue
            if status == 429 or status >= 500:
                retry = headers.get("Retry-After", "0")
                try:
                    wait = float(retry)
                except ValueError:
                    try:
                        wait = max(0, email.utils.parsedate_to_datetime(retry).timestamp() - time.time())
                    except (ValueError, TypeError, OverflowError):
                        wait = 0
                raise CrawlError("http_" + str(status), retry=True, delay=wait)
            if status not in (200, 304):
                raise CrawlError("http_" + str(status), blocked=status in (401, 403), pause_source=status in (401, 403))
            return current, status, headers, body
        raise CrawlError("redirect_limit")

    def enqueue(self, url, source):
        try:
            normalized = normalize_url(url, tracking=source.get("tracking_parameters", []))
        except ValueError:
            return
        if not self.allowed(normalized, source):
            return
        if self.frontier_count >= self.logic["max_frontier_urls"]:
            return
        inserted = self.db.execute("INSERT OR IGNORE INTO frontier(url,source,status,discovered_at) VALUES(?,?,'queued',?)",
                                   (normalized, source["id"], int(time.time())))
        self.frontier_count += inserted.rowcount

    def document_saved(self, url, source, raw_html):
        """Hook called within the transaction that writes a new HTML version."""

    def document_limit_reached(self):
        return (self.logic.get("mode", "crawl") == "crawl" and
                self.db.execute("SELECT count(*) FROM documents").fetchone()[0] >= self.logic["max_documents"])

    def process(self, row):
        url, source = row["url"], self.sources[row["source"]]
        old = self.db.execute("SELECT * FROM documents WHERE url=?", (url,)).fetchone()
        validators = {}
        if old:
            if old["etag"]:
                validators["If-None-Match"] = old["etag"]
            if old["last_modified"]:
                validators["If-Modified-Since"] = old["last_modified"]
        final, status, headers, body = self.fetch(url, source, validators)
        now = int(time.time())
        if status == 304:
            if old is None:
                raise CrawlError("unexpected_304")
            with self.db:
                self.db.execute("UPDATE documents SET checked_at=?,http_status=304 WHERE url=?", (now, url))
                self.db.execute("UPDATE frontier SET status='done',last_error=NULL WHERE url=?", (url,))
                self.event(url, "unchanged_304")
            return
        content_type = headers.get("Content-Type", "").lower()
        is_xml = "xml" in content_type or urlsplit(final).path.endswith(".xml")
        if not is_xml and "text/html" not in content_type and "application/xhtml+xml" not in content_type:
            raise CrawlError("not_html")
        charset = re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type)
        meta = re.search(br"charset\s*=\s*[\"']?([\w-]+)", body[:8192], re.I)
        encoding = charset.group(1) if charset else meta.group(1).decode("ascii") if meta else source.get("encoding", "utf-8")
        try:
            codecs.lookup(encoding)
            raw_html = body.decode(encoding, "strict")
        except (LookupError, UnicodeError) as error:
            raise CrawlError("decode_error: " + str(error)) from error
        links = []
        if is_xml:
            try:
                root = ET.fromstring(raw_html)
                namespace = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
                if root.tag.endswith("sitemapindex"):
                    links = [node.text for node in root.findall("s:sitemap/s:loc", namespace)]
                    pattern = source.get("sitemap_pattern")
                    if pattern:
                        links = [link for link in links if re.search(pattern, link or "")]
                else:
                    links = [node.text for node in root.findall("s:url/s:loc", namespace)]
            except ET.ParseError as error:
                raise CrawlError("xml_parse_error: " + str(error)) from error
        else:
            soup = BeautifulSoup(raw_html, "html.parser")
            title = soup.title.get_text(" ", strip=True).lower() if soup.title else ""
            if title in ("just a moment...", "access denied", "verify you are human", "проверка вашего браузера"):
                raise CrawlError("access_challenge", blocked=True, pause_source=True)
            links = [node["href"] for node in soup.select("a[href]")] if source.get("follow_links", True) else []
        digest = hashlib.sha256(raw_html.encode("utf-8")).hexdigest()
        pattern = source.get("document_pattern")
        save_document = not is_xml and (not pattern or re.search(pattern, urlsplit(final).path))
        with self.db:
            if save_document:
                previous = self.db.execute("SELECT * FROM documents WHERE url=?", (final,)).fetchone()
                if previous and previous["content_sha256"] == digest:
                    self.db.execute("UPDATE documents SET checked_at=?,http_status=200,etag=?,last_modified=? WHERE url=?",
                                    (now, headers.get("ETag"), headers.get("Last-Modified"), final))
                    self.event(final, "unchanged_200")
                elif previous and self.keep_saved_documents:
                    self.event(final, "kept_saved_version")
                else:
                    self.db.execute("""INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET
                        raw_html=excluded.raw_html,source=excluded.source,crawled_at=excluded.crawled_at,
                        checked_at=excluded.checked_at,etag=excluded.etag,last_modified=excluded.last_modified,
                        content_sha256=excluded.content_sha256,http_status=excluded.http_status,
                        raw_bytes_size=excluded.raw_bytes_size,encoding=excluded.encoding""",
                                    (final, raw_html, source["id"], now, now, headers.get("ETag"), headers.get("Last-Modified"), digest, 200, len(body), encoding))
                    self.event(final, "changed" if previous else "saved", str(len(body)))
                    self.document_saved(final, source["id"], raw_html)
            for link in links:
                if link:
                    self.enqueue(urljoin(final, link), source)
            if final != url:
                self.db.execute("INSERT OR REPLACE INTO aliases VALUES(?,?)", (url, final))
                self.db.execute("INSERT OR IGNORE INTO frontier(url,source,status,discovered_at) VALUES(?,?,'done',?)",
                                (final, source["id"], now))
            self.db.execute("UPDATE frontier SET status='done',last_error=NULL WHERE url=?", (url,))

    def run(self):
        with self.db:
            self.db.execute("UPDATE frontier SET status='queued',attempts=max(attempts-1,0),next_attempt_at=0 WHERE status='in_progress'")
            if self.logic.get("mode", "crawl") == "recheck":
                threshold = int(time.time() - self.logic["recheck_after_seconds"])
                self.db.execute("""UPDATE frontier SET status='queued',attempts=0,next_attempt_at=0
                    WHERE url IN (SELECT url FROM documents WHERE checked_at<=?)""", (threshold,))
            else:
                for source in self.sources.values():
                    for seed in source["seeds"]:
                        self.enqueue(seed, source)
        while not self.stopping:
            if self.logic["max_requests"] and self.requests >= self.logic["max_requests"]:
                break
            if self.document_limit_reached():
                break
            row = None
            # Round robin prevents a large sitemap from starving another source.
            source_ids = list(self.sources)
            for step in range(len(source_ids)):
                index = (self.source_cursor + step) % len(source_ids)
                candidate = self.db.execute("SELECT * FROM frontier WHERE status='queued' AND source=? AND next_attempt_at<=? ORDER BY next_attempt_at,discovered_at,url LIMIT 1",
                                            (source_ids[index], time.time())).fetchone()
                if candidate is not None:
                    row = candidate
                    self.source_cursor = (index + 1) % len(source_ids)
                    break
            if row is None:
                next_row = self.db.execute("SELECT min(next_attempt_at) FROM frontier WHERE status='queued'").fetchone()[0]
                if next_row is None:
                    break
                time.sleep(min(max(next_row - time.time(), 0), 0.2))
                continue
            self.check_disk()
            with self.db:
                self.db.execute("UPDATE frontier SET status='in_progress',attempts=attempts+1 WHERE url=?", (row["url"],))
                self.event(row["url"], "in_progress")
            try:
                self.process(row)
            except OSError:
                with self.db:
                    self.db.execute("UPDATE frontier SET status='queued',attempts=?,next_attempt_at=0 WHERE url=?",
                                    (row["attempts"], row["url"]))
                raise
            except CrawlError as error:
                retry = self.stopping or error.retry and row["attempts"] + 1 < self.logic["max_attempts"]
                state = "queued" if retry else "blocked" if error.blocked else "failed"
                delay = max(error.delay, min(300, 2 ** (row["attempts"] + 1)))
                with self.db:
                    self.db.execute("UPDATE frontier SET status=?,next_attempt_at=?,last_error=? WHERE url=?",
                                    (state, time.time() + delay, str(error), row["url"]))
                    if self.stopping:
                        self.db.execute("UPDATE frontier SET attempts=?,next_attempt_at=0 WHERE url=?", (row["attempts"], row["url"]))
                    if error.pause_source:
                        self.db.execute("UPDATE frontier SET status='blocked',last_error=? WHERE source=? AND status='queued'",
                                        ("source_paused: " + str(error), row["source"]))
                        self.event(row["url"], "source_paused", str(error))
                    self.event(row["url"], state, str(error))
        self.session.close()


def main():
    if len(sys.argv) != 2:
        print("Использование: python src/lab02_crawler/main.py CONFIG.yaml", file=sys.stderr)
        return 2
    try:
        config = load_config(Path(sys.argv[1]).resolve())
        path = config["database_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with Path(str(path) + ".lock").open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print("БД уже обслуживает другой робот", file=sys.stderr)
                return 2
            if Path(str(path) + ".frozen.json").exists():
                print("БД заморожена снимком; запись и переобход запрещены", file=sys.stderr)
                return 2
            lock.seek(0)
            lock.truncate()
            import os
            lock.write(str(os.getpid()) + "\n")
            lock.flush()
            db = connect(path)
            try:
                crawler = Crawler(config, db)
                def stop(signum, frame):
                    crawler.stopping = True
                signal.signal(signal.SIGINT, stop)
                signal.signal(signal.SIGTERM, stop)
                crawler.run()
            finally:
                db.close()
        return 0
    except (ValueError, OSError, sqlite3.Error, yaml.YAMLError, UnicodeError) as error:
        print("Ошибка робота: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
