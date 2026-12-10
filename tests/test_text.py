"""Независимые сценарии CLI токенизации и русского стеммера."""
import csv
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

BIN = Path(os.environ.get("IR_BIN", "bin")).resolve()


def run(program, arguments=(), data=b""):
    return subprocess.run([str(BIN / program), *map(str, arguments)], input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)


def corpus(path, texts):
    with path.open("wb") as stream:
        stream.write(struct.pack("<8sIIQQ", b"IRCORP01", 1, 32, len(texts), 0))
        for number, text in enumerate(texts, 1):
            title, url, source = b"T", f"https://fixture.invalid/{number}".encode(), b"fixture"
            stream.write(struct.pack("<IIIIQ", number, len(title), len(url), len(source), len(text)))
            stream.write(title + url + source + text)


class TextCliTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ir-text-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def tokenize(self, texts):
        path = self.root / "corpus.bin"
        corpus(path, texts)
        stats = self.root / "stats.tsv"
        result = run("ir_tokenize", ["--corpus", path, "--stats", stats, "--dump"])
        return result, stats

    def test_rules_and_statistics(self):
        text = "\ufeffМАИ — Ёлка ёж COVID-19 B52 A320 C++ C# научно-технический 3.14 объе\u0301кт\t\nметод 🚀"
        expected = ["МАИ", "Ёлка", "ёж", "COVID", "19", "B52", "A320", "C", "C", "научно", "технический", "3", "14", "объект", "метод"]
        result, path = self.tokenize([text.encode()])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().splitlines(), ["1\t" + token for token in expected])
        with path.open() as stream:
            rows = dict(list(csv.reader(stream, delimiter="\t"))[1:])
        self.assertEqual(int(rows["tokens"]), len(expected))
        self.assertEqual(int(rows["token_characters"]), sum(map(len, expected)))
        self.assertEqual(int(rows["token_bytes"]), sum(len(token.encode()) for token in expected))
        self.assertEqual(int(rows["text_bytes"]), len(text.encode()))

    def test_empty_and_document_boundaries(self):
        result, path = self.tokenize([b"", "🚀\t\r\n".encode(), b"end", b"start"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"3\tend\n4\tstart\n")
        result, path = self.tokenize(["🚀".encode()])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mean_token_bytes\tN/A", path.read_text())

    def test_long_token_and_repetitions(self):
        word = "я" * 10000
        result, _ = self.tokenize([(word + " " + "x " * 10000).encode()])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().splitlines()[0], "1\t" + word)
        self.assertEqual(len(result.stdout.splitlines()), 10001)

    def test_invalid_utf8(self):
        for invalid in (b"\xc0\xaf", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\x80", b"\xe2\x82", b"\xd0x"):
            with self.subTest(invalid=invalid):
                result, _ = self.tokenize([invalid])
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(b"doc_id=1", result.stderr)

    def test_truncated_corpus(self):
        path = self.root / "corpus.bin"
        corpus(path, [b"word"])
        path.write_bytes(path.read_bytes()[:-1])
        result = run("ir_tokenize", ["--corpus", path, "--stats", self.root / "stats.tsv"])
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_stem_golden(self):
        groups = {
            "машина машины машиной машинам": "машин",
            "САМОЛЁТЫ самолет": "самолет",
            "ракетами ракеты ракета": "ракет",
            "планеты планета планетами": "планет",
            "звезды звезда звездами": "звезд",
            "галактика галактиками": "галактик",
            "спутники спутниками": "спутник",
            "космонавта космонавтами": "космонавт",
            "телескопы телескопом": "телескоп",
            "орбита орбитами": "орбит",
            "станция": "станц", "станциями": "станци",
            "сочиться сочи": "соч",
            "дорога дорогами": "дорог",
            "дом": "дом", "на": "на", "и": "и", "маи": "маи",
            "A320": "a320", "golang": "golang", "abc123": "abc123",
            "БРРР": "бррр", "линия": "лин", "идея": "иде",
            "человек": "человек", "люди": "люд", "космос": "космос",
            "земля": "земл", "марса": "марс", "VENUS": "venus",
            "NGC1300": "ngc1300", "руки": "рук", "путь": "пут",
        }
        inputs, expected = [], []
        for group, stem in groups.items():
            for word in group.split():
                inputs.append(word)
                expected.append(stem)
        result = run("ir_stem", ["--profile", "stem-ru-v1"], ("\n".join(inputs)).encode())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode().splitlines(), expected)

    def test_base_and_stem_cli_errors(self):
        result = run("ir_stem", ["--profile", "base-v1"], "ЁЛКА\r\nA320\n".encode())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.decode(), "елка\na320\n")
        for data in (b"two words\n", b"\n", b"word!\n", b"\xff\n"):
            result = run("ir_stem", ["--profile", "stem-ru-v1"], data)
            self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(run("ir_stem", ["--profile", "other"]).returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
