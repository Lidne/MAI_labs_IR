"""Независимые HTML expected для дополнительных согласованных источников."""
from pathlib import Path
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/lab01_corpus"))
from extract import extract


class ExpandedExtractionTests(unittest.TestCase):
    def test_elementy_body_excludes_large_forum_and_preserves_caption(self):
        raw = '<meta property="og:type" content="article"><meta property="article:tag" content="Астрономия"><nav>МЕНЮ</nav><div class="itemhead"><h1>Звёзды</h1><span class="date">01.01.2007</span></div><div class="itemblock"><div class="memo"><h2 class="tnews">Автор статьи</h2><p>Солнце &amp; Луна.</p><div class="comment">Подпись рисунка.</div></div><div id="forum_block" class="forum">' + 'ЧУЖОЙ КОММЕНТАРИЙ ' * 3000 + '</div></div>'
        result = extract(raw, "elementy")
        self.assertEqual(result["title"], "Звёзды")
        self.assertEqual(result["body"], "Солнце & Луна.\nПодпись рисунка.")
        self.assertEqual(result["word_count"], 4)
        self.assertEqual(result["author_raw"], "Автор статьи")
        self.assertEqual(result["published_at_raw"], "01.01.2007")
        self.assertLess(result["word_count"], 2000)

    def test_habr_body_and_topic_are_required(self):
        raw = '<h1 class="tm-title_h1">Марс</h1><time datetime="2020-01-01"></time><a class="tm-publication-hub__link" href="/ru/hubs/space/">Космос</a><div class="article-formatted-body"><p>Красная планета.</p></div><section>РЕКОМЕНДАЦИИ КОММЕНТАРИИ</section>'
        result = extract(raw, "habr")
        self.assertEqual(result["body"], "Красная планета.")
        self.assertEqual(result["word_count"], 2)
        self.assertEqual(result["published_at_raw"], "2020-01-01")
        self.assertEqual(extract(raw.replace('/ru/hubs/space/', '/ru/hubs/gamedev/'), "habr"), {"reason": "out_of_topic"})
        duplicate = raw + '<div class="article-formatted-body">Другая версия</div>'
        self.assertEqual(extract(duplicate, "habr"), {"reason": "parse_failed"})

    def test_unknown_layout_is_not_whole_page_fallback(self):
        raw = '<h1>Космос</h1><article>Просто произвольный текст</article>'
        self.assertEqual(extract(raw, "elementy"), {"reason": "not_article"})
        self.assertEqual(extract(raw, "habr"), {"reason": "out_of_topic"})

    def test_merge_cli_preserves_inputs_and_rejects_conflicting_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            fields = "url TEXT PRIMARY KEY,raw_html TEXT,source TEXT,crawled_at INTEGER,checked_at INTEGER,etag TEXT,last_modified TEXT,content_sha256 TEXT,http_status INTEGER,raw_bytes_size INTEGER,encoding TEXT"
            for name, url, body in (("a", "https://fixture-a/1", "Первый"), ("b", "https://fixture-b/2", "Второй"),
                                     ("conflict", "https://fixture-a/1", "Изменённый")):
                with sqlite3.connect(work / (name + ".sqlite")) as database:
                    database.execute("CREATE TABLE documents(" + fields + ")")
                    digest = hashlib.sha256(body.encode()).hexdigest()
                    database.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)", (url, body, "fixture-" + name,
                        1, 1, None, None, digest, 200, len(body.encode()), "utf-8"))
            before = [(work / (name + ".sqlite")).read_bytes() for name in ("a", "b")]
            command = [sys.executable, str(ROOT / "src/lab01_corpus/merge_databases.py")]
            run = subprocess.run(command + ["--db", str(work / "a.sqlite"), "--db", str(work / "b.sqlite"), "--out", str(work / "merged")], capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            with sqlite3.connect(work / "merged/crawl.sqlite") as database:
                self.assertEqual(database.execute("SELECT url,raw_html FROM documents ORDER BY url").fetchall(),
                                 [("https://fixture-a/1", "Первый"), ("https://fixture-b/2", "Второй")])
            self.assertEqual([1, 1], [row["inserted"] for row in json.loads((work / "merged/manifest.json").read_text())["inputs"]])
            self.assertEqual(before, [(work / (name + ".sqlite")).read_bytes() for name in ("a", "b")])
            failed = subprocess.run(command + ["--db", str(work / "a.sqlite"), "--db", str(work / "conflict.sqlite"), "--out", str(work / "bad")], capture_output=True)
            self.assertEqual(failed.returncode, 2)
            self.assertFalse((work / "bad").exists())


if __name__ == "__main__":
    unittest.main()
