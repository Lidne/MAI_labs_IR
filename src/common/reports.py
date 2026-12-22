"""Обновление фактических результатов и сборка общего отчёта с кириллицей."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

LABS = ("01", "02", "03", "04", "05", "07", "08")
REPORT_TITLE = "Отчет по лабораторным курса инф. поиск"
REPORT_MARKDOWN = Path("reports") / (REPORT_TITLE + ".md")
REPORT_PDF = Path("reports") / (REPORT_TITLE + ".pdf")
REPORT_PATTERN = Path("report_pattern")
INVALIDATED_SNAPSHOTS = {"c98b36decbd8bef4d46c0c263a0ef588bc015e3a8480f0e3aa88e4621e3c9ca9"}


def completed_runs(kind):
    """Последний завершённый прогон каждого допустимого снимка, без временных папок."""
    marker = "manifest.json" if kind == "pipeline" else "results.json"
    selected = {}
    for root in sorted(Path("artifacts").glob(kind + "*")):
        if not root.is_dir():
            continue
        for path in root.glob("*/" + marker):
            metadata = json.loads(path.read_text(encoding="utf-8"))
            key = metadata.get("snapshot_sha256") if kind == "pipeline" else metadata.get("source_snapshot_sha256")
            if not key or key in INVALIDATED_SNAPSHOTS or metadata.get("status") == "failed":
                continue
            if kind == "pipeline" and not metadata.get("sha256"):
                continue
            if kind == "benchmark" and not metadata.get("results"):
                continue
            order = (metadata.get("created_utc", ""), str(path))
            if key not in selected or order > selected[key][0]:
                selected[key] = (order, path, metadata)
    return [(value[1], value[2]) for _, value in sorted(selected.items())]


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def identity():
    fields = {}
    for line in (REPORT_PATTERN / "me.txt").read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition(":")
        if separator:
            fields[key.strip().lower()] = value.strip()
    if not fields.get("фио") or not fields.get("группа"):
        raise ValueError("Не заполнены ФИО и группа в report_pattern/me.txt")
    return fields


def collect_results(snapshot, lab, pipelines, benchmarks, snapshot_hash):
    lines = ["## Фактические результаты и состояние приёмки", ""]
    manifest_path = snapshot / "manifest.json"
    full = False
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        count = manifest.get("document_count", 0)
        sources = manifest.get("sources", {})
        actual_hash = snapshot_hash
        full = (actual_hash not in INVALIDATED_SNAPSHOTS and manifest.get("full_corpus") is True and 30000 <= count <= 50000 and
                isinstance(sources, dict) and sum(value > 0 for value in sources.values()) >= 2 and
                manifest.get("minimum_body_words", 0) >= 2000 and
                actual_hash == manifest.get("snapshot_sha256"))
        lines.extend([f"Снимок: `{snapshot}`. Документов: {count}. Полный пригодный корпус по manifest и проверке SHA-256: {'да' if full else 'нет'}.", "", f"SHA-256 corpus.bin: `{actual_hash}`.", "", "| Поле manifest | Фактическое значение |", "|---|---|"])
        for key in ("sources", "minimum_body_words", "text_bytes", "raw_html_bytes"):
            if key in manifest:
                value = json.dumps(manifest[key], ensure_ascii=False, sort_keys=True)
                lines.append(f"| {key} | {value.replace('|', '&#124;')} |")
        lines.append("")
        if not full and manifest.get("language") == "en":
            lines.extend(["Расчётная цель полного сбора — 31 000 пригодных статей. "
                          "Для этого снимка выполнены функциональные проверки. "
                          "Замеры времени и P@5 для полного корпуса ожидают полного прогона.", ""])
    else:
        lines.extend([f"Полный снимок `{snapshot}` отсутствует. Замеры полного корпуса и соответствие объёму 30–50 тысяч документов не подтверждены.", ""])
    acceptance_path = Path("artifacts/acceptance.json")
    complete = False
    if acceptance_path.exists():
        acceptance = json.loads(acceptance_path.read_text(encoding="utf-8"))
        # Координатор фиксирует итоговую приёмку отдельно от наличия файла корпуса.
        complete = full and acceptance.get("all_requirements_verified") is True and acceptance.get("snapshot_sha256") == actual_hash
    lines.extend(["**ПРИЁМКА ПОДТВЕРЖДЕНА**" if complete else "**НЕПОЛНАЯ ПРИЁМКА.** Готовность программ и малых проверок не заменяет полный корпус, измерения, ручную оценку качества и итоговую проверку комплекта.", ""])
    pilot_path = Path("artifacts/corpus") / snapshot.name / "summary.json"
    if pilot_path.exists() and lab in ("01", "02"):
        pilot = json.loads(pilot_path.read_text(encoding="utf-8"))
        downloaded = pilot.get("documents", sum(record.get("downloaded", 0) for record in pilot.get("sources", {}).values()))
        lines.extend(["### Фактический пилот", "", f"Источник `{pilot_path}`; сохранено страниц в указанном исследовании: {downloaded}; timestamp: {pilot.get('timestamp', 'N/A')}. Это число HTML, а не приёмка корпуса; отдельные пилоты не суммируются без проверки объединённого снимка.", "",
                      "| Источник | Загружено | Извлечено | От 2000 слов | Медиана слов |", "|---|---|---|---|---|"])
        for source, record in pilot.get("sources", {}).items():
            lines.append(f"| {source} | {record.get('downloaded')} | {record.get('extracted')} | {record.get('length_bins', {}).get('>=2000', 0)} | {record.get('median_body_words', record.get('median_words'))} |")
        lines.extend(["", f"Зафиксировано ошибок/блокировок: {len(pilot.get('errors', []))}; подробности сохранены в JSON и журнале.", ""])
    logs = sorted(Path("artifacts/tests").glob("*.log"))
    if snapshot.name == "biomed-tested":
        logs = [path for path in logs if path.name in ("release.log", "sanitize.log", "biomed-pilot.log")]
    lines.extend(["### Журналы проверок", ""])
    if not logs:
        lines.append("Журналы сценарных проверок ещё отсутствуют.")
    else:
        lines.extend(["Итоги взяты из содержимого журналов; SHA-256 журналов хранится в комплекте. Имя файла не означает PASS.", "", "| Журнал | Последний явный итог | Сценарные группы |", "|---|---|---|"])
        for path in logs:
            text = path.read_text(encoding="utf-8", errors="replace")
            explicit = re.findall(r"(?m)^RESULT: (.+)$", text)
            unittest_result = re.findall(r"(?m)^(OK|FAILED.*)$", text)
            outcome = explicit[-1] if explicit else unittest_result[-1] if unittest_result else "явный итог отсутствует"
            counts = re.findall(r"Ran (\d+) tests?", text)
            lines.append(f"| {path.name} | {outcome} | {', '.join(counts) or 'N/A'} |")
        lines.append("")
    for path, metadata in pipelines:
        if lab in ("01", "02"):
            continue
        lines.extend(["", f"Конвейер `{path.parent}`: документов {metadata.get('document_count')}; full_corpus={metadata.get('full_corpus')}; источник `{metadata.get('source_snapshot')}`.", ""])
        if lab == "03":
            stats_path = path.parent / "tokenization.tsv"
            if stats_path.is_file():
                rows = [row.split("\t", 1) for row in stats_path.read_text(encoding="utf-8").splitlines()[1:] if "\t" in row]
                lines.extend(["| Метрика токенизации | Значение |", "|---|---|", *[f"| {key} | {value} |" for key, value in rows if key in ("documents", "tokens", "text_bytes", "mean_token_bytes", "mean_token_characters")], ""])
        if lab in ("04", "07", "08"):
            for verification in sorted(path.parent.glob("verify-*.stdout")):
                lines.extend([f"Реальный вывод `{verification.name}`:", "", "```text", *verification.read_text(encoding="utf-8").splitlines()[:12], "```", ""])
        if lab == "05":
            plots = sorted(path.parent.glob("zipf*.png"))
            if plots:
                lines.extend([f"![Частоты именно указанного выше малого/полного входа]({plots[-1].as_posix()})", ""])
    wanted = {"03": ("tokenize",), "04": ("index-base-v1", "index-stem-ru-v1", "index-stem-en-v1"), "05": ("freq",), "07": ("index-base-v1", "index-stem-ru-v1", "index-stem-en-v1"), "08": ("search", "web")}
    for path, measurements in benchmarks:
        if lab not in wanted:
            continue
        lines.extend(["", "### Реальные последовательные замеры", "", f"Источник: `{path}`; full_corpus={measurements.get('full_corpus')}; snapshot `{measurements.get('source_snapshot_sha256')}`.", "",
                      f"Среда: {measurements.get('os')}; {measurements.get('compiler')}. Флаги: {measurements.get('flags')}. Кэш: {measurements.get('cache')}.", "",
                      "Медианы трёх повторов; интервалы включают старт процесса, чтение/загрузку и вывод. Для малых входов время старта может преобладать.", "",
                      "| Документов | text-байт | Операция | Медиана, с | Максимальный RSS, КиБ |", "|---|---|---|---|---|"])
        for sample in measurements.get("results", []):
            for operation, values in sample.get("operations", {}).items():
                if operation not in wanted[lab]:
                    continue
                rss = [run["peak_rss_kib"] for run in values.get("runs", []) if run.get("peak_rss_kib") is not None]
                lines.append(f"| {sample['document_count']} | {sample['text_bytes']} | {operation} | {values['median_wall_seconds']:.9f} | {max(rss) if rss else 'N/A'} |")
        lines.extend(["", measurements.get("limits", ""), ""])
        if lab == "08":
            lines.extend(["Веб: реальный HTTP GET страницы, включая C++ subprocess и загрузку индекса, при уже запущенном Python-сервере. CLI: пять пакетных запросов с полной печатью; эти интервалы различаются.", "", "| Документов | Загрузка C++: медиана, с | Вычисление пяти запросов: медиана суммы, с |", "|---|---|---|"])
            for sample in measurements.get("results", []):
                runs = sample.get("operations", {}).get("search", {}).get("runs", [])
                loads = [sum(run.get("core_metrics", {}).get("load_seconds", [])) for run in runs if run.get("core_metrics", {}).get("load_seconds")]
                computes = [sum(run.get("core_metrics", {}).get("compute_seconds", [])) for run in runs if run.get("core_metrics", {}).get("compute_seconds")]
                lines.append(f"| {sample['document_count']} | {statistics.median(loads) if loads else 'N/A'} | {statistics.median(computes) if computes else 'N/A'} |")
            lines.append("")
        scaling = path.parent / "scaling.png"
        if lab in ("03", "07", "08") and scaling.is_file():
            lines.extend([f"![Зависимость времени от реального объёма; full_corpus={measurements.get('full_corpus')}]({scaling.as_posix()})", ""])
    if lab == "08":
        image_manifest_path = Path("artifacts/screenshots") / (snapshot.name + ".json")
        if not image_manifest_path.is_file():
            image_manifest_path = image_manifest_path.with_name("manifest.json")
        image_metadata = json.loads(image_manifest_path.read_text(encoding="utf-8")) if image_manifest_path.is_file() else {}
        home_name = image_metadata.get("home", "home.png")
        results_name = image_metadata.get("results", "results-current.png")
        for name in (home_name, results_name):
            if Path(name).name != name or not name.endswith(".png"):
                raise ValueError("Недопустимое имя файла скриншота")
        home = image_manifest_path.parent / home_name
        results = image_manifest_path.parent / results_name
        matching = not snapshot_hash or image_metadata.get("snapshot_sha256") == snapshot_hash
        if matching and home.is_file() and results.is_file():
            for image_path in (home, results):
                if digest(image_path) != image_metadata.get("files", {}).get(image_path.name):
                    raise ValueError("SHA-256 скриншота не совпадает с manifest")
            lines.extend([f"Обе страницы проверены в Chrome. Снимок выдачи относится к {image_metadata.get('documents')} статьям, запрос «{image_metadata.get('query')}», найдено {image_metadata.get('total')} документов.", "",
                          f"![Начальная страница поиска]({home.as_posix()})", "",
                          f"![Страница выдачи по пилотному снимку]({results.as_posix()})", ""])
        else:
            lines.extend(["PNG-скриншоты браузерных страниц отсутствуют; приёмка этого артефакта не подтверждена.", ""])
    if lab in ("04", "08"):
        score_path = Path("artifacts/quality") / snapshot.name / "scores-agent-pilot.json"
        if score_path.is_file():
            scores = json.loads(score_path.read_text(encoding="utf-8"))
            if not snapshot_hash or scores["snapshot_sha256"] == snapshot_hash:
                labels_path = score_path.with_name("labels-agent-pilot.json")
                if digest(labels_path) != scores["labels_sha256"]:
                    raise ValueError("Разметка изменилась после расчёта P@5")
                labels = json.loads(labels_path.read_text(encoding="utf-8"))
                quality_doc = "quality-" + snapshot.name + ".md"
                if not (Path("docs/specs") / quality_doc).is_file():
                    quality_doc = "quality.md"
                selected_profile = scores.get("profiles", ("base-v1", "stem-ru-v1"))[1]
                lines.extend(["### Пилотная оценка агентом", "", f"Источник `{score_path}`; assessor: {scores.get('assessor')}; full_corpus={scores.get('full_corpus')}. Это не человеческая разметка и не итоговая оценка курса. {len(labels['labels'])} пар размечены по замороженным текстам, со ссылками на абзацы; подробные обоснования и пограничные случаи: docs/specs/{quality_doc}.", "",
                              "| Запрос | Найдено base | Найдено stem | P@5 base | P@5 stem |", "|---|---|---|---|---|"])
                for row in scores["queries"]:
                    base, stem = row["base-v1"], row[selected_profile]
                    lines.append(f"| {row['query']} | {base['count']} | {stem['count']} | {base['p_at_5']:.2f} | {stem['p_at_5']:.2f} |")
                lines.extend([f"| Среднее | — | — | {scores['mean_p_at_5']['base-v1']:.4f} | {scores['mean_p_at_5'][selected_profile]:.4f} |", "",
                              "Знаменатель всегда 5; отсутствующие позиции нерелевантны. P@5 может скрывать ухудшение доли релевантных среди фактически показанных документов при расширении выдачи, поэтому конкретные списки и пограничные случаи разобраны отдельно. Суждения агента требуют проверки человеком; статистическая значимость не устанавливалась.", ""])
    lines.extend(["", "Показатели пилота, фикстуры и полного снимка относятся к разным входам. Сопоставлять профили допустимо только при одинаковом snapshot digest. Итоговая P@5 полного корпуса ожидает ручную разметку; количество найденных документов не является recall.", ""])
    lines.extend(["Устаревший снимок pilot-first из 9 документов исключён из численных результатов: обнаружена служебная страница «О проекте». Исправление адаптера space-html-v2 применяется к новым экспортам; старые неизменяемые снимки не исправляются задним числом.", ""])
    return "\n".join(lines), complete


def tex(text):
    escapes = str.maketrans({
        "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$",
        "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_",
        "«": r"\guillemotleft{}", "»": r"\guillemotright{}",
        "|": r"\textbar{}", "−": "$-$",
    })
    return text.translate(escapes).replace("[!]", r"\textbf{[!]}").replace("№", r"\textnumero~")


def render_section(body):
    lines = []
    for block in body.strip().split("\n\n"):
        if block.startswith("|"):
            rows = [row.strip("|").split("|") for row in block.splitlines()]
            columns = "l" + "r" * (len(rows[0]) - 1)
            if rows[0][-1].strip() in ("Поле", "Содержание", "После нормализации", "Результат"):
                columns = "l" * len(columns)
            lines.append(r"\begin{center}\begin{tabular}{" + columns + r"}\hline")
            for i, row in enumerate(rows):
                if i == 1:
                    lines.append(r"\hline")
                else:
                    lines.append(" & ".join(tex(cell.strip()) for cell in row) + r" \\")
            lines.append(r"\hline\end{tabular}\end{center}")
        elif block.startswith("- "):
            lines.append(r"\begin{itemize}")
            lines.extend(r"\item " + tex(item[2:]) for item in block.splitlines())
            lines.append(r"\end{itemize}")
        elif block.startswith("!["):
            caption, image = re.fullmatch(r"!\[(.+)\]\((figures/[\w.-]+)\)", block).groups()
            options = "height=90mm"
            if image == "figures/biomed-home.png":
                options = "trim=0 460bp 0 0,clip"
            lines.append(r"\begin{center}\includegraphics[width=\linewidth," + options + r",keepaspectratio]{../reports/"
                         + image + r"}\par\small " + tex(caption) + r"\end{center}")
        else:
            lines.append(tex(block) + r"\par")
    return "\n".join(lines)


def render_pdf(chapters, path, person, date):
    import pypdf

    preamble = (REPORT_PATTERN / "report.tex").read_text(encoding="utf-8").split(r"\begin{document}")[0]
    student = person.get("фио на титуле") or person["фио"]
    fields = {"Heading": REPORT_TITLE, "Student": student, "Group": person["группа"],
              "Teacher": person.get("преподаватель", ""), "Date": date, "Year": date[:4]}
    source = [preamble, r"\input{glyphtounicode}\pdfgentounicode=1\emergencystretch=3em",
              r"\hypersetup{hidelinks,bookmarksdepth=0,pdftitle={" + tex(REPORT_TITLE) + "}}"]
    source.extend(rf"\newcommand{{\Report{key}}}{{{tex(value)}}}" for key, value in fields.items())
    source.append(r"\begin{document}\input{src/titlepage}")
    headings = ("Описание", "Исходный код", "Выводы", "Список литературы")
    for lab, chapter in chapters.items():
        title, body = chapter.split("\n", 1)
        task, *parts = body.split("\n## ")
        title = title.removeprefix("# ")
        source.extend([r"\setcounter{section}{0}", rf"\pdfbookmark[0]{{{tex(title)}}}{{lab{lab}}}",
                       r"\CWHeader{" + tex(title) + "}", render_section(task)])
        for heading, part in zip(headings, parts, strict=True):
            name, content = part.split("\n", 1)
            if name != heading:
                raise ValueError(f"ЛР{lab}: ожидался раздел {heading}")
            source.append(r"\clearpage")
            if name == headings[-1]:
                source.append(r"\begin{thebibliography}{99}")
                for i, item in enumerate(content.strip().splitlines()):
                    source.append(rf"\bibitem{{lab{lab}-{i}}}" + tex(item.removeprefix("- ")))
                source.append(r"\end{thebibliography}")
            else:
                source.extend([r"\section{" + name + "}", render_section(content)])
        source.append(r"\clearpage")
    source.append(r"\end{document}")
    directory = path.parent.resolve()
    document = directory / "combined.tex"
    document.write_text("\n".join(source), encoding="utf-8")
    for _ in range(2):
        run = subprocess.run(
            ["pdflatex", "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode",
             f"-output-directory={directory}", str(document)], cwd=REPORT_PATTERN,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
        )
        if run.returncode:
            raise ValueError(run.stdout[-2000:])
    for line in run.stdout.splitlines():
        if "Overfull" in line:
            print(line)
    document.with_suffix(".pdf").replace(path)
    reader = pypdf.PdfReader(path)
    pages = [" ".join(page.extract_text().split()) for page in reader.pages]
    if not all(value in pages[0] for value in (REPORT_TITLE, student, person["группа"], date)):
        raise ValueError(pages[0])
    starts = {}
    for lab, bookmark in zip(chapters, reader.outline, strict=True):
        page = reader.get_destination_page_number(bookmark)
        if "Лабораторная работа" not in pages[page]:
            raise ValueError(pages[page][:100])
        starts[lab] = page + 1
    return {"pages": len(pages), "section_pages": starts, "cyrillic_verified": True,
            "extracted_characters": sum(map(len, pages)),
            "versions": {"pypdf": pypdf.__version__, "pdflatex": reader.metadata.producer}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=Path(os.environ.get("SNAPSHOT", "data/snapshots/biomed-tested")))
    args = parser.parse_args()
    person = identity()
    date = datetime.now(ZoneInfo("Europe/Moscow")).strftime("%Y-%m-%d")
    target = Path("artifacts/reports")
    target.mkdir(parents=True, exist_ok=True)
    snapshot_hash = digest(args.snapshot / "corpus.bin") if (args.snapshot / "manifest.json").exists() else None
    pipelines = [(p, m) for p, m in completed_runs("pipeline") if m.get("snapshot_sha256") == snapshot_hash]
    benchmarks = [(p, m) for p, m in completed_runs("benchmark") if m.get("source_snapshot_sha256") == snapshot_hash]
    manifest = {"date": date, "snapshot": str(args.snapshot), "snapshot_sha256": snapshot_hash, "reports": {}}
    chapters = {}
    for lab in LABS:
        directory = Path("reports") / ("lab" + lab)
        chapters[lab] = (directory / "report.md").read_text(encoding="utf-8").strip()
        # Технические журналы хранятся отдельно от авторского текста.
        results, complete = collect_results(args.snapshot, lab, pipelines, benchmarks, snapshot_hash)
        (target / f"lab{lab}.md").write_text(results, encoding="utf-8")
        manifest["complete_acceptance"] = complete
        manifest["reports"][lab] = {"sha256": {name: digest(directory / name) for name in ("report.md", "README-run.md")}}
    body = "\n\n".join("#" + chapter.replace("\n## ", "\n### ") for chapter in chapters.values())
    with TemporaryDirectory(dir=REPORT_PDF.parent) as temporary:
        staged_pdf = Path(temporary) / REPORT_PDF.name
        validation = render_pdf(chapters, staged_pdf, person, date)
        REPORT_MARKDOWN.write_text(
            f"# {REPORT_TITLE}\n\nСтудент: {person['фио']}. Группа: {person['группа']}. Дата формирования: {date}.\n\n"
            + body + "\n", encoding="utf-8")
        staged_pdf.replace(REPORT_PDF)
    manifest["combined_report"] = {
        **validation,
        "files": {path.as_posix(): {"sha256": digest(path)}
                  for path in (REPORT_MARKDOWN, REPORT_PDF, *sorted(Path("reports/figures").glob("*.png")))},
    }
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{REPORT_PDF}: {validation['pages']} стр., начала работ {validation['section_pages']}")


if __name__ == "__main__":
    main()
