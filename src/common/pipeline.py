"""Последовательный конвейер по проверенному неизменяемому снимку."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def checked_snapshot(directory):
    if not directory:
        raise ValueError("нужен SNAPSHOT=путь/к/снимку; полного снимка по умолчанию нет")
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    with (directory / "corpus.bin").open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != manifest["snapshot_sha256"]:
        raise ValueError("SHA-256 корпуса не совпадает с manifest")
    if manifest["document_count"] <= 0:
        raise ValueError("пустой корпус не допускается")
    stem_profile(manifest)
    return directory, manifest, digest


def stem_profile(manifest):
    profile = manifest.get("stem_profile", "stem-en-v1" if manifest.get("language") == "en" else "stem-ru-v1")
    if profile not in ("stem-ru-v1", "stem-en-v1"):
        raise ValueError("неподдержанный stem_profile снимка")
    return profile


def evaluation_queries(manifest):
    return Path("config/evaluation-queries-biomed.json" if manifest.get("language") == "en" else "config/evaluation-queries.json")


def run(command, directory, name, data=None):
    result = subprocess.run(list(map(str, command)), input=data, text=True, encoding="utf-8", capture_output=True)
    (directory / (name + ".stdout")).write_text(result.stdout, encoding="utf-8")
    (directory / (name + ".stderr")).write_text(result.stderr, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"{command[0]} завершился с кодом {result.returncode}: {result.stderr[-1000:]}")
    return result


def validate_outputs(destination, source_manifest, digest):
    with (destination / "tokenization.tsv").open(encoding="utf-8", newline="") as stream:
        statistics = {row["metric"]: row["value"] for row in csv.DictReader(stream, delimiter="\t")}
    with (destination / "frequencies.tsv").open(encoding="utf-8", newline="") as stream:
        frequencies = list(csv.DictReader(stream, delimiter="\t"))
    token_count = int(statistics["tokens"])
    text_bytes = int(statistics["text_bytes"])
    if int(statistics["documents"]) != source_manifest["document_count"]:
        raise ValueError("число документов токенизатора отличается от снимка")
    if "text_bytes" in source_manifest and text_bytes != source_manifest["text_bytes"]:
        raise ValueError("объём text токенизатора отличается от снимка")
    if sum(int(row["cf"]) for row in frequencies) != token_count:
        raise ValueError("сумма cf не совпадает с числом токенов")
    if token_count and abs(sum(float(row["relative_frequency"]) for row in frequencies) - 1) > 1e-5:
        raise ValueError("относительные частоты не нормированы")
    for profile in ("base-v1", stem_profile(source_manifest)):
        index = json.loads((destination / profile / "manifest.json").read_text(encoding="utf-8"))
        if (index["snapshot_sha256"] != digest or index["profile"] != profile or
                index["documents"] != source_manifest["document_count"] or index["tokens"] != token_count or
                index["text_bytes"] != text_bytes):
            raise ValueError("статистика индекса не согласуется со снимком и токенизатором")
        if profile == "base-v1" and index["terms"] != len(frequencies):
            raise ValueError("словарь base-индекса отличается от словаря частот")
    return {"documents": int(statistics["documents"]), "tokens": token_count, "text_bytes": text_bytes,
            "base_terms": len(frequencies), "sum_cf_equals_tokens": True, "index_statistics_match": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--out", default="artifacts/pipeline")
    args = parser.parse_args()
    try:
        snapshot, source_manifest, digest = checked_snapshot(args.snapshot)
        destination = Path(args.out) / digest
        if destination.exists():
            raise ValueError(f"результат уже существует: {destination}; задайте новый --out")
        destination.mkdir(parents=True)
        corpus = snapshot / "corpus.bin"
        run(["bin/ir_tokenize", "--corpus", corpus, "--stats", destination / "tokenization.tsv"], destination, "tokenize")
        run(["bin/ir_freq", "--corpus", corpus, "--profile", "base-v1", "--out", destination / "frequencies.tsv"], destination, "freq")
        run([sys.executable, "src/lab05_zipf/plot.py", "--frequencies", destination / "frequencies.tsv", "--out", destination / "zipf"], destination, "plot")
        query_path = evaluation_queries(source_manifest)
        queries = json.loads(query_path.read_text(encoding="utf-8"))
        text = "\n".join(row["query"] for row in queries) + "\n"
        for profile in ("base-v1", stem_profile(source_manifest)):
            index = destination / profile
            run(["bin/ir_index", "--corpus", corpus, "--snapshot-sha", digest, "--profile", profile,
                 "--memory-mib", "256", "--out", index], destination, "index-" + profile)
            run(["bin/ir_inspect", "--index", index, "--verify"], destination, "verify-" + profile)
            run(["bin/ir_search", "--index", index], destination, "search-" + profile, text)
            run(["bin/ir_search", "--index", index, "--limit", "5"], destination, "pool-" + profile, text)
        validation = validate_outputs(destination, source_manifest, digest)
        hashes = {}
        for path in sorted(destination.rglob("*")):
            if path.is_file():
                with path.open("rb") as stream:
                    hashes[str(path.relative_to(destination))] = hashlib.file_digest(stream, "sha256").hexdigest()
        manifest = {"created_utc": datetime.now(timezone.utc).isoformat(), "snapshot_sha256": digest,
                    "source_snapshot": str(snapshot), "document_count": source_manifest["document_count"],
                    "stem_profile": stem_profile(source_manifest), "language": source_manifest.get("language", "ru"),
                    "queries_sha256": hashlib.sha256(query_path.read_bytes()).hexdigest(),
                    "full_corpus": source_manifest.get("full_corpus", False), "sha256": hashes, "validation": validation,
                    "quality": "P@5 не вычислен: требуется ручная разметка объединённого пула"}
        (destination / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Конвейер завершён: {destination}; full_corpus={manifest['full_corpus']}")
        return 0
    except (OSError, ValueError, KeyError, RuntimeError) as error:
        print(f"Ошибка конвейера: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
