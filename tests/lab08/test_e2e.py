"""HTTP→SQLite→снимок→два C++ индекса→CLI/HTML и обновление."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

from tests.lab02 import test_crawler as crawler
from tests.lab08.test_search import BIN, decode_blocks, invoke, web


class EndToEndTests(unittest.TestCase):
    def test_snapshot_update_changes_search_without_mutating_old_snapshot(self):
        fixture = crawler.CrawlerTests(methodName="test_bad_arguments_and_config")
        fixture.setUp()
        try:
            fixture.run_cli()
            snapshots = []
            for version in (1, 2):
                if version == 2:
                    crawler.Handler.version = 2
                    fixture.config["logic"]["mode"] = "recheck"
                    fixture.write_config()
                    fixture.run_cli()
                snapshot = fixture.path / f"snapshot-{version}"
                result = subprocess.run([sys.executable, "src/lab01_corpus/export.py", "--db", str(fixture.path / "crawl.sqlite"),
                                         "--out", str(snapshot), "--min-words", "0"], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                manifest = json.loads((snapshot / "manifest.json").read_text())
                self.assertEqual(manifest["document_count"], 1)
                snapshots.append((snapshot, (snapshot / "corpus.bin").read_bytes()))
                for profile in ("base-v1", "stem-ru-v1"):
                    index = fixture.path / f"index-{version}-{profile}"
                    result = invoke("ir_index", "--corpus", snapshot / "corpus.bin", "--snapshot-sha", manifest["snapshot_sha256"],
                                    "--profile", profile, "--memory-mib", 1, "--out", index)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    result = invoke("ir_inspect", "--index", index, "--verify")
                    self.assertEqual(result.returncode, 0, result.stderr)
                    result = invoke("ir_search", "--index", index, data=f"космический аппарат {version}\n{3-version}\n")
                    self.assertEqual(decode_blocks(result.stdout), [(["OK", "1"], [1]), (["OK", "0"], [])])
                    total, documents, error = web.query_index(str(BIN / "ir_search"), str(index), f"аппарат {version}", 0)
                    self.assertIsNone(error)
                    self.assertEqual((total, [row[0] for row in documents]), (1, [1]))
                    self.assertEqual(documents[0][1], "Заголовок")
                    self.assertTrue(documents[0][2].startswith("http://127.0.0.1:"))
            self.assertNotEqual(snapshots[0][1], snapshots[1][1])
            self.assertEqual((snapshots[0][0] / "corpus.bin").read_bytes(), snapshots[0][1])
        finally:
            fixture.tearDown()


if __name__ == "__main__":
    unittest.main()
