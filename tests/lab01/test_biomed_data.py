"""Независимые HTML/Sitemap expected новых английских адаптеров."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/lab01_corpus"))
from biomed_extract import extract_biomed, normalize_doi
from biomed_discover import sitemap_locations, article_url


def metadata(source, kind="Article"):
    doi = "10.3390/ijms21010001" if source == "mdpi" else "10.3389/fimmu.2018.00366"
    journal = "International Journal of Molecular Sciences" if source == "mdpi" else "Frontiers in Immunology"
    return ''.join(f'<meta name="{key}" content="{value}">' for key, value in {
        "citation_title": "Cell proteins", "citation_doi": doi, "citation_journal_title": journal,
        "citation_language": "English", "citation_article_type": kind}.items()) + "<h1>Cell proteins</h1>"


class BiomedDataTests(unittest.TestCase):
    def test_direct_mongo_export(self):
        import hashlib
        from unittest.mock import patch
        from export import export

        row = dict(url="https://www.mdpi.com/1422-0067/1/1/1", source="mdpi", crawled_at=1,
                   raw_bytes_size=120, html_size=120, content_sha256="0" * 64)
        result = dict(title="Title", text="Title\nCell", word_count=1, doi="10.3390/test",
                      language="en", text_sha256=hashlib.sha256(b"Cell").hexdigest())
        with tempfile.TemporaryDirectory() as tmp, patch("mongo_snapshot.accepted_documents",
                                                        return_value=[(row, result)]):
            target = Path(tmp) / "snapshot"
            manifest = export(None, target, minimum_words=1, mongo_config="mongo", decisions=True)
            self.assertEqual(manifest["raw_storage"], "mongodb")
            self.assertFalse((target / "source.sqlite").exists())
            self.assertEqual(manifest["text_bytes"], 10)
            self.assertEqual(json.loads((target / "documents.jsonl").read_text())["raw_html_bytes"], 120)
            self.assertFalse(manifest["full_corpus"])
            with self.assertRaises(ValueError):
                export(None, target, mongo_config="mongo", decisions=True)
            with self.assertRaises(ValueError):
                export(None, Path(tmp) / "empty", require_full=True, mongo_config="mongo", decisions=True)

    def test_mdpi_top_sections_no_double_count_and_no_service_or_figure_text(self):
        raw = metadata("mdpi") + '<article><div id="abstract">ABSTRACT</div><section id="sec1"><h2>1. Introduction</h2><p>Cell proteins are well-<em>known</em>.</p><section id="sec1a"><h3>1.1. Mechanism</h3><p>Genes regulate tissues.</p></section><figure>FIGURE</figure><table>TABLE</table><div class="html-caption">CAPTION</div></section><section id="sec2"><h2>2. Funding</h2>SERVICE</section></article>'
        result = extract_biomed(raw, "mdpi")
        self.assertNotIn("reason", result)
        self.assertEqual(result["body"].count("Genes regulate tissues."), 1)
        for excluded in ("ABSTRACT", "FIGURE", "TABLE", "CAPTION", "SERVICE"):
            self.assertNotIn(excluded, result["body"])
        self.assertIn("well-known", result["body"])
        self.assertEqual(result["doi"], "10.3390/ijms21010001")
        self.assertEqual(result["language"], "en")

    def test_frontiers_variable_section_ids_and_end_boundary(self):
        raw = metadata("frontiers", "Original Research") + '<div class="ArticleContent"><!-- skip --><div id="z8"><h2>Abstract</h2>ABSTRACT</div><div id="other"><h2>1 Introduction</h2><p>Cells and proteins.</p></div><div id="anything"><h2>2 Results</h2><p>Genes are active.</p><div class="ArticleFigure">FIGURE</div></div><h2>Statements</h2><div><h3>Funding</h3>SERVICE</div><div><h2>References</h2>BIBLIOGRAPHY</div></div>'
        result = extract_biomed(raw, "frontiers")
        self.assertNotIn("reason", result)
        self.assertEqual(result["body_sections"], ["introduction", "results"])
        for excluded in ("ABSTRACT", "FIGURE", "SERVICE", "BIBLIOGRAPHY"):
            self.assertNotIn(excluded, result["body"])
        self.assertEqual(extract_biomed(raw.replace("Statements", "Unknown footer").replace("References", "Unknown refs").replace("Funding", "Unknown support"), "frontiers")["reason"], "parse_failed")

    def test_mdpi_named_sections_inside_article_contents(self):
        raw = metadata("mdpi") + """<article><section id="Elsewhere"><h2>Navigation</h2>MENU</section>
        <div id="article-contents"><div><section id="html-abstract"><h2>Abstract</h2>ABSTRACT ONLY</section></div>
        <div><section id="Introduction"><h2>1. Introduction</h2><p>Cell proteins regulate genes.</p>
        <section id="Detail"><h3>1.1. Detail</h3><p>NESTED ONCE.</p></section></section></div>
        <div><section id="ResultsandDiscussion"><h2>2. Results and Discussion</h2><p>Immune cells responded.</p></section></div>
        <div><section id="html-references_list"><h2>References</h2>BIBLIOGRAPHY</section></div></div></article>"""
        self.assertEqual(extract_biomed(raw, "mdpi", legacy=True)["reason"], "parse_failed")
        result = extract_biomed(raw, "mdpi")
        self.assertEqual(result["body_sections"], ["introduction", "results and discussion"])
        self.assertEqual(result["body"].count("NESTED ONCE."), 1)
        for excluded in ("MENU", "ABSTRACT ONLY", "BIBLIOGRAPHY"):
            self.assertNotIn(excluded, result["body"])

    def test_rejected_types_unknown_layout_and_non_biomedical_mdpi(self):
        self.assertEqual(extract_biomed(metadata("mdpi", "Correction"), "mdpi")["reason"], "retracted_or_correction")
        self.assertEqual(extract_biomed(metadata("frontiers", "Editorial"), "frontiers")["reason"], "not_research_article")
        self.assertEqual(extract_biomed(metadata("mdpi") + "<body>Cells proteins " * 3000, "mdpi")["reason"], "parse_failed")
        raw = metadata("mdpi") .replace("Cell proteins", "Quantum optics") + '<article><section id="sec1"><h2>1. Introduction</h2>Photons and crystals.</section></article>'
        self.assertEqual(extract_biomed(raw, "mdpi")["reason"], "out_of_topic")

    def test_nested_legacy_conflict_statement_is_not_scientific_body(self):
        raw = metadata("frontiers", "Review") + '<div class="ArticleContent"><div><h2>Introduction</h2><p>Cell proteins are studied.</p></div><div><h2>Conclusions</h2><p>Final scientific sentence.</p><h3>Conflict of interest statement</h3><p>PATENTS AND FUNDING</p></div><h2>Statements</h2><div><h2>References</h2>BIBLIOGRAPHY</div></div>'
        result = extract_biomed(raw, "frontiers")
        self.assertNotIn("reason", result)
        self.assertTrue(result["body"].endswith("Final scientific sentence."))
        self.assertNotIn("PATENTS", result["body"])
        self.assertNotIn("BIBLIOGRAPHY", result["body"])

    def test_nested_ethics_does_not_remove_later_scientific_sections(self):
        raw = metadata("frontiers", "Original Research") + '<div class="ArticleContent"><div><h2>Methods</h2><p>Before ethics.</p><h3>Ethics statement</h3><p>ETHICS ONLY</p><div><h3>Data analysis</h3><p>Scientific analysis.</p></div></div><div><h2>Results</h2><p>Scientific results.</p></div><h2>Statements</h2><div>FUNDING</div></div>'
        result = extract_biomed(raw, "frontiers")
        self.assertNotIn("reason", result)
        self.assertNotIn("ETHICS ONLY", result["body"])
        self.assertIn("Scientific analysis.", result["body"])
        self.assertIn("Scientific results.", result["body"])
        self.assertNotIn("FUNDING", result["body"])

    def test_solar_cells_and_general_generation_are_not_two_biomedical_cues(self):
        raw = metadata("mdpi").replace("Cell proteins", "Solar energy") + '<article><section id="sec1"><h2>Introduction</h2><p>Solar cells and general generation improve optics.</p></section></article>'
        self.assertEqual(extract_biomed(raw, "mdpi")["reason"], "out_of_topic")

    def test_doi_and_sitemap_namespace_scope(self):
        self.assertEqual(normalize_doi(" HTTPS://DOI.ORG/10.3389/FIMMU.2018.00366 "), "10.3389/fimmu.2018.00366")
        self.assertIsNone(normalize_doi("missing-doi"))
        xml = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"><url><loc>https://www.mdpi.com/1422-0067/21/1/1</loc><image:image><image:loc>https://cdn/image.jpg</image:loc></image:image></url></urlset>'
        self.assertEqual(sitemap_locations(xml), ["https://www.mdpi.com/1422-0067/21/1/1"])
        self.assertTrue(article_url("https://www.mdpi.com/1422-0067/21/1/1", "mdpi"))
        self.assertFalse(article_url("https://www.mdpi.com/1422-0067/21/1/1/xml", "mdpi"))
        self.assertFalse(article_url("https://www.frontiersin.org/journals/immunology/articles/10.3389/fimmu.2018.00366/pdf", "frontiers"))

    def test_seed_cli_is_offline_idempotent_and_respects_freeze(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            config = yaml.safe_load((ROOT / "config/crawler-biomed.yaml").read_text())
            database = work / "queue.sqlite"
            config["db"]["path"] = str(database)
            config_path = work / "crawler.yaml"
            config_path.write_text(yaml.safe_dump(config))
            mdpi_urls = [config["sources"][0]["seeds"][0], "https://www.mdpi.com/1422-0067/21/1/1", "https://www.mdpi.com/1422-0067/23/17/9910"]
            frontiers_urls = [config["sources"][1]["seeds"][0]]
            for source, urls in (("mdpi", mdpi_urls), ("frontiers", frontiers_urls)):
                (work / (source + "-candidates.json")).write_text(json.dumps({"urls": urls}))
            command = [sys.executable, str(ROOT / "src/lab01_corpus/biomed_seed_queue.py"), "--config", str(config_path),
                       "--candidates", str(work), "--mdpi-count", "2", "--frontiers-count", "1"]
            run = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout)["http_requests"], 0)
            with sqlite3.connect(database) as connection:
                scheduled = connection.execute("SELECT url,next_attempt_at FROM frontier ORDER BY url").fetchall()
            resumed = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertEqual(json.loads(resumed.stdout)["http_requests"], 0)
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT url,next_attempt_at FROM frontier ORDER BY url").fetchall(), scheduled)
                self.assertEqual(connection.execute("SELECT source,count(*) FROM frontier GROUP BY source ORDER BY source").fetchall(), [("frontiers", 1), ("mdpi", 2)])
                self.assertEqual(connection.execute("SELECT count(*) FROM documents").fetchone()[0], 0)
            before = database.read_bytes()
            Path(str(database) + ".frozen.json").write_text("{")
            refused = subprocess.run(command, capture_output=True)
            self.assertEqual(refused.returncode, 2)
            self.assertEqual(database.read_bytes(), before)

    def test_collection_cli_resumes_and_exports_exact_unique_target(self):
        mdpi_body = '<article><section id="sec1"><h2>Introduction</h2><p>' + "Cell proteins genes tissues. " * 600 + '</p></section></article>'
        frontiers_body = '<div class="ArticleContent"><div><h2>Introduction</h2><p>' + "Immune cells communicate. " * 800 + '</p></div><h2>Statements</h2></div>'
        mdpi = metadata("mdpi") + mdpi_body
        frontiers = metadata("frontiers", "Original Research")
        pages = {
            "/mdpi/1": metadata("mdpi", "Editorial"),
            "/mdpi/2": mdpi,
            "/mdpi/0": mdpi.replace("genes tissues", "genes receptors"),
            "/frontiers/1": frontiers + frontiers_body,
            "/frontiers/2": frontiers.replace("2018.00366", "2018.00367") + frontiers_body,
            "/frontiers/3": frontiers.replace("2018.00366", "2018.00368") + frontiers_body.replace("communicate", "respond"),
            "/frontiers/4": frontiers + frontiers_body,
        }
        visits = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                visits.append(self.path)
                if self.path == "/robots.txt":
                    content = "User-agent: *\nAllow: /\n"
                else:
                    content = pages[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(content.encode())

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server, tempfile.TemporaryDirectory() as directory:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            work = Path(directory)
            base = f"http://127.0.0.1:{server.server_port}"
            database = work / "raw.sqlite"
            config = {"db": {"driver": "sqlite", "path": database.name},
                      "logic": {"mode": "crawl", "delay_seconds": 0, "max_requests": 4},
                      "sources": [{"id": source, "seeds": [base + url for url in pages if url.startswith("/" + source + "/")],
                                   "allowed_hosts": ["127.0.0.1"], "allowed_path_prefixes": ["/" + source + "/"],
                                   "follow_links": False} for source in ("mdpi", "frontiers")]}
            config["sources"][0]["seeds"].remove(base + "/mdpi/0")
            config_path = work / "crawler.yaml"
            config_path.write_text(yaml.safe_dump(config))
            command = [sys.executable, str(ROOT / "src/lab01_corpus/biomed_collect.py"),
                       "--config", str(config_path), "--target", "3"]
            try:
                partial = subprocess.run(command, capture_output=True, text=True, timeout=15)
                self.assertEqual(partial.returncode, 2, partial.stdout + partial.stderr)
                self.assertEqual(json.loads(partial.stdout.splitlines()[-1])["eligible"], 2)
                config["sources"][0]["seeds"].append(base + "/mdpi/0")
                config["logic"]["max_requests"] = 0
                config_path.write_text(yaml.safe_dump(config))
                complete = subprocess.run(command, capture_output=True, text=True, timeout=15)
                self.assertEqual(complete.returncode, 0, complete.stdout + complete.stderr)
                outcome = json.loads(complete.stdout.splitlines()[-1])
                self.assertEqual(outcome["sources"], {"mdpi": 1, "frontiers": 2})
                self.assertNotIn("/frontiers/4", visits)
                after = visits[:]
                replay = subprocess.run(command, capture_output=True, text=True, timeout=15)
                self.assertEqual(replay.returncode, 0, replay.stderr)
                self.assertEqual(visits, after)
            finally:
                server.shutdown()
                worker.join()
            snapshot = work / "snapshot"
            exported = subprocess.run([sys.executable, str(ROOT / "src/lab01_corpus/export.py"),
                                       "--db", str(database), "--out", str(snapshot),
                                       "--exclusions", outcome["export_exclusions"]], capture_output=True, text=True)
            self.assertEqual(exported.returncode, 0, exported.stderr)
            records = [json.loads(line) for line in (snapshot / "documents.jsonl").read_text().splitlines()]
            self.assertEqual([row["url"] for row in records], [base + url for url in ("/frontiers/1", "/frontiers/3", "/mdpi/2")])
            manifest = json.loads(exported.stdout)
            self.assertEqual(manifest["rejections"], {"duplicate_content": 1, "duplicate_doi": 1, "not_research_article": 1})


if __name__ == "__main__":
    unittest.main()
