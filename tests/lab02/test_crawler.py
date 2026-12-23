"""Сценарные CLI-проверки робота на локальном управляемом HTTP."""
import http.server
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "src/lab02_crawler/main.py"


class Handler(http.server.BaseHTTPRequestHandler):
    calls = []
    version = 1
    slow = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.__class__.calls.append((self.path, time.monotonic()))
        if self.path == "/robots.txt":
            body = b"User-agent: OtherBot\nDisallow: /\nUser-agent: *\nDisallow: /blocked\nAllow: /blocked/allowed\nDisallow: /secret/*?token=\nDisallow: /private/*.html$\nAllow: /private/public.html\n"
            content = "text/plain"
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/blocked")
            self.end_headers()
            return
        elif self.path == "/outside":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/blocked")
            self.end_headers()
            return
        elif self.path in ("/error500", "/missing"):
            self.send_response(500 if self.path == "/error500" else 404)
            self.end_headers()
            return
        elif self.path == "/denied":
            self.send_response(403)
            self.end_headers()
            return
        elif self.path == "/badutf8":
            body, content = b"\xff", "text/html; charset=utf-8"
        elif self.path == "/oversize":
            body, content = b"x" * 5000, "text/html"
        elif self.path == "/binary":
            body, content = b"binary", "application/octet-stream"
        else:
            if self.__class__.slow:
                time.sleep(0.8)
            etag = '"v%d"' % self.__class__.version
            if self.path == "/etag" and self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.end_headers()
                return
            body = ('<h1>Заголовок</h1><article>Космический аппарат версия %d</article>' % self.__class__.version).encode()
            if self.path == "/":
                body += b'<a href="/etag#x">a</a><a href="/same">s</a><a href="/blocked">b</a><a href="/redirect">r</a>'
            content = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content)
        if self.path == "/etag":
            self.send_header("ETag", '"v%d"' % self.__class__.version)
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass


class CrawlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        Handler.calls, Handler.version, Handler.slow = [], 1, False
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.config = {"db": {"driver": "sqlite", "path": "crawl.sqlite"},
            "logic": {"mode": "crawl", "delay_seconds": 0.02, "max_documents": 100,
                      "request_timeout_seconds": 2, "max_attempts": 2, "recheck_after_seconds": 0},
            "sources": [{"id": "fixture-a", "seeds": [f"http://127.0.0.1:{self.server.server_port}/"],
                         "allowed_hosts": ["127.0.0.1"], "allowed_path_prefixes": ["/"]}]}
        self.write_config()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.temp.cleanup()

    def write_config(self):
        (self.path / "config.yaml").write_text(yaml.safe_dump(self.config), encoding="utf-8")

    def run_cli(self):
        run = subprocess.run([sys.executable, str(CLI), str(self.path / "config.yaml")], capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        return run

    def rows(self):
        with sqlite3.connect(self.path / "crawl.sqlite") as db:
            return db.execute("SELECT url,raw_html,crawled_at,checked_at,content_sha256 FROM documents ORDER BY url").fetchall()

    def test_restart_recheck_robots_and_export(self):
        self.run_cli()
        initial = self.rows()
        self.assertEqual(len(initial), 3)
        self.assertNotIn("/blocked", [path for path, _ in Handler.calls])
        times = [timestamp for _, timestamp in Handler.calls]
        self.assertTrue(all(b - a >= 0.018 for a, b in zip(times, times[1:])))
        request_count = len(Handler.calls)
        self.run_cli()
        self.assertEqual(len(Handler.calls), request_count)
        self.assertEqual(self.rows(), initial)
        time.sleep(1.05)
        self.config["logic"]["mode"] = "recheck"
        self.write_config()
        self.run_cli()
        unchanged = self.rows()
        self.assertEqual([row[2] for row in initial], [row[2] for row in unchanged])
        self.assertTrue(all(row[3] > old[3] for row, old in zip(unchanged, initial)))
        Handler.version = 2
        time.sleep(1.05)
        self.run_cli()
        changed = self.rows()
        self.assertTrue(all(row[4] != old[4] for row, old in zip(changed, initial)))
        # All three bodies are duplicates; the exporter must keep just one.
        export = ROOT / "src/lab01_corpus/export.py"
        for name in ("S1", "S2"):
            run = subprocess.run([sys.executable, str(export), "--db", str(self.path / "crawl.sqlite"),
                "--out", str(self.path / name), "--min-words", "0"], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual((self.path / "S1/corpus.bin").read_bytes(), (self.path / "S2/corpus.bin").read_bytes())
        manifest = json.loads((self.path / "S1/manifest.json").read_text())
        self.assertEqual(manifest["document_count"], 1)
        self.assertEqual(manifest["rejections"], {"duplicate_content": 2})
        self.assertFalse(manifest["full_corpus"])
        immutable = subprocess.run([sys.executable, str(export), "--db", str(self.path / "crawl.sqlite"),
            "--out", str(self.path / "S1"), "--min-words", "0"], capture_output=True)
        self.assertEqual(immutable.returncode, 2)
        restored = subprocess.run([sys.executable, str(export), "--db", str(self.path / "S1/source.sqlite"),
            "--out", str(self.path / "restored"), "--min-words", "0", "--exclusions", str(self.path / "S1/exclusions.json")], capture_output=True)
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual((self.path / "S1/corpus.bin").read_bytes(), (self.path / "restored/corpus.bin").read_bytes())
        full = subprocess.run([sys.executable, str(export), "--db", str(self.path / "crawl.sqlite"),
            "--out", str(self.path / "full"), "--min-words", "0", "--require-full"], capture_output=True)
        self.assertEqual(full.returncode, 2)
        self.assertFalse((self.path / "full").exists())
        isolated = self.path / "isolated"
        code_dir = isolated / "src/lab01_corpus"
        code_dir.mkdir(parents=True)
        for filename in ("export.py", "extract.py", "expanded_extract.py"):
            shutil.copy2(ROOT / "src/lab01_corpus" / filename, code_dir / filename)
        (isolated / "config").mkdir()
        policy_path = isolated / "config/sources-exclusions.json"
        excluded_url = initial[0][0]
        policy_bytes = json.dumps({"version": 1, "urls": {excluded_url: {"reason": "fixture_rejected", "note": "независимая ручная фикстура"}}}, ensure_ascii=False).encode()
        policy_path.write_bytes(policy_bytes)
        filtered_path = self.path / "filtered"
        filtered = subprocess.run([sys.executable, str(code_dir / "export.py"), "--db", str(self.path / "crawl.sqlite"),
            "--out", str(filtered_path), "--min-words", "0"], capture_output=True)
        self.assertEqual(filtered.returncode, 0, filtered.stderr)
        filtered_manifest = json.loads((filtered_path / "manifest.json").read_text())
        self.assertEqual(filtered_manifest["rejections"]["fixture_rejected"], 1)
        self.assertEqual((filtered_path / "exclusions.json").read_bytes(), policy_bytes)
        self.assertEqual(filtered_manifest["sha256"]["exclusions.json"], hashlib.sha256(policy_bytes).hexdigest())
        exported_urls = [json.loads(line)["url"] for line in (filtered_path / "documents.jsonl").read_text().splitlines()]
        self.assertNotIn(excluded_url, exported_urls)
        self.assertNotEqual((filtered_path / "corpus.bin").read_bytes(), (self.path / "S1/corpus.bin").read_bytes())
        # Change only the isolated repository policy, never the shared checkout.
        policy_path.write_text('{"version":1,"urls":{}}', encoding="utf-8")
        rebuilt_path = self.path / "filtered-restored"
        rebuilt = subprocess.run([sys.executable, str(code_dir / "export.py"), "--db", str(filtered_path / "source.sqlite"),
            "--out", str(rebuilt_path), "--min-words", "0", "--exclusions", str(filtered_path / "exclusions.json")], capture_output=True)
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr)
        self.assertEqual((filtered_path / "corpus.bin").read_bytes(), (rebuilt_path / "corpus.bin").read_bytes())
        self.assertEqual(filtered_manifest["snapshot_sha256"], json.loads((rebuilt_path / "manifest.json").read_text())["snapshot_sha256"])

    def test_kill_resume_and_singleton(self):
        Handler.slow = True
        command = [sys.executable, str(CLI), str(self.path / "config.yaml")]
        with (self.path / "robot.log").open("w") as log:
            process = subprocess.Popen(command, stdout=log, stderr=log)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    with sqlite3.connect(self.path / "crawl.sqlite") as db:
                        active = db.execute("SELECT count(*) FROM frontier WHERE status='in_progress'").fetchone()[0]
                    if active:
                        break
                except sqlite3.OperationalError:
                    pass
                time.sleep(0.03)
            else:
                process.kill()
                self.fail("робот не перешёл в in_progress")
            second = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(second.returncode, 2)
            process.kill()
            process.wait(timeout=5)
        Handler.slow = False
        self.run_cli()
        self.assertEqual(len(self.rows()), 3)
        with sqlite3.connect(self.path / "crawl.sqlite") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM frontier WHERE status='in_progress'").fetchone()[0], 0)

    def test_bad_arguments_and_config(self):
        run = subprocess.run([sys.executable, str(CLI)], capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.config["logic"]["max_documents"] = True
        self.write_config()
        run = subprocess.run([sys.executable, str(CLI), str(self.path / "config.yaml")], capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertFalse((self.path / "crawl.sqlite").exists())

    def test_partial_freeze_marker_blocks_writers_without_database_changes(self):
        self.run_cli()
        database = self.path / "crawl.sqlite"
        before = database.read_bytes()
        Path(str(database) + ".frozen.json").write_text("{", encoding="utf-8")
        direct = subprocess.run([sys.executable, str(CLI), str(self.path / "config.yaml")], capture_output=True)
        self.assertEqual(direct.returncode, 2)
        manager = [sys.executable, str(ROOT / "src/lab02_crawler/manage.py")]
        managed = subprocess.run(manager + ["start", str(self.path / "config.yaml")], capture_output=True)
        self.assertEqual(managed.returncode, 2)
        state = subprocess.run(manager + ["status", str(self.path / "config.yaml")], capture_output=True, text=True)
        self.assertEqual(state.returncode, 0, state.stderr)
        self.assertTrue(json.loads(state.stdout)["frozen"])
        self.assertEqual(database.read_bytes(), before)
        self.config["db"]["path"] = "never-created.sqlite"
        self.write_config()
        Path(str(self.path / "never-created.sqlite") + ".frozen.json").write_text("", encoding="utf-8")
        rejected = subprocess.run([sys.executable, str(CLI), str(self.path / "config.yaml")], capture_output=True)
        self.assertEqual(rejected.returncode, 2)
        self.assertFalse((self.path / "never-created.sqlite").exists())

    def test_disk_floor_stops_before_http_and_preserves_queued_tasks(self):
        self.config["logic"]["min_free_disk_bytes"] = 10 ** 18
        self.write_config()
        run = subprocess.run([sys.executable, str(CLI), str(self.path / "config.yaml")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("Остановка по диску", run.stderr)
        self.assertEqual(Handler.calls, [])
        with sqlite3.connect(self.path / "crawl.sqlite") as database:
            self.assertEqual(database.execute("SELECT status,attempts FROM frontier").fetchall(), [("queued", 0)])
            self.assertEqual(database.execute("SELECT count(*) FROM documents").fetchone()[0], 0)

    def test_http_failures_and_redirect_scope(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        self.config["sources"][0]["seeds"] = [base + path for path in ("/error500", "/missing", "/badutf8", "/oversize", "/binary", "/outside")]
        self.config["logic"]["max_response_bytes"] = 1000
        self.write_config()
        self.run_cli()
        self.assertEqual(self.rows(), [])
        with sqlite3.connect(self.path / "crawl.sqlite") as db:
            rows = db.execute("SELECT url,status,attempts,last_error FROM frontier").fetchall()
        states = {url.rsplit("/", 1)[1]: (state, attempts, error) for url, state, attempts, error in rows}
        self.assertEqual(states["error500"][:2], ("failed", 2))
        self.assertEqual(states["missing"][:2], ("failed", 1))
        self.assertEqual(states["outside"][0], "blocked")
        self.assertIn("decode_error", states["badutf8"][2])
        self.assertEqual(states["oversize"][2], "response_too_large")
        self.assertEqual(states["binary"][2], "not_html")

    def test_robots_wildcards_longest_allow_and_end_anchor(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        allowed = ["/blocked/allowed", "/private/public.html", "/private/a.html/extra"]
        blocked = ["/secret/name?token=hidden", "/private/a.html"]
        self.config["sources"][0]["seeds"] = [base + path for path in allowed + blocked]
        self.write_config()
        self.run_cli()
        requested = [path for path, _ in Handler.calls]
        for path in allowed:
            self.assertIn(path, requested)
        for path in blocked:
            self.assertNotIn(path, requested)
        self.assertEqual(len(self.rows()), 3)

    def test_access_denial_pauses_source(self):
        base = f"http://127.0.0.1:{self.server.server_port}"
        self.config["sources"][0]["seeds"] = [base + "/denied", base + "/must-not-fetch"]
        self.write_config()
        self.run_cli()
        self.assertIn("/denied", [path for path, _ in Handler.calls])
        self.assertNotIn("/must-not-fetch", [path for path, _ in Handler.calls])
        with sqlite3.connect(self.path / "crawl.sqlite") as database:
            self.assertEqual(database.execute("SELECT count(*) FROM frontier WHERE status='blocked'").fetchone()[0], 2)

    def test_legacy_extraction_boundaries(self):
        sys.path.insert(0, str(ROOT / "src/lab01_corpus"))
        from extract import extract
        raw = '<div id="content"><nav>МЕНЮ</nav><font size="+1"><b>Название</b><small>Автор</small></font><p>Тело &amp; статья.</p><table class="cleardiv"><tr><td>МЕТКИ</td></tr></table><div class="rating">РЕЙТИНГ</div></div>'
        result = extract(raw, "astronet")
        self.assertEqual(result["title"], "Название")
        self.assertEqual(result["body"], "Тело & статья.")
        self.assertEqual(extract(raw.replace('class="cleardiv"', '' ).replace('class="rating"', ''), "astronet"), {"reason": "parse_failed"})

    def test_detached_management(self):
        Handler.slow = True
        manager = ROOT / "src/lab02_crawler/manage.py"
        command = [sys.executable, str(manager)]
        started = subprocess.run(command + ["start", str(self.path / "config.yaml")], capture_output=True, text=True, timeout=5)
        self.assertEqual(started.returncode, 0, started.stderr)
        state = json.loads(started.stdout)
        self.assertTrue(state["running"])
        self.assertEqual(os.getsid(state["pid"]), state["pid"])
        try:
            checked = subprocess.run(command + ["status", str(self.path / "config.yaml")], capture_output=True, text=True, timeout=5)
            self.assertTrue(json.loads(checked.stdout)["running"])
            stopped = subprocess.run(command + ["stop", str(self.path / "config.yaml")], capture_output=True, text=True, timeout=5)
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                checked = subprocess.run(command + ["status", str(self.path / "config.yaml")], capture_output=True, text=True, timeout=5)
                if not json.loads(checked.stdout)["running"]:
                    break
                time.sleep(0.1)
            else:
                self.fail("отдельный робот не остановился")
        finally:
            checked = subprocess.run(command + ["status", str(self.path / "config.yaml")], capture_output=True, text=True, timeout=5)
            final_state = json.loads(checked.stdout)
            if final_state["running"] and final_state["pid"] == state["pid"]:
                try:
                    os.kill(state["pid"], signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_concurrent_launchers_report_own_process(self):
        Handler.slow = True
        manager = ROOT / "src/lab02_crawler/manage.py"
        command = [sys.executable, str(manager)]
        processes = [subprocess.Popen(command + ["start", str(self.path / "config.yaml")], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) for _ in range(2)]
        try:
            results = [(process.returncode, *process.communicate(timeout=6)) for process in processes]
            # communicate updates returncode, so observe it after both complete.
            self.assertEqual(sorted(process.returncode for process in processes), [0, 2])
            winner = next(json.loads(result[1]) for process, result in zip(processes, results) if process.returncode == 0)
            self.assertEqual(winner["pid"], winner["launch"]["pid"])
            self.assertTrue(winner["running"])
            run_record = json.loads((self.path / "crawl.sqlite.run.json").read_text())
            self.assertEqual(run_record["pid"], winner["pid"])
            stopped = subprocess.run(command + ["stop", str(self.path / "config.yaml")], capture_output=True, text=True, timeout=5)
            self.assertEqual(stopped.returncode, 0, stopped.stderr)
            time.sleep(1.1)
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            checked = subprocess.run(command + ["status", str(self.path / "config.yaml")], capture_output=True, text=True, timeout=5)
            state = json.loads(checked.stdout)
            if state["running"]:
                os.kill(state["pid"], signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
