"""Чтение выбранных страниц предоставленных лекций при реализации."""
from pathlib import Path
from pypdf import PdfReader

for directory, pages in [("lesson-01", [32, 33]), ("lesson-02", [30, 31]),
                         ("lesson-04", [40, 51, 85]), ("lesson-07", [13, 14, 15])]:
    for path in (Path("docs/lessons") / directory).glob("*.pdf"):
        reader = PdfReader(path)
        print(f"\n{path}: {len(reader.pages)} страниц")
        for page in pages:
            print(f"Страница {page + 1}:\n{reader.pages[page].extract_text()[:2200]}")
