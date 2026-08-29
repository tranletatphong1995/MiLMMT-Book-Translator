from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


SAMPLE_ROWS = [
    ["source", "target", "case_sensitive", "enabled"],
    ["用神", "Dụng thần", "1", "1"],
    ["世爻", "hào Thế", "1", "1"],
    ["应爻", "hào Ứng", "1", "1"],
]


def export_sample(path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(SAMPLE_ROWS)


def load_glossary_file(path: Path) -> list[dict[str, Any]]:
    suffix = path.suffix.lower()
    rows: list[list[Any]] = []
    if suffix == ".xlsx":
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = [[c for c in row] for row in ws.iter_rows(values_only=True)]
    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
    else:
        with path.open("r", encoding="utf-8-sig") as f:
            for line in f:
                line = line.rstrip("\r\n")
                if not line or line.startswith("#"):
                    continue
                rows.append(line.split("\t"))
    if not rows:
        return []
    header = [str(x or "").strip().lower() for x in rows[0]]
    has_header = "source" in header and "target" in header
    result: list[dict[str, Any]] = []
    for row in rows[1:] if has_header else rows:
        if len(row) < 2:
            continue
        source, target = str(row[0] or "").strip(), str(row[1] or "").strip()
        if not source or not target:
            continue
        case_sensitive = str(row[2] if len(row) > 2 else "1").strip().lower() not in {"0", "false", "no"}
        enabled = str(row[3] if len(row) > 3 else "1").strip().lower() not in {"0", "false", "no"}
        result.append({"source": source, "target": target, "case_sensitive": case_sensitive, "enabled": enabled})
    return result


class GlossaryProtector:
    def __init__(self, entries: list[dict[str, Any]]):
        self.entries = entries

    def protect(self, text: str) -> tuple[str, dict[str, str]]:
        mapping: dict[str, str] = {}
        protected = text
        counter = 1
        for entry in self.entries:
            source = entry["source"]
            target = entry["target"]
            flags = 0 if entry.get("case_sensitive", True) else re.IGNORECASE
            pattern = re.compile(re.escape(source), flags)
            while pattern.search(protected):
                token = f"ZXTERM{counter:06d}QZ"
                protected = pattern.sub(token, protected, count=1)
                mapping[token] = target
                counter += 1
        return protected, mapping

    @staticmethod
    def restore(text: str, mapping: dict[str, str]) -> tuple[str, list[str]]:
        missing: list[str] = []
        restored = text
        for token, target in mapping.items():
            if token not in restored:
                missing.append(token)
            restored = restored.replace(token, target)
        return restored, missing
