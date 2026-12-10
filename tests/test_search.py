"""Сценарии настоящего CLI и HTTP с независимыми множествами expected."""
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from make_fixtures import write_corpus

BIN = Path(os.environ.get("IR_BIN", "bin")).resolve()
WEB_PATH = Path("src/lab08_search/web.py").resolve()
spec = importlib.util.spec_from_file_location("ir_web", WEB_PATH)
web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web)


def invoke(name, *args, data=""):
    return subprocess.run([str(BIN / name), *map(str, args)], input=data, text=True,
                          encoding="utf-8", capture_output=True, timeout=60)


def build(documents, path, profile="base-v1"):
    digest = write_corpus(documents, path / "corpus")
    index = path / profile
    result = invoke("ir_index", "--corpus", path / "corpus/corpus.bin", "--snapshot-sha", digest,
                    "--profile", profile, "--memory-mib", "1", "--out", index)
    if result.returncode:
        raise AssertionError(result.stderr)
    return index


def decode_blocks(output):
    blocks = []
    for block in output.split("END\n")[:-1]:
        lines = block.splitlines()
        status = lines[1].split("\t")
        blocks.append((status, [int(line.split("\t")[1]) for line in lines[2:]]))
    return blocks


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name)
        docs = json.loads(Path("tests/fixtures/documents.json").read_text(encoding="utf-8"))
        cls.index = build(docs, cls.path / "six")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_golden_queries_and_errors(self):
        expected = json.loads(Path("tests/expected/queries.json").read_text(encoding="utf-8"))
        result = invoke("ir_search", "--index", self.index, data="\n".join(expected) + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        for (query, ids), (status, actual) in zip(expected.items(), decode_blocks(result.stdout), strict=True):
            self.assertEqual(status, ["OK", str(len(ids))], query)
            self.assertEqual(actual, ids, query)
        errors = ["a ||", "()", "a & b", "a | b", "(a", "!", "a)", "а" * 4097,
                  "!" * 129 + "a", "(" * 129 + "a" + ")" * 129, "a " * 4097]
        result = invoke("ir_search", "--index", self.index, data="\n".join(errors + ["руки"]) + "\n")
        blocks = decode_blocks(result.stdout)
        self.assertEqual(len(blocks), len(errors) + 1)
        for status, ids in blocks[:-1]:
            self.assertEqual(status[0], "ERROR")
            self.assertFalse(ids)
        self.assertEqual(blocks[-1][1], [3, 4])
        final = invoke("ir_search", "--index", self.index, data="  руки\t&& !ноги\r\nинститут")
        self.assertEqual([ids for _, ids in decode_blocks(final.stdout)], [[4], [2, 5]])

    def test_random_expression_oracle(self):
        rng = random.Random(7108)
        universe = set(range(1, 7))
        terms = {"автомобиль": {1, 2}, "руки": {3, 4}, "ноги": {3}, "институт": {2, 5}, "zzz": set()}

        def expression(depth):
            if not depth or rng.randrange(4) == 0:
                term = rng.choice(list(terms))
                return term, terms[term]
            if rng.randrange(3) == 0:
                query, values = expression(depth - 1)
                return f"!({query})", universe - values
            left, first = expression(depth - 1)
            right, second = expression(depth - 1)
            operator = rng.choice(["||", "&&", " "])
            return f"({left}){operator}({right})", first | second if operator == "||" else first & second

        cases = [expression(4) for _ in range(100)]
        result = invoke("ir_search", "--index", self.index, data="\n".join(q for q, _ in cases))
        self.assertEqual(result.returncode, 0, result.stderr)
        for (query, ids), (status, actual) in zip(cases, decode_blocks(result.stdout), strict=True):
            self.assertEqual(status, ["OK", str(len(ids))], query)
            self.assertEqual(actual, sorted(ids), query)

    def test_stem_shared_normalization(self):
        index = build([{"title": "РУКИ ЁЛКА", "body": "машинами", "source": "test"}], self.path / "stem", "stem-ru-v1")
        result = invoke("ir_search", "--index", index, data="рука\nелки\nмашина\n")
        self.assertEqual([ids for _, ids in decode_blocks(result.stdout)], [[1], [1], [1]])

    def test_page_boundaries_and_web(self):
        documents = [{"title": f'Общий <&> "{i}"', "body": "общий", "source": "test"} for i in range(101)]
        index = build(documents, self.path / "pages")
        server = web.ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        server.executable, server.index = str(BIN / "ir_search"), str(index)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            self.assertIn("<form", urlopen(base).read().decode())
            all_ids = []
            for page, count in enumerate([50, 50, 1]):
                response = urlopen(base + "/search?" + urlencode({"q": "общий", "page": page})).read().decode()
                ids = list(map(int, re.findall(r'data-doc-id="(\d+)"', response)))
                self.assertEqual(len(ids), count)
                self.assertEqual('rel="next"' in response, page < 2)
                self.assertIn("&lt;&amp;&gt; &quot;", response)
                all_ids.extend(ids)
                cli = invoke("ir_search", "--index", index, "--offset", page * 50, "--limit", 50, data="общий\n")
                self.assertEqual(decode_blocks(cli.stdout)[0], (["OK", "101"], ids))
            self.assertEqual(all_ids, list(range(1, 102)))
            for query in [{"q": "x\ny"}, {"q": "x\ry"}, {"q": "x", "page": "-1"},
                          {"page": "a"}, {"page": "9" * 30}, {"q": "а" * 4097}]:
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + "/search?" + urlencode(query))
                self.assertEqual(error.exception.code, 400)
            for size in [0, 1, 49, 50, 51, 100]:
                # CLI offsets check no overlap or truncation for every requested boundary.
                result = invoke("ir_search", "--index", index, "--offset", size, "--limit", 50, data="общий")
                self.assertEqual(decode_blocks(result.stdout)[0][1], list(range(size + 1, min(size + 50, 101) + 1)))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
