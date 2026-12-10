"""Сохранение PNG, возвращённых браузерным инструментом как base64."""
import base64
from pathlib import Path

for source in Path("artifacts/screenshots").glob("*.b64"):
    source.with_suffix(".png").write_bytes(base64.b64decode(source.read_bytes(), validate=False))
