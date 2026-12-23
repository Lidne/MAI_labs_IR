"""Проверка HTTP-интерфейса и его согласованности с CLI."""
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from tests.common.make_fixtures import write_corpus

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
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)

    def test_page_boundaries_and_web(self):
        documents = [{"title": f'Общий <&> "{i}"', "body": "общий", "source": "test"} for i in range(101)]
        index = build(documents, self.path / "pages")
        result = invoke("ir_search", "--index", index, "--limit", 1, data="a ||\r\nобщий")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"^BEGIN\t1\nERROR\t2\t[^\n]+\nEND\n"
                                        r"BEGIN\t2\nOK\t101\nDOC\t1\t[^\n]+\nEND\n\Z")
        for offset in (0, 1, 49, 50, 51, 100, 101):
            result = invoke("ir_search", "--index", index, "--offset", offset, "--limit", 50, data="общий")
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = list(range(offset + 1, min(offset + 51, 102)))
            self.assertEqual(decode_blocks(result.stdout), [(["OK", "101"], expected)])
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
                with error.exception as response:
                    self.assertEqual(response.code, 400)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
