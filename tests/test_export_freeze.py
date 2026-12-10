"""CLI-экспорт без копирования сырой БД и защита от дальнейшей записи роботом."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/lab02_crawler"))
from storage import connect


class FrozenExportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.database = self.root / "raw.sqlite"
        with connect(self.database) as database:
            for number, body in enumerate(("Иммунный ответ.", "Лечение опухолей."), 1):
                html = "<h1>Title</h1><article>" + body + "</article>"
                database.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (f"https://fixture.invalid/{number}", html, f"fixture-{number}", 1, 1, None, None,
                     hashlib.sha256(html.encode()).hexdigest(), 200, len(html.encode()), "utf-8"))
        database.close()

    def tearDown(self):
        self.temporary.cleanup()

    def export(self, target, *options):
        return subprocess.run([sys.executable, str(ROOT / "src/lab01_corpus/export.py"),
            "--db", str(self.database), "--out", str(target), "--min-words", "0", "--freeze-raw", *options],
            text=True, capture_output=True, timeout=30)

    def test_hardlink_frozen_source_and_consumer_manifest(self):
        snapshot = self.root / "snapshot"
        result = self.export(snapshot)
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((snapshot / "manifest.json").read_text())
        self.assertEqual(manifest["document_count"], 2)
        self.assertEqual(manifest["raw_storage"], "frozen_hardlink")
        self.assertTrue(os.path.samefile(self.database, snapshot / "source.sqlite"))
        self.assertTrue(Path(str(self.database) + ".frozen.json").is_file())
        self.assertIn("source.sqlite.frozen.json", manifest["sha256"])
        digest = hashlib.sha256(self.database.read_bytes()).hexdigest()
        self.assertEqual(manifest["sha256"]["source.sqlite"], digest)
        config = {"db": {"driver": "sqlite", "path": str(self.database)}, "logic": {"delay_seconds": 0.02},
                  "sources": [{"id": "fixture-1", "seeds": ["http://127.0.0.1:9/"],
                               "allowed_hosts": ["127.0.0.1"], "allowed_path_prefixes": ["/"]}]}
        path = self.root / "crawler.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        result = subprocess.run([sys.executable, str(ROOT / "src/lab02_crawler/main.py"), str(path)], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(hashlib.sha256(self.database.read_bytes()).hexdigest(), digest)
        restored = self.root / "restored"
        result = self.export(restored)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((snapshot / "corpus.bin").read_bytes(), (restored / "corpus.bin").read_bytes())
        sys.path.insert(0, str(ROOT / "src/common"))
        from package import checked_snapshot_files
        _, files, _ = checked_snapshot_files(snapshot)
        self.assertIn("source.sqlite.frozen.json", files)

    def test_live_writer_lock_blocks_freeze(self):
        with Path(str(self.database) + ".lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.export(self.root / "blocked")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "blocked").exists())
        self.assertFalse(Path(str(self.database) + ".frozen.json").exists())

    def test_failed_acceptance_does_not_freeze_working_database(self):
        result = self.export(self.root / "failed", "--require-full")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "failed").exists())
        self.assertFalse(Path(str(self.database) + ".frozen.json").exists())
        self.assertTrue(self.database.exists())


if __name__ == "__main__":
    unittest.main()
