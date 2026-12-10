"""Аудит ссылок на абзацы агентской разметки; не определяет релевантность."""
import argparse
import hashlib
import json
from pathlib import Path
import struct


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    labels = json.loads(args.labels.read_text(encoding="utf-8"))
    with args.corpus.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != labels["snapshot_sha256"]:
            raise ValueError("SHA корпуса отличается от разметки")
        stream.seek(0)
        magic, version, header, count, reserved = struct.unpack("<8sIIQQ", stream.read(32))
        if (magic, version, header, reserved) != (b"IRCORP01", 1, 32, 0):
            raise ValueError("Неверный заголовок корпуса")
        documents = {}
        for expected_id in range(1, count + 1):
            doc_id, title, url, source, text = struct.unpack("<IIIIQ", stream.read(24))
            if doc_id != expected_id:
                raise ValueError("Нарушена последовательность ID")
            stream.read(title)
            address = stream.read(url).decode("utf-8", "strict")
            stream.read(source)
            paragraphs = [line.strip() for line in stream.read(text).decode("utf-8", "strict").splitlines() if line.strip()]
            documents[doc_id] = (address, paragraphs)
        if stream.read(1):
            raise ValueError("Лишние данные корпуса")
    checked = 0
    for row in labels["labels"]:
        address, paragraphs = documents[row["doc_id"]]
        evidence = row["evidence"]
        if address != evidence["url"]:
            raise ValueError("URL доказательства отличается от корпуса")
        if set(map(str, evidence["paragraphs"])) != evidence["paragraph_sha256"].keys():
            raise ValueError("Не всем указанным абзацам соответствует хеш")
        for number in evidence["paragraphs"]:
            if not 1 <= number <= len(paragraphs):
                raise ValueError("Номер абзаца вне статьи")
            actual = hashlib.sha256(paragraphs[number - 1].encode("utf-8")).hexdigest()
            if actual != evidence["paragraph_sha256"][str(number)]:
                raise ValueError("SHA абзаца отличается от доказательства")
            checked += 1
    result = {"snapshot_sha256": digest, "pairs": len(labels["labels"]), "paragraph_references_verified": checked,
              "assessor": labels.get("assessor"), "relevance_independently_verified": False,
              "note": "Проверены существование абзацев и их точные хеши; смысловые метки остаются оценкой агента и требуют проверки человеком."}
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
