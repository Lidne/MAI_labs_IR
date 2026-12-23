"""Сценарии для аргументов, потоков и файлов CLI ядра."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.common.make_fixtures import write_corpus

BIN = Path(os.environ.get("IR_BIN", "bin"))


class CoreCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.corpus = self.path / "corpus.bin"
        self.stats = self.path / "stats.tsv"

    def invoke(self, name, *args, data=b"", status=0):
        result = subprocess.run([BIN / name, *args], input=data, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def tokenize(self, status=0):
        return self.invoke("ir_tokenize", "--corpus", self.corpus, "--stats", self.stats, "--dump", status=status)

    def test_statistics_and_boundaries(self):
        write_corpus([{"title": "", "body": body, "source": "test"} for body in ("🚀", "Ёж", "x")], self.path)
        self.assertEqual(self.tokenize().stdout.decode(), "2\tЁж\n3\tx\n")
        stats = dict(row.split("\t") for row in self.stats.read_text().splitlines())
        self.assertEqual(stats["tokens"], "2")
        self.assertEqual(stats["text_bytes"], "12")
        self.assertEqual(stats["token_bytes"], "5")
        self.assertEqual(stats["token_characters"], "3")

    def test_empty_and_invalid_input(self):
        write_corpus([{"title": "", "body": "🚀", "source": "test"}], self.path)
        self.assertEqual(self.tokenize().stdout, b"")
        self.assertIn("mean_token_bytes\tN/A", self.stats.read_text())
        result = self.invoke("ir_freq", "--corpus", self.corpus, "--profile", "base-v1",
                             "--out", self.path / "freq.tsv", status=2)
        self.assertIn("Нет токенов", result.stderr.decode())
        data = self.corpus.read_bytes()
        self.corpus.write_bytes(data[:-1] + b"\xff")
        self.assertIn(b"doc_id=1", self.tokenize(2).stderr)
        self.corpus.write_bytes(data[:-1])
        self.tokenize(2)

    def test_stem_lines_and_errors(self):
        result = self.invoke("ir_stem", "--profile", "base-v1", data="ЁЛКА\r\nA320".encode())
        self.assertEqual(result.stdout.decode(), "елка\na320\n")
        for bad in (b"two words\n", b"\n", b"word!\n", b"\xff\n"):
            self.invoke("ir_stem", "--profile", "stem-ru-v1", data=bad, status=2)
        self.invoke("ir_stem", "--profile", "other", status=2)

    def test_profile_bytes(self):
        expected = {
            "base-v1": "8bde39498f7794bbf8da9d094b3604c6c61d0427b13c286f00618b285dc802f2",
            "stem-ru-v1": "1c2c975c7bf23f6d15aa4ab97c797928de28dd4c18cd8693dcca369255679ff4",
            "stem-en-v1": "99b2f0b63ce1d3b42aa89a6ab3da4695c57f51081249ba76cce23e3a91f84edb",
        }
        for name, digest in expected.items():
            self.assertEqual(hashlib.sha256(Path(f"config/{name}.json").read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
