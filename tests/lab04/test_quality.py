"""Синтетические метки проверяют арифметику и отказы, не качество корпуса."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tests.common.make_fixtures import write_corpus

SCRIPT = Path("src/lab04_stemming/evaluate.py").resolve()
spec = importlib.util.spec_from_file_location("evaluate", SCRIPT)
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)
BIN = Path(os.environ.get("IR_BIN", "bin")).resolve()


def response(ids, total=None):
    total = len(ids) if total is None else total
    return (f"BEGIN\t1\nOK\t{total}\n" + "".join(
        f"DOC\t{number}\tДокумент {number}\thttps://fixture.invalid/{number}\n" for number in ids) + "END\n")


class QualityScenarios(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ir-quality-")
        self.root = Path(self.temp.name)
        queries = [{"query_id": "Q01", "query": "кот", "need": "Синтетическая потребность 1"},
                   {"query_id": "Q02", "query": "пес", "need": "Синтетическая потребность 2"}]
        runs = {"base-v1": {"Q01": response([1, 2, 3]), "Q02": response([])},
                "stem-ru-v1": {"Q01": response([2, 4]), "Q02": response([1])}}
        documents = []
        for query_id, ids in (("Q01", [1, 2, 3, 4]), ("Q02", [1])):
            documents += [{"query_id": query_id, "doc_id": number, "title": f"Документ {number}",
                           "url": f"https://fixture.invalid/{number}"} for number in ids]
        pool = {"schema": 1, "snapshot_sha256": "a" * 64, "queries": queries,
                "full_corpus": False, "documents": documents}
        evaluation.write_json(self.root / "pool.json", pool)
        sha = evaluation.digest(self.root / "pool.json")
        self.audit = {"schema": 1, "snapshot_sha256": "a" * 64, "document_count": 10,
                      "full_corpus": False, "queries": queries, "runs": runs, "pool_sha256": sha}
        evaluation.write_json(self.root / "evaluation.json", self.audit)
        self.labels = {"pool_sha256": sha, "labels": [
            {"query_id": row["query_id"], "doc_id": row["doc_id"],
             "relevant": row["query_id"] == "Q01" and row["doc_id"] in (1, 3, 4),
             "rationale": "Синтетическая метка для проверки арифметики"} for row in documents]}
        self.save_labels()

    def tearDown(self):
        self.temp.cleanup()

    def save_labels(self):
        evaluation.write_json(self.root / "labels.json", self.labels)

    def score(self, success=True):
        result = subprocess.run([sys.executable, str(SCRIPT), "score", "--prepared", str(self.root),
                                 "--labels", str(self.root / "labels.json"), "--out", str(self.root / "score.json")],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, success, result.stderr)
        if success:
            return evaluation.read_json(self.root / "score.json")

    def test_q01_fixed_denominator_and_means(self):
        result = self.score()
        self.assertEqual(result["denominator"], 5)
        self.assertEqual(result["queries"][0]["base-v1"]["p_at_5"], 2 / 5)
        self.assertEqual(result["queries"][0]["stem-ru-v1"]["p_at_5"], 1 / 5)
        self.assertEqual(result["queries"][0]["base-v1"]["count"], 3)
        self.assertEqual(result["queries"][1]["base-v1"]["shown"], 0)
        self.assertEqual(result["mean_p_at_5"], {"base-v1": 0.2, "stem-ru-v1": 0.1})
        self.assertIs(result["full_corpus"], False)

    def test_q02_reject_missing_duplicate_null_and_extra_labels(self):
        original = json.dumps(self.labels)
        for mutation in ("missing", "duplicate", "null", "extra", "rationale", "integer"):
            self.labels = json.loads(original)
            if mutation == "missing":
                self.labels["labels"].pop()
            elif mutation == "duplicate":
                self.labels["labels"].append(self.labels["labels"][0])
            elif mutation == "null":
                self.labels["labels"][0]["relevant"] = None
            elif mutation == "integer":
                self.labels["labels"][0]["relevant"] = 1
            elif mutation == "extra":
                self.labels["labels"].append({"query_id": "Q01", "doc_id": 9, "relevant": True, "rationale": "лишняя"})
            else:
                self.labels["labels"][0]["rationale"] = " "
            self.save_labels()
            with self.subTest(mutation=mutation):
                self.score(success=False)

    def test_q03_reject_pool_digest_and_protocol_mismatch(self):
        self.labels["pool_sha256"] = "b" * 64
        self.save_labels()
        self.score(success=False)
        self.labels["pool_sha256"] = self.audit["pool_sha256"]
        self.save_labels()
        self.audit["runs"]["base-v1"]["Q01"] = response([1, 2, 5])
        evaluation.write_json(self.root / "evaluation.json", self.audit)
        self.score(success=False)

    def test_q04_protocol_validation(self):
        for text in (response([2, 1]), response([1, 1]), response([0]), response([11]),
                     response([1], total=2), response([1], total=11), response([1]) + response([]),
                     "BEGIN\t1\nERROR\t2\tbad\nEND\n", response([1]).replace("https://", "javascript:"),
                     response([1]).replace("Документ 1", "bad\\x")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                evaluation.parse_response(text, 10)
        total, documents = evaluation.parse_response(response([1]).replace("Документ 1", "a\\tb\\nс\\\\d"), 10)
        self.assertEqual(total, 1)
        self.assertEqual(documents[0]["title"], "a\tb\nс\\d")

    def test_q05_prepare_checks_real_binary_profiles_and_blinds_pool(self):
        snapshot = self.root / "snapshot"
        sha = write_corpus([{"title": "Кот", "body": "кот пес", "source": "fixture-a"}], snapshot)
        for profile in evaluation.PROFILES:
            result = subprocess.run([str(BIN / "ir_index"), "--corpus", str(snapshot / "corpus.bin"),
                                     "--snapshot-sha", sha, "--profile", profile, "--out", str(self.root / profile)],
                                    capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)
        queries = self.root / "queries.json"
        evaluation.write_json(queries, [{"query": "кот", "need": "Синтетическая потребность"}])
        output = self.root / "prepared"
        arguments = [sys.executable, str(SCRIPT), "prepare", "--snapshot", str(snapshot),
                     "--base", str(self.root / "base-v1"), "--stem", str(self.root / "stem-ru-v1"),
                     "--queries", str(queries), "--search", str(BIN / "ir_search"), "--inspect", str(BIN / "ir_inspect"),
                     "--out", str(output)]
        result = subprocess.run(arguments, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        pool = evaluation.read_json(output / "pool.json")
        self.assertEqual(len(pool["documents"]), 1)
        self.assertNotIn("base-v1", (output / "pool.json").read_text())
        self.assertNotIn("stem-ru-v1", (output / "labels.json").read_text())
        self.assertIsNone(evaluation.read_json(output / "labels.json")["labels"][0]["relevant"])
        self.assertIs(pool["full_corpus"], False)
        # Переставленные профили не принимаются, даже если snapshot совпадает.
        arguments[arguments.index("--base") + 1] = str(self.root / "stem-ru-v1")
        arguments[-1] = str(self.root / "bad-prepare")
        result = subprocess.run(arguments, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "bad-prepare").exists())

    def test_q06_all_empty_results_need_no_fabricated_labels(self):
        pool = evaluation.read_json(self.root / "pool.json")
        pool["documents"] = []
        evaluation.write_json(self.root / "pool.json", pool)
        sha = evaluation.digest(self.root / "pool.json")
        self.audit["pool_sha256"] = sha
        for profile in evaluation.PROFILES:
            self.audit["runs"][profile] = {"Q01": response([]), "Q02": response([])}
        evaluation.write_json(self.root / "evaluation.json", self.audit)
        self.labels = {"pool_sha256": sha, "labels": []}
        self.save_labels()
        result = self.score()
        self.assertEqual(result["mean_p_at_5"], {"base-v1": 0.0, "stem-ru-v1": 0.0})


if __name__ == "__main__":
    unittest.main(verbosity=2)
