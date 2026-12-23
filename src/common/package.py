"""Семь комплектов исходников с общим отчётом и корпусом."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from reports import LABS, REPORT_PDF, completed_runs

SNAPSHOT_FILES = {"corpus.bin", "documents.jsonl", "rejections.jsonl", "source.sqlite", "exclusions.json", "source.sqlite.frozen.json"}


def stream_sha256(stream):
    sha = hashlib.sha256()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        sha.update(block)
        size += len(block)
    return {"bytes": size, "sha256": sha.hexdigest()}


def snapshot_kind(manifest):
    if manifest.get("synthetic_document_count"):
        return "mixed"
    return "full" if manifest["full_corpus"] else "pilot"


def checked_snapshot_files(snapshot):
    """Проверяет только фиксированный набор файлов; SQLite не открывается писателем."""
    snapshot = Path(snapshot)
    if not snapshot.is_dir() or snapshot.is_symlink():
        raise ValueError("Нужна обычная готовая папка снимка")
    manifest_path = snapshot / "manifest.json"
    if manifest_path.is_symlink() or manifest_path.stat().st_size > 1024 * 1024:
        raise ValueError("Недопустимый manifest снимка")
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    declared = manifest.get("sha256")
    required = SNAPSHOT_FILES - {"exclusions.json", "source.sqlite.frozen.json"}
    mongo = manifest.get("raw_storage") == "mongodb"
    if mongo:
        required = {"corpus.bin", "documents.jsonl", "rejections.jsonl", "exclusions.json"}
        if manifest.get("raw_database") is not None or not isinstance(declared, dict) or set(declared) != required:
            raise ValueError("некорректный набор файлов MongoDB")
    if not isinstance(declared, dict) or not required <= declared.keys() or not declared.keys() <= SNAPSHOT_FILES:
        raise ValueError("SHA-256 manifest разрешает только corpus.bin/documents.jsonl/rejections.jsonl/source.sqlite/exclusions.json")
    if not mongo and manifest.get("raw_database", "source.sqlite") != "source.sqlite":
        raise ValueError("Недопустимое имя сырой БД в manifest")
    if manifest.get("exclusions") not in (None, "exclusions.json"):
        raise ValueError("Недопустимое имя exclusions в manifest")
    if manifest.get("exclusions") and "exclusions.json" not in declared:
        raise ValueError("Заявленный exclusions.json отсутствует в таблице SHA-256")
    if (snapshot / "exclusions.json").exists() and "exclusions.json" not in declared:
        raise ValueError("exclusions.json существует без SHA-256; старый снимок не менять, требуется проверенный manifest")
    count = manifest.get("document_count")
    full = manifest.get("full_corpus")
    source_counts = manifest.get("sources")
    if type(count) is not int or count <= 0 or type(full) is not bool or manifest.get("version") != 1:
        raise ValueError("Недопустимые версия, document_count или full_corpus снимка")
    if not isinstance(source_counts, dict) or any(type(value) is not int or value <= 0 for value in source_counts.values()) or sum(source_counts.values()) != count:
        raise ValueError("Не согласованы числа документов по источникам")
    synthetic = source_counts.get("synthetic-biomed", 0)
    if synthetic and (full or manifest.get("synthetic_document_count") != synthetic or
                      manifest.get("original_document_count") != count - synthetic):
        raise ValueError("Не согласованы числа документов смешанного снимка")
    minimum = manifest.get("minimum_body_words", 0)
    if type(minimum) is not int or minimum < 0:
        raise ValueError("Недопустимый порог длины снимка")
    body_words = manifest.get("body_words", {})
    body_minimum = body_words.get("min", 0) if isinstance(body_words, dict) else 0
    if full and (not 30000 <= count <= 50000 or len(source_counts) < 2 or minimum < 2000 or type(body_minimum) is not int or body_minimum < 2000):
        raise ValueError("full_corpus=true не подтверждён объёмом, источниками и длинами manifest")
    records = {}
    for name, expected in declared.items():
        path = snapshot / name
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected) or not path.is_file() or path.is_symlink():
            raise ValueError("Некорректный файл/хеш снимка: " + name)
        with path.open("rb") as stream:
            records[name] = stream_sha256(stream)
        if records[name]["sha256"] != expected:
            raise ValueError("SHA-256 снимка не совпадает: " + name)
    if manifest.get("snapshot_sha256") != records["corpus.bin"]["sha256"]:
        raise ValueError("snapshot_sha256 не совпадает с corpus.bin")
    with (snapshot / "corpus.bin").open("rb") as stream:
        header = stream.read(32)
    if len(header) != 32 or struct.unpack("<8sIIQQ", header) != (b"IRCORP01", 1, 32, count, 0):
        raise ValueError("Заголовок corpus.bin не соответствует manifest")
    if not mongo:
        with (snapshot / "source.sqlite").open("rb") as stream:
            if stream.read(16) != b"SQLite format 3\x00":
                raise ValueError("source.sqlite не имеет заголовка SQLite")
    records["manifest.json"] = {"bytes": len(manifest_bytes), "sha256": hashlib.sha256(manifest_bytes).hexdigest()}
    return manifest, records, manifest_bytes


def verify_snapshot_zip(archive, expected, snapshot_sha, manifest_sha):
    """CRC и SHA каждого члена проверяются потоками; большой SQLite не попадает в RAM."""
    with zipfile.ZipFile(archive) as check:
        package_name = "data/package-manifest.json"
        if check.getinfo(package_name).file_size > 2 * 1024 * 1024:
            raise ValueError("Слишком большой package manifest")
        saved = json.loads(check.read(package_name))
        if saved.get("snapshot_sha256") != snapshot_sha or saved.get("snapshot_manifest_sha256") != manifest_sha or saved.get("files") != expected:
            raise ValueError("Готовый архив относится к другим данным; перезапись запрещена")
        source_manifest_name = next(name for name in expected if name.endswith("/manifest.json"))
        if check.getinfo(source_manifest_name).file_size > 1024 * 1024:
            raise ValueError("Слишком большой исходный manifest")
        source_manifest = json.loads(check.read(source_manifest_name))
        for key in ("full_corpus", "document_count", "sources", "extraction_version"):
            if saved.get(key) != source_manifest.get(key):
                raise ValueError("Метаданные архива не совпадают с manifest снимка: " + key)
        if type(saved.get("full_corpus")) is not bool or saved.get("kind") != snapshot_kind(source_manifest):
            raise ValueError("Неверная маркировка архива корпуса")
        names = check.namelist()
        if len(names) != len(set(names)) or set(names) != set(expected) | {package_name}:
            raise ValueError("Неожиданные/повторные файлы в архиве данных")
        for name, record in expected.items():
            if check.getinfo(name).file_size != record["bytes"]:
                raise ValueError("Неверный размер в архиве данных: " + name)
            with check.open(name) as stream:
                if stream_sha256(stream) != record:
                    raise ValueError("Неверный SHA-256 в архиве данных: " + name)
        # testzip читает внутренними блоками и независимо проверяет CRC всех членов.
        if check.testzip() is not None:
            raise ValueError("Неверный CRC архива данных")
    return saved


def package_snapshot(snapshot, destination, versions):
    snapshot = Path(snapshot)
    destination = Path(destination)
    manifest, source_records, manifest_bytes = checked_snapshot_files(snapshot)
    sha = manifest["snapshot_sha256"]
    kind = snapshot_kind(manifest)
    archive = destination / f"corpus-{kind}-{sha}.zip"
    prefix = f"data/snapshots/{snapshot.name}/"
    expected = {prefix + name: record for name, record in source_records.items()}
    exclusions = "exclusions.json" in source_records
    exclusions_option = " --exclusions COPY/exclusions.json" if exclusions else ""
    extraction = manifest.get("extraction_version")
    version_option = f" --extraction-version {extraction}" if extraction in ("biomed-html-v5", "biomed-html-v6") else ""
    caveat = "" if exclusions else "В старом снимке exclusions.json отсутствует. Для точного повторного отбора требуется историческая версия конфигурации; современный список исключений не восстанавливает её автоматически.\n"
    description = {
        "full": "Это полный корпус по проверенным полям manifest; итоговая приёмка проверяется отдельно.",
        "pilot": "Это пилотный снимок. Целевой объём полного корпуса — 30–50 тысяч пригодных статей.",
        "mixed": "Снимок содержит оригинальные и сгенерированные документы. Их числа указаны в manifest.json.",
    }[kind]
    readme = f"""# Общий комплект данных: {kind}

Снимок: {snapshot.name}; corpus.bin SHA-256: {sha}.
Версия формата: {manifest['version']}; извлечение: {manifest.get('extraction_version', 'не указано')}.
Документов: {manifest['document_count']}; full_corpus={manifest['full_corpus']}.
{description}

Распаковать этот ZIP один раз в корень общего проекта рядом с Makefile.
Восстановится data/snapshots/{snapshot.name}/ с исходными именами файлов.
Проверить SHA-256 каждого файла по сохранённому manifest.json и package-manifest.json.
Исходные байты SQLite/HTML включены в source.sqlite; сеть для повторного индексирования не нужна.
Не открывать готовую source.sqlite на запись и не изменять готовый снимок.

Для повторной индексации:

    make pipeline SNAPSHOT=data/snapshots/{snapshot.name}

Для повторного экспорта из сырых данных сначала сделать отдельную КОПИЮ исходной SQLite и exclusions вне готового снимка.
Использовать ту же extraction_version из исходников и новый отсутствующий каталог назначения:

    .venv/bin/python src/lab01_corpus/export.py --db COPY/source.sqlite --out data/snapshots/{snapshot.name}-restored --min-words {manifest.get('minimum_body_words', 0)}{exclusions_option}{version_option}

COPY — отдельный рабочий каталог, путь заменить на фактический. Готовый снимок не перезаписывается.
Сверить corpus.bin нового экспорта с исходным snapshot_sha256; времена/manifest могут отличаться.
{caveat}
Архив данных не размножается внутри семи кодовых ZIP. Данные и исходники передачи связаны версиями и SHA-256.
Никакой публикации сервиса или отправки преподавателю эта упаковка не выполняет.
""".encode("utf-8")
    if manifest.get("raw_storage") == "mongodb":
        readme = f"""# Экспорт MongoDB

Распаковать в корень проекта. SHA-256 corpus.bin — {sha}.
Для индексации выполнить make pipeline SNAPSHOT=data/snapshots/{snapshot.name}.
HTML остаётся в исходной MongoDB. Архив содержит только снимок для вычислений.
Для повторного экспорта использовать --mongo-config и --decisions по инструкции README.md.
""".encode("utf-8")
    readme_name = "data/README-restore.md"
    expected[readme_name] = {"bytes": len(readme), "sha256": hashlib.sha256(readme).hexdigest()}
    manifest_sha = source_records["manifest.json"]["sha256"]
    metadata = {"schema": 1, "snapshot_name": snapshot.name, "snapshot_sha256": sha,
                "snapshot_manifest_sha256": manifest_sha, "full_corpus": manifest["full_corpus"], "kind": kind,
                "document_count": manifest["document_count"], "sources": manifest["sources"],
                "extraction_version": manifest.get("extraction_version"), "versions": versions,
                "files": expected, "created_utc": datetime.now(timezone.utc).isoformat()}
    destination.mkdir(parents=True, exist_ok=True)
    reused = archive.exists()
    if reused:
        verify_snapshot_zip(archive, expected, sha, manifest_sha)
    else:
        descriptor, temporary_name = tempfile.mkstemp(prefix=archive.name + ".tmp-", dir=destination)
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as output:
                for name, record in source_records.items():
                    with output.open(prefix + name, "w", force_zip64=True) as outgoing:
                        if name == "manifest.json":
                            outgoing.write(manifest_bytes)
                        else:
                            with (snapshot / name).open("rb") as incoming:
                                sha_check = hashlib.sha256()
                                size = 0
                                for block in iter(lambda: incoming.read(1024 * 1024), b""):
                                    outgoing.write(block)
                                    sha_check.update(block)
                                    size += len(block)
                            if {"bytes": size, "sha256": sha_check.hexdigest()} != record:
                                raise ValueError("Файл снимка изменился во время упаковки: " + name)
                output.writestr(readme_name, readme)
                output.writestr("data/package-manifest.json", json.dumps(metadata, ensure_ascii=False, indent=2) + "\n")
            verify_snapshot_zip(temporary, expected, sha, manifest_sha)
            with temporary.open("rb") as stream:
                os.fsync(stream.fileno())
            try:
                # link публикует целый проверенный ZIP без замены существующего имени.
                os.link(temporary, archive)
            except FileExistsError:
                verify_snapshot_zip(archive, expected, sha, manifest_sha)
                reused = True
        finally:
            temporary.unlink(missing_ok=True)
    result = {"path": str(archive), "bytes": archive.stat().st_size, "sha256": digest(archive),
              "snapshot_sha256": sha, "snapshot_manifest_sha256": manifest_sha,
              "full_corpus": manifest["full_corpus"], "kind": kind, "reused": reused,
              "zip_and_content_verified": True, "streaming_verification": True}
    print(f"Общие данные: {archive}; {kind}, full_corpus={manifest['full_corpus']}, CRC/SHA проверены, reuse={reused}")
    return result


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def version(command):
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    return result.stdout.splitlines()[0] if result.returncode == 0 and result.stdout else "недоступно"


def source_files():
    files = set()
    for name in ("Makefile", "requirements.txt", "requirements-lock.txt", "README.md", "AGENTS.md", ".gitignore"):
        path = Path(name)
        if path.is_file():
            files.add(path)
    for name in ("src", "tests", "tools", "config", "docs"):
        for path in Path(name).rglob("*"):
            if path.is_file() and not path.is_symlink() and "__pycache__" not in path.parts and "lessons" not in path.parts:
                if path.suffix not in (".pyc", ".pdf", ".sqlite", ".lock"):
                    files.add(path)
    # Реквизиты и исходный шаблон нужны для воспроизводимого make reports.
    files.update(path for path in Path("report_pattern").rglob("*") if path.is_file() and path.suffix != ".pdf")
    return files


def artifacts():
    files, skipped = [], []
    roots = [Path(root) for root in ("artifacts/tests", "artifacts/lab03", "artifacts/lab05", "artifacts/reports", "artifacts/screenshots", "artifacts/quality", "artifacts/environment")]
    roots.extend(path.parent for kind in ("benchmark", "pipeline") for path, _ in completed_runs(kind))
    for root in roots:
        for path in root.rglob("*"):
            if not path.is_file() or path.is_symlink() or path.suffix not in (".log", ".txt", ".html", ".tsv", ".json", ".png", ".svg", ".stdout", ".stderr"):
                continue
            if path.stat().st_size <= 20 * 1024 * 1024:
                files.append(path)
            else:
                skipped.append(str(path))
    for name in ("summary.json", "documents.json", "source-checks.json"):
        path = Path("artifacts/corpus/pilot") / name
        if path.is_file() and path.stat().st_size <= 20 * 1024 * 1024:
            files.append(path)
    for name in ("summary.json", "manual-review.json", "audit.json", "mdpi-candidates.json", "frontiers-candidates.json"):
        path = Path("artifacts/corpus/biomed-pilot") / name
        if path.is_file():
            files.append(path)
    for name in ("network.log", "export.json"):
        path = Path("artifacts/corpus/biomed-smoke") / name
        if path.is_file():
            files.append(path)
    return files, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("artifacts/packages"))
    parser.add_argument("--snapshot", type=Path, help="Дополнительно один общий ZIP готового снимка, без дублирования в семи ЛР")
    args = parser.parse_args()
    report_manifest_path = Path("artifacts/reports/manifest.json")
    if not report_manifest_path.exists():
        raise SystemExit("Сначала выполните make reports: проверенные PDF и manifest отсутствуют")
    report_manifest = json.loads(report_manifest_path.read_text(encoding="utf-8"))
    shared = source_files()
    if not Path("Makefile").is_file() or not Path("requirements.txt").is_file():
        raise SystemExit("Нет Makefile или requirements.txt; комплект невоспроизводим")
    if not any(Path("artifacts/tests").glob("*.log")):
        raise SystemExit("Нет фактического журнала проверок")
    extra, skipped = artifacts()
    shared.update(extra)
    # Все исходные разделы нужны make reports после распаковки.
    shared.update(Path("reports/figures").glob("*.png"))
    for lab in LABS:
        for name in ("report.md", "README-run.md"):
            shared.add(Path("reports") / ("lab" + lab) / name)
    # Все семь комплектов используют одну зафиксированную копию байтов файлов.
    # Это также исключает рассогласование digest/ZIP при параллельном редактировании.
    combined_report = report_manifest.get("combined_report", {}).get("files", {}).get(REPORT_PDF.as_posix())
    if not combined_report or not REPORT_PDF.is_file() or digest(REPORT_PDF) != combined_report["sha256"]:
        raise SystemExit("Общий PDF отсутствует или изменён после проверки. Повторите make reports")
    report_reference = {"path": REPORT_PDF.as_posix(), "sha256": combined_report["sha256"]}
    captured = {path: path.read_bytes() for path in shared}
    versions = {"python": sys.version, "os": platform.platform(), "compiler": version(["g++", "--version"]),
                "packages": subprocess.run([sys.executable, "-m", "pip", "freeze"], text=True, capture_output=True, check=True).stdout.splitlines()}
    args.out.mkdir(parents=True, exist_ok=True)
    result = {"created_utc": datetime.now(timezone.utc).isoformat(), "complete_acceptance": report_manifest.get("complete_acceptance", False),
              "shared_report": report_reference, "packages": {}}
    if args.snapshot is not None:
        try:
            result["snapshot_archive"] = package_snapshot(args.snapshot, args.out, versions)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
            raise SystemExit("Общий архив данных не создан/не заменён: " + str(error)) from error
    restore = """# Восстановление комплекта

Архив содержит общее дерево проекта и исходники всех зависимостей лабораторной.
Развернуть в отдельный каталог, перейти в project, использовать существующие Linux/WSL инструменты.

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    make all
    make test

Локальные тесты работают без интернета после установки зависимостей. Компоненты системы и глобальный PATH не менять.
Для отчётов нужны DejaVuSans/DejaVuSansMono и pdflatex с поддержкой кириллицы. Пакеты для Ubuntu перечислены в README.md.
Единый PDF по всем работам передаётся отдельно. Путь и SHA-256 записаны в package-manifest.json.

Общий корпус, сырые HTML/SQLite и бинарные индексы в эти семь архивов не входят.
Они передаются один раз отдельным комплектом данных вместе с manifest/SHA-256.
Для восстановления без повторной выкачки поместить согласованный снимок в data/snapshots/S1,
проверить manifest, затем выполнить make pipeline SNAPSHOT=data/snapshots/S1.
Альтернатива: экспортировать новый снимок из сохранённой сырой SQLite согласно README-run ЛР01.

Состояние проекта, ограничения и команды продолжения: docs/specs/README.md и docs/specs/runs.md.
Сам архив не означает, что полный корпус и все критерии приёмки уже готовы.
Пересборка reports/package не выполняет публикацию и не отправляет материалы преподавателю.
"""
    files = sorted(shared)
    for lab in LABS:
        manifest = {"lab": lab, "complete_acceptance": result["complete_acceptance"], "versions": versions,
                    "shared_report": report_reference,
                    "shared_corpus_included": False, "excluded_large_artifacts": skipped,
                    "files": {str(path): {"bytes": len(captured[path]), "sha256": hashlib.sha256(captured[path]).hexdigest()} for path in files}}
        if "snapshot_archive" in result:
            manifest["shared_snapshot_archive"] = result["snapshot_archive"]
        readme_bytes = restore.encode("utf-8")
        manifest["files"]["README-restore.md"] = {"bytes": len(readme_bytes), "sha256": hashlib.sha256(readme_bytes).hexdigest()}
        archive = args.out / ("lab" + lab + ".zip")
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
            for path in files:
                output.writestr("project/" + path.as_posix(), captured[path])
            output.writestr("project/README-restore.md", readme_bytes)
            output.writestr("project/package-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        with zipfile.ZipFile(archive) as check:
            if check.testzip() is not None:
                raise ValueError("Повреждённый архив: " + str(archive))
            saved = json.loads(check.read("project/package-manifest.json"))
            for name, record in saved["files"].items():
                content = check.read("project/" + name)
                if len(content) != record["bytes"] or hashlib.sha256(content).hexdigest() != record["sha256"]:
                    raise ValueError("Неверный SHA-256 в архиве: " + name)
        result["packages"][lab] = {"path": str(archive), "bytes": archive.stat().st_size, "sha256": digest(archive), "files": len(files), "zip_and_content_verified": True}
        print(f"ЛР{lab}: {archive}, содержимое/SHA-256 проверены; полная приёмка={result['complete_acceptance']}")
    (args.out / "manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
