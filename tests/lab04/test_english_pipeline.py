"""Английский профиль проходит через реальные команды обвязки и C++ индекс."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.common.make_fixtures import write_corpus


class EnglishPipelineTests(unittest.TestCase):
    def test_manifest_selects_english_pipeline_and_quality_profiles(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshot = root / "snapshot"
            digest = write_corpus([
                {"title": "Immune cells", "body": "immune responses", "source": "fixture-a"},
                {"title": "Gene regulation", "body": "gene regulations cell differentiation differentiated cells", "source": "fixture-b"},
                {"title": "Apoptosis", "body": "cancer therapy", "source": "fixture-a"}], snapshot)
            manifest = json.loads((snapshot / "manifest.json").read_text())
            manifest.update(language="en", stem_profile="stem-en-v1", full_corpus=False)
            (snapshot / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            run = subprocess.run([sys.executable, "src/common/pipeline.py", "--snapshot", str(snapshot), "--out", str(root / "pipeline")],
                                 text=True, capture_output=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            output = root / "pipeline" / digest
            result = json.loads((output / "manifest.json").read_text())
            self.assertEqual(result["validation"]["tokens"], 15)
            self.assertEqual(result["validation"]["base_terms"], 12)
            self.assertEqual(result["stem_profile"], "stem-en-v1")
            self.assertTrue((output / "stem-en-v1/docs.bin").is_file())
            self.assertFalse((output / "stem-ru-v1").exists())
            self.assertTrue((output / "zipf.png").is_file())
            run = subprocess.run([sys.executable, "src/lab04_stemming/evaluate.py", "prepare", "--snapshot", str(snapshot),
                                  "--base", str(output / "base-v1"), "--stem", str(output / "stem-en-v1"), "--out", str(root / "quality")],
                                 text=True, capture_output=True, timeout=60)
            self.assertEqual(run.returncode, 0, run.stderr)
            audit = json.loads((root / "quality/evaluation.json").read_text())
            self.assertEqual(audit["profiles"], ["base-v1", "stem-en-v1"])
            self.assertEqual(audit["queries"][0]["query"], "immune response")


if __name__ == "__main__":
    unittest.main()
