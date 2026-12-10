"""Ручные golden английского стеммера и его реальный путь индекс→запрос."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from make_fixtures import write_corpus

BIN = Path(os.environ.get("IR_BIN", "bin")).resolve()


def invoke(program, *arguments, data=""):
    return subprocess.run([str(BIN / program), *map(str, arguments)], input=data,
                          text=True, encoding="utf-8", capture_output=True, timeout=60)


class EnglishStemTests(unittest.TestCase):
    def stem(self, pairs):
        result = invoke("ir_stem", "--profile", "stem-en-v1", data="\n".join(pairs) + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), list(pairs.values()))

    def test_en01_all_rule_stages_golden(self):
        # Expected are final stems derived by hand, not intermediate rule examples.
        self.stem({
            "caresses": "caress", "ponies": "poni", "ties": "ti", "caress": "caress", "cats": "cat",
            "feed": "feed", "agreed": "agre", "plastered": "plaster", "bled": "bled", "motoring": "motor",
            "sing": "sing", "conflated": "conflat", "troubled": "troubl", "sized": "size", "hopping": "hop",
            "tanned": "tan", "falling": "fall", "hissing": "hiss", "fizzed": "fizz", "failing": "fail",
            "filing": "file", "happy": "happi", "sky": "sky", "relational": "relat", "conditional": "condit",
            "rational": "ration", "valenci": "valenc", "hesitanci": "hesit", "digitizer": "digit",
            "conformabli": "conform", "radicalli": "radic", "differentli": "differ", "vileli": "vile",
            "analogousli": "analog", "vietnamization": "vietnam", "predication": "predic", "operator": "oper",
            "feudalism": "feudal", "decisiveness": "decis", "hopefulness": "hope", "callousness": "callous",
            "formaliti": "formal", "sensitiviti": "sensit", "sensibiliti": "sensibl", "triplicate": "triplic",
            "formative": "form", "formalize": "formal", "electriciti": "electr", "electrical": "electr",
            "hopeful": "hope", "goodness": "good", "revival": "reviv", "allowance": "allow", "inference": "infer",
            "airliner": "airlin", "gyroscopic": "gyroscop", "adjustable": "adjust", "defensible": "defens",
            "irritant": "irrit", "replacement": "replac", "adjustment": "adjust", "dependent": "depend",
            "adoption": "adopt", "homologou": "homolog", "communism": "commun", "activate": "activ",
            "angulariti": "angular", "homologous": "homolog", "effective": "effect", "bowdlerize": "bowdler",
            "probate": "probat", "rate": "rate", "cease": "ceas", "controll": "control", "roll": "roll",
        })

    def test_en02_biomedical_forms_and_known_misses(self):
        self.stem({
            "connect": "connect", "connected": "connect", "connecting": "connect", "connection": "connect",
            "connections": "connect", "activate": "activ", "activated": "activ", "activating": "activ",
            "activation": "activ", "activations": "activ", "immune": "immun", "immunity": "immun",
            "patient": "patient", "patients": "patient", "cancer": "cancer", "cancers": "cancer",
            "treatment": "treatment", "treatments": "treatment", "therapy": "therapi", "therapies": "therapi",
            "children": "children", "child": "child", "mice": "mice", "mouse": "mous",
            "immunology": "immunologi", "immunological": "immunolog",
        })

    def test_en03_short_mixed_case_and_y(self):
        self.stem({"A": "a", "IS": "is", "AS": "as", "BY": "by", "Y": "y", "YY": "yy",
                   "SKY": "sky", "TOY": "toi", "crying": "cry", "enjoy": "enjoi",
                   "TNF123": "tnf123", "IL6": "il6", "COVID19": "covid19", "123": "123",
                   "cancerы": "cancerы", "Клетки": "клетки", "ЁЖ": "еж", "PATIENTS": "patient"})
        word = "y" * 10000
        self.stem({word: word[:-1] + "i"})

    def test_en04_old_profile_bytes_and_canonical_new_profile(self):
        expected = {"base-v1": "8bde39498f7794bbf8da9d094b3604c6c61d0427b13c286f00618b285dc802f2",
                    "stem-ru-v1": "1c2c975c7bf23f6d15aa4ab97c797928de28dd4c18cd8693dcca369255679ff4"}
        for name, sha in expected.items():
            self.assertEqual(hashlib.sha256(Path(f"config/{name}.json").read_bytes()).hexdigest(), sha)
        raw = Path("config/stem-en-v1.json").read_bytes()
        value = json.loads(raw)
        self.assertEqual(raw, (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode())
        self.assertEqual(value["yo"], "е")

    def test_en05_profile_digest_index_search_and_mixing(self):
        with tempfile.TemporaryDirectory(prefix="ir-stem-en-") as temporary:
            root = Path(temporary)
            sha = write_corpus([
                {"title": "Connections", "body": "activated cancer patients IL6", "source": "fixture-a"},
                {"title": "Connecting", "body": "activation cancers patient IL6", "source": "fixture-b"},
                {"title": "Control", "body": "connectionless therapy", "source": "fixture-a"},
            ], root / "snapshot")
            for profile in ("base-v1", "stem-en-v1"):
                result = invoke("ir_index", "--corpus", root / "snapshot/corpus.bin", "--snapshot-sha", sha,
                                "--profile", profile, "--memory-mib", 1, "--out", root / profile)
                self.assertEqual(result.returncode, 0, result.stderr)
                result = invoke("ir_inspect", "--index", root / profile, "--verify")
                self.assertEqual(result.returncode, 0, result.stderr)
            for query in ("connect", "CONNECTIONS", "connecting", "activated patients", "activation patient", "IL6"):
                result = invoke("ir_search", "--index", root / "stem-en-v1", data=query + "\n")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("OK\t2\n", result.stdout)
                ids = [int(line.split("\t")[1]) for line in result.stdout.splitlines() if line.startswith("DOC\t")]
                self.assertEqual(ids, [1, 2], query)
            result = invoke("ir_search", "--index", root / "base-v1", data="connect\n")
            self.assertIn("OK\t0\n", result.stdout)
            expected_digest = hashlib.sha256(Path("config/stem-en-v1.json").read_bytes()).digest()
            for name in ("dict.bin", "docs.bin", "postings.bin"):
                self.assertEqual((root / "stem-en-v1" / name).read_bytes()[56:88], expected_digest)
            shutil.copyfile(root / "base-v1/docs.bin", root / "stem-en-v1/docs.bin")
            result = invoke("ir_inspect", "--index", root / "stem-en-v1", "--verify")
            self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
