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
from xml.sax.saxutils import escape as xml_escape
from zoneinfo import ZoneInfo

LABS = ("01", "02", "03", "04", "05", "07", "08")
REPORT_TITLE = "Отчет по лабораторным курса инф. поиск"
REPORT_MARKDOWN = Path("reports") / (REPORT_TITLE + ".md")
REPORT_PDF = Path("reports") / (REPORT_TITLE + ".pdf")
REPORT_PATTERN = Path("report_pattern")
START = "<!-- GENERATED_RESULTS_START -->"
END = "<!-- GENERATED_RESULTS_END -->"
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


def inline(text):
    text = xml_escape(text)
    text = re.sub(r"`([^`]+)`", r'<font name="DejaVuMono">\1</font>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text)
    return text


def render_cover(directory, person, student, date):
    escapes = str.maketrans({
        "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$",
        "&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_",
        "^": r"\textasciicircum{}", "~": r"\textasciitilde{}",
    })
    fields = {
        "Heading": REPORT_TITLE,
        "Student": student,
        "Teacher": person.get("преподаватель", ""),
        "Group": person["группа"],
        "Date": date,
        "Year": date[:4],
    }
    preamble, _ = (REPORT_PATTERN / "report.tex").read_text(encoding="utf-8").split(r"\begin{document}", 1)
    source = directory / "cover.tex"
    source.write_text(
        preamble + "\\input{glyphtounicode}\n\\pdfgentounicode=1\n"
        + "\n".join(rf"\newcommand{{\Report{key}}}{{{value.translate(escapes)}}}" for key, value in fields.items())
        + "\n\\begin{document}\n\\input{src/titlepage}\n\\end{document}\n",
        encoding="utf-8",
    )
    try:
        result = subprocess.run(
            ["pdflatex", "-no-shell-escape", "-halt-on-error", "-interaction=nonstopmode",
             f"-output-directory={directory.resolve()}", str(source.resolve())],
            cwd=REPORT_PATTERN, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace",
        )
    except FileNotFoundError as error:
        raise ValueError("Для сборки титула нужен pdflatex (TeX Live с поддержкой кириллицы)") from error
    if result.returncode:
        raise ValueError(f"Ошибка сборки титула из report_pattern:\n{result.stdout}")
    return source.with_suffix(".pdf")


def render_pdf(markdown, path, person, date, sections):
    import reportlab
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, LongTable, TableStyle, Image
    from reportlab.platypus.tableofcontents import TableOfContents
    import pypdf
    from pypdf import PdfReader, PdfWriter

    font_root = Path("/usr/share/fonts/truetype/dejavu")
    for name, file in (("DejaVu", "DejaVuSans.ttf"), ("DejaVuBold", "DejaVuSans-Bold.ttf"), ("DejaVuMono", "DejaVuSansMono.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(font_root / file)))
    pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVuBold", italic="DejaVu", boldItalic="DejaVuBold")
    body = ParagraphStyle("RussianBody", fontName="DejaVu", fontSize=9, leading=13, spaceAfter=7, wordWrap="CJK")
    heading = ParagraphStyle("RussianHeading", parent=body, fontName="DejaVuBold", fontSize=13, leading=17, spaceBefore=13, spaceAfter=9, keepWithNext=True)
    chapter = ParagraphStyle("RussianChapter", parent=heading, fontSize=15, leading=20, spaceBefore=0, spaceAfter=14)
    small = ParagraphStyle("RussianSmall", parent=body, fontSize=7.5, leading=10, spaceAfter=0)
    code = ParagraphStyle("RussianCode", parent=small, fontName="DejaVuMono", fontSize=7, leading=10, backColor=colors.HexColor("#f1f3f5"), spaceAfter=6)
    # Пустая первая страница сохраняет номера страниц и ссылки оглавления при вставке титула.
    story = [PageBreak()]
    contents = TableOfContents()
    contents.levelStyles = [ParagraphStyle("RussianContents", parent=body, fontSize=10, leading=16)]
    contents.dotsMinLevel = 0
    story.extend([Paragraph("Оглавление", chapter), contents])
    lines = markdown.splitlines()
    bookmarks = {title: "lab" + lab for lab, title in sections.items()}
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.strip() or line.startswith("<!--"):
            index += 1
            continue
        picture = re.fullmatch(r"!\[([^]]*)\]\(([^)]+)\)", line)
        if picture:
            image_path = Path(picture.group(2))
            if not image_path.is_file():
                raise ValueError(f"Отсутствует иллюстрация: {image_path}")
            picture_flow = Image(str(image_path))
            scale = min(170 * mm / picture_flow.imageWidth, 110 * mm / picture_flow.imageHeight)
            picture_flow.drawWidth = picture_flow.imageWidth * scale
            picture_flow.drawHeight = picture_flow.imageHeight * scale
            story.extend([picture_flow, Paragraph(inline(picture.group(1)), small), Spacer(1, 5 * mm)])
            index += 1
            continue
        if line.startswith("```"):
            index += 1
            block = []
            while index < len(lines) and not lines[index].startswith("```"):
                block.append(lines[index])
                index += 1
            for entry in block:
                story.append(Paragraph(xml_escape(entry).replace(" ", "&#160;"), code))
            index += 1
            continue
        if line.startswith("|"):
            table_rows = []
            while index < len(lines) and lines[index].startswith("|"):
                cells = [cell.strip() for cell in lines[index].strip("|").split("|")]
                if not all(re.fullmatch(r"[: -]+", cell) for cell in cells):
                    table_rows.append([Paragraph(inline(cell), small) for cell in cells])
                index += 1
            columns = max(map(len, table_rows))
            for row in table_rows:
                row.extend([""] * (columns - len(row)))
            table = LongTable(table_rows, colWidths=[170 * mm / columns] * columns, repeatRows=1, hAlign="LEFT")
            table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dce4ec")), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#aab2bb")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
            story.extend([table, Spacer(1, 5 * mm)])
            continue
        if line.startswith("#"):
            title = line.lstrip("# ")
            if line.startswith("## ") and title in bookmarks:
                story.extend([PageBreak(), Paragraph(inline(title), chapter)])
            else:
                story.append(Paragraph(inline(title), heading))
        else:
            paragraph = [line]
            while index + 1 < len(lines) and lines[index + 1].strip() and not lines[index + 1].startswith(("#", "|", "```", "<!--", "- ")):
                index += 1
                paragraph.append(lines[index])
            story.append(Paragraph(inline(" ".join(paragraph)), body))
        index += 1
    def footer(canvas, document):
        canvas.setFont("DejaVu", 8)
        canvas.drawRightString(190 * mm, 12 * mm, str(document.page))
    def register_section(flowable):
        if isinstance(flowable, Paragraph) and flowable.style is chapter:
            title = flowable.getPlainText()
            if title in bookmarks:
                key = bookmarks[title]
                doc.canv.bookmarkPage(key)
                doc.canv.addOutlineEntry(title, key)
                doc.notify("TOCEntry", (0, title, doc.page, key))

    student = person.get("фио на титуле") or person["фио"]
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        cover = PdfReader(render_cover(directory, person, student, date))
        if len(cover.pages) != 1:
            raise ValueError("Титул должен занимать одну страницу")
        draft = directory / "draft.pdf"
        doc = SimpleDocTemplate(str(draft), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                                topMargin=18 * mm, bottomMargin=20 * mm, title=REPORT_TITLE, author=person["фио"])
        doc.afterFlowable = register_section
        doc.multiBuild(story, onLaterPages=footer)
        writer = PdfWriter(clone_from=draft)
        writer.pages[0].merge_page(cover.pages[0])
        writer.write(path)
        tex_version = cover.metadata.producer

    reader = PdfReader(str(path))
    page_texts = [page.extract_text() or "" for page in reader.pages]
    cover = " ".join(page_texts[0].split())
    cover_fields = (REPORT_TITLE, student, person["группа"], "Преподаватель:", "Дата:", date,
                    "Оценка:", "Подпись:", "Москва, " + date[:4])
    if not all(field in cover for field in cover_fields):
        raise ValueError(f"Не прошла проверка кириллицы/титула: {path}")
    outline = reader.outline
    if [entry.title for entry in outline] != list(sections.values()):
        raise ValueError(f"Не прошла проверка порядка разделов: {path}")
    section_pages = {}
    previous_page = 2
    for lab, entry in zip(sections, outline):
        page = reader.get_destination_page_number(entry) + 1
        if page <= previous_page or entry.title not in " ".join(page_texts[page - 1].split()):
            raise ValueError(f"Не прошла проверка страницы ЛР{lab}: {path}")
        section_pages[lab] = page
        previous_page = page
    return {
        "pages": len(reader.pages),
        "extracted_characters": sum(map(len, page_texts)),
        "cyrillic_verified": True,
        "section_pages": section_pages,
        "versions": {"reportlab": reportlab.Version, "pypdf": pypdf.__version__, "pdflatex": tex_version},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=Path(os.environ.get("SNAPSHOT", "data/snapshots/S1")))
    args = parser.parse_args()
    person = identity()
    pipelines = completed_runs("pipeline")
    benchmarks = completed_runs("benchmark")
    snapshot_hash = digest(args.snapshot / "corpus.bin") if (args.snapshot / "manifest.json").exists() else None
    if snapshot_hash:
        pipelines = [(path, metadata) for path, metadata in pipelines if metadata.get("snapshot_sha256") == snapshot_hash]
        benchmarks = [(path, metadata) for path, metadata in benchmarks if metadata.get("source_snapshot_sha256") == snapshot_hash]
    date = datetime.now(ZoneInfo("Europe/Moscow")).strftime("%Y-%m-%d")
    manifest = {"date": date, "complete_acceptance": False, "snapshot": str(args.snapshot), "reports": {}}
    sections = {}
    chapters = []
    updated_sources = {}
    for lab in LABS:
        directory = Path("reports") / ("lab" + lab)
        markdown_path = directory / "report.md"
        text = markdown_path.read_text(encoding="utf-8")
        text = re.sub(r"^Студент:.*$", f"Студент: {person['фио']}. Группа: {person['группа']}. Дата формирования: {date}.", text, count=1, flags=re.MULTILINE)
        if START not in text or END not in text:
            raise ValueError(f"Нет маркеров результатов: {markdown_path}")
        before, rest = text.split(START, 1)
        _, after = rest.split(END, 1)
        lab_results, complete = collect_results(args.snapshot, lab, pipelines, benchmarks, snapshot_hash)
        manifest["complete_acceptance"] = complete
        text = before + START + "\n" + lab_results + "\n" + END + after
        title, body = text.split("\n", 1)
        sections[lab] = title.removeprefix("# ")
        body = re.sub(r"(?m)^Студент:.*\n", "", body, count=1)
        chapters.append("#" + title + "\n\n" + re.sub(r"(?m)^(#{2,5} )", r"#\1", body.strip()))
        updated_sources[lab] = (markdown_path, text)
    body = "\n\n".join(chapters) + "\n"
    with TemporaryDirectory(dir=REPORT_PDF.parent) as temporary:
        staged_pdf = Path(temporary) / REPORT_PDF.name
        validation = render_pdf(body, staged_pdf, person, date, sections)
        REPORT_MARKDOWN.write_text(
            f"# {REPORT_TITLE}\n\nСтудент: {person['фио']}. Группа: {person['группа']}. Дата формирования: {date}.\n\n" + body,
            encoding="utf-8",
        )
        staged_pdf.replace(REPORT_PDF)
    for lab, (source, text) in updated_sources.items():
        source.write_text(text, encoding="utf-8")
        manifest["reports"][lab] = {"sha256": {name: digest(source.with_name(name)) for name in ("report.md", "README-run.md")}}
    manifest["combined_report"] = {
        **validation,
        "files": {path.as_posix(): {"sha256": digest(path)} for path in (REPORT_MARKDOWN, REPORT_PDF)},
    }
    target = Path("artifacts/reports")
    target.mkdir(parents=True, exist_ok=True)
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{REPORT_PDF}: PDF проверен, страниц {validation['pages']}; {'приёмка подтверждена' if complete else 'НЕПОЛНАЯ ПРИЁМКА'}")


if __name__ == "__main__":
    main()
