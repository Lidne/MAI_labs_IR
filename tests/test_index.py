"""Независимые сценарии бинарного индекса и частот через CLI."""
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from make_fixtures import write_corpus

BIN = Path(os.environ.get("IR_BIN", "bin")).resolve()


def command(program, *arguments, success=True):
    result = subprocess.run([str(BIN / program), *map(str, arguments)], capture_output=True, text=True, encoding="utf-8")
    if success and result.returncode:
        raise AssertionError(f"{program}: {result.returncode}: {result.stderr}")
    if not success and result.returncode == 0:
        raise AssertionError(f"{program}: ожидался отказ")
    return result


def read_index(path):
    dictionary = (path / "dict.bin").read_bytes()
    postings = (path / "postings.bin").read_bytes()
    count = struct.unpack_from("<Q", dictionary, 88)[0]
    result = {}
    for number in range(count):
        offset, size, df, post = struct.unpack_from("<QIIQ", dictionary, 96 + 24 * number)
        term = dictionary[offset:offset + size].decode("utf-8")
        result[term] = list(struct.unpack_from(f"<{df}I", postings, post))
    return result


class IndexScenarios(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ir-index-")
        self.root = Path(self.temp.name)
        self.documents = json.loads(Path("tests/fixtures/documents.json").read_text(encoding="utf-8"))
        self.digest = write_corpus(self.documents, self.root / "snapshot")

    def tearDown(self):
        self.temp.cleanup()

    def index(self, name="index", profile="base-v1", memory=1):
        output = self.root / name
        command("ir_index", "--corpus", self.root / "snapshot/corpus.bin", "--snapshot-sha", self.digest,
                "--profile", profile, "--memory-mib", memory, "--out", output)
        command("ir_inspect", "--index", output, "--verify")
        return output

    def test_i01_i07_binary_contract_and_expected(self):
        path = self.index()
        self.assertEqual(read_index(path), {
            "авиационный": [5], "автомобиль": [1, 2], "дорога": [1, 2], "желтый": [2],
            "и": [3], "институт": [2, 5], "красный": [1], "механизм": [4],
            "ноги": [3], "руки": [3, 4], "самолет": [5], "человек": [3]})
        docs = (path / "docs.bin").read_bytes()
        self.assertEqual(struct.unpack_from("<Q", docs, 88)[0], 6)
        for number, document in enumerate(self.documents):
            title, url, title_size, url_size = struct.unpack_from("<QQII", docs, 96 + number * 24)
            self.assertEqual(docs[title:title + title_size].decode(), document["title"])
            self.assertEqual(docs[url:url + url_size].decode(), f"https://fixture.invalid/{number + 1:03}")
        self.assertEqual((path / "postings.bin").stat().st_size, 96 + 4 * 16)

    def test_i02_i05_i06_i10_multirun_and_determinism(self):
        words = " ".join(f"терм{i % 1300}" for i in range(50000))
        self.digest = write_corpus([{"title": "Документ", "body": words, "source": "fixture-a"}], self.root / "snapshot")
        small = self.index("small", memory=1)
        large = self.index("large", memory=8)
        self.assertGreater(json.loads((small / "manifest.json").read_text())["initial_runs"], 1)
        expected = {"документ": [1], **{f"терм{i}": [1] for i in range(1300)}}
        self.assertEqual(read_index(small), expected)
        for name in ("dict.bin", "postings.bin", "docs.bin"):
            self.assertEqual((small / name).read_bytes(), (large / name).read_bytes())
        for memory in (1, 8):
            command("ir_freq", "--corpus", self.root / "snapshot/corpus.bin", "--profile", "base-v1", "--memory-mib", memory, "--out", self.root / f"freq-{memory}.tsv")
        self.assertEqual((self.root / "freq-1.tsv").read_bytes(), (self.root / "freq-8.tsv").read_bytes())
        with (self.root / "freq-1.tsv").open() as stream:
            self.assertEqual(sum(int(row["cf"]) for row in csv.DictReader(stream, delimiter="\t")), 50001)

    def test_i08_i09_corruptions(self):
        original = self.index()
        stem = self.index("stem", "stem-ru-v1")
        mutations = [("dict.bin", 0, b"BADMAGIC"), ("dict.bin", 8, struct.pack("<I", 99)),
                     ("dict.bin", 96, struct.pack("<Q", 0xffffffffffffffff)),
                     ("dict.bin", 108, struct.pack("<I", 999)),
                     ("postings.bin", 96, struct.pack("<I", 0)),
                     ("docs.bin", 96, struct.pack("<Q", 0))]
        for number, (name, offset, value) in enumerate(mutations):
            bad = self.root / f"bad-{number}"
            shutil.copytree(original, bad)
            content = bytearray((bad / name).read_bytes())
            content[offset:offset + len(value)] = value
            (bad / name).write_bytes(content)
            command("ir_inspect", "--index", bad, "--verify", success=False)
        mixed = self.root / "mixed"
        shutil.copytree(original, mixed)
        shutil.copyfile(stem / "docs.bin", mixed / "docs.bin")
        command("ir_inspect", "--index", mixed, "--verify", success=False)
        truncated = self.root / "truncated"
        shutil.copytree(original, truncated)
        (truncated / "postings.bin").write_bytes((truncated / "postings.bin").read_bytes()[:-1])
        command("ir_inspect", "--index", truncated, "--verify", success=False)

    def test_z01_z02_z03_and_empty(self):
        self.digest = write_corpus([{"title": "", "body": "кот кот пес А а Ё е", "source": "fixture-a"}], self.root / "snapshot")
        command("ir_freq", "--corpus", self.root / "snapshot/corpus.bin", "--out", self.root / "frequencies.tsv", "--profile", "base-v1")
        with (self.root / "frequencies.tsv").open(encoding="utf-8") as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual([(row["term"], int(row["cf"])) for row in rows], [("а", 2), ("е", 2), ("кот", 2), ("пес", 1)])
        self.assertAlmostEqual(sum(float(row["zipf_expected"]) for row in rows), 7)
        write_corpus([], self.root / "empty")
        command("ir_freq", "--corpus", self.root / "empty/corpus.bin", "--out", self.root / "empty.tsv", success=False)

    def test_i11_existing_index_is_preserved(self):
        path = self.index()
        before = hashlib.sha256((path / "dict.bin").read_bytes()).digest()
        command("ir_index", "--corpus", self.root / "snapshot/corpus.bin", "--snapshot-sha", self.digest,
                "--profile", "base-v1", "--out", path, success=False)
        self.assertEqual(hashlib.sha256((path / "dict.bin").read_bytes()).digest(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
