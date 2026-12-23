"""Создание тестового корпуса по независимому описанию формата v1."""
import hashlib
import json
from pathlib import Path
import struct


def write_corpus(documents, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    with (destination / "corpus.bin").open("wb") as stream:
        stream.write(struct.pack("<8sIIQQ", b"IRCORP01", 1, 32, len(documents), 0))
        for number, document in enumerate(documents, 1):
            fields = [document["title"], document.get("url", f"https://fixture.invalid/{number:03}"),
                      document["source"], document["title"] + "\n" + document["body"]]
            fields = [field.encode("utf-8") for field in fields]
            stream.write(struct.pack("<IIIIQ", number, *(len(field) for field in fields)))
            stream.write(b"".join(fields))
    digest = hashlib.sha256((destination / "corpus.bin").read_bytes()).hexdigest()
    (destination / "manifest.json").write_text(json.dumps({"document_count": len(documents), "snapshot_sha256": digest}, indent=2), encoding="utf-8")
    return digest


if __name__ == "__main__":
    destination = Path("build/fixture")
    documents = json.loads(Path("tests/common/fixtures/documents.json").read_text(encoding="utf-8"))
    write_corpus(documents, destination)
    queries = json.loads(Path("tests/lab08/expected/queries.json").read_text(encoding="utf-8"))
    with (destination / "queries.tsv").open("w", encoding="utf-8") as stream:
        for query, ids in queries.items():
            print(query, *ids, sep="\t", file=stream)
