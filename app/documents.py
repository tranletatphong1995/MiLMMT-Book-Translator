from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from docx import Document
from docx.enum.text import WD_BREAK
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".txt", ".md", ".docx", ".pdf"}


def split_long_text(text: str, max_chars: int) -> list[str]:
    text = text.strip()
    if len(text) <= max_chars:
        return [text] if text else []
    pieces: list[str] = []
    remaining = text
    sentence_re = re.compile(r"(?<=[。！？!?；;：:\n])")
    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        cuts = [m.end() for m in sentence_re.finditer(window)]
        cut = cuts[-1] if cuts and cuts[-1] >= int(max_chars * 0.45) else max_chars
        pieces.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        pieces.append(remaining)
    return pieces


def _paragraphs_from_text(text: str) -> list[str]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return paragraphs


def _iter_text_paragraphs(path: Path):
    buffer: list[str] = []
    with path.open("r", encoding="utf-8-sig", errors="replace") as f:
        for line in f:
            stripped = line.strip()
            if stripped:
                buffer.append(stripped)
            elif buffer:
                yield "\n".join(buffer)
                buffer.clear()
        if buffer:
            yield "\n".join(buffer)


def iter_segments(path: Path, max_chars: int):
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Định dạng chưa hỗ trợ: {suffix}")
    seq = 0

    def emit(text: str, meta: dict[str, Any]):
        nonlocal seq
        for part_idx, part in enumerate(split_long_text(text, max_chars)):
            item_meta = dict(meta)
            item_meta.update({"part": part_idx})
            item = {"seq": seq, "text": part, "meta": item_meta}
            seq += 1
            yield item

    if suffix in {".txt", ".md"}:
        for idx, paragraph in enumerate(_iter_text_paragraphs(path)):
            yield from emit(paragraph, {"kind": "paragraph", "source_index": idx})
    elif suffix == ".docx":
        doc = Document(path)
        idx = 0
        for paragraph in doc.paragraphs:
            if paragraph.text.strip():
                yield from emit(
                    paragraph.text.strip(),
                    {"kind": "paragraph", "source_index": idx, "style": paragraph.style.name if paragraph.style else "Normal"},
                )
                idx += 1
        for ti, table in enumerate(doc.tables):
            for ri, row in enumerate(table.rows):
                for ci, cell in enumerate(row.cells):
                    if cell.text.strip():
                        yield from emit(cell.text.strip(), {"kind": "table_cell", "table": ti, "row": ri, "col": ci})
    elif suffix == ".pdf":
        reader = PdfReader(str(path))
        for page_no, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            if not text.strip():
                continue
            for pi, paragraph in enumerate(_paragraphs_from_text(text)):
                yield from emit(paragraph, {"kind": "pdf_paragraph", "page": page_no, "source_index": pi})
    if seq == 0:
        raise ValueError("Không đọc được nội dung chữ. PDF có thể là bản scan hình ảnh.")


def extract_segments(path: Path, max_chars: int) -> list[dict[str, Any]]:
    """Hàm tương thích; giao diện chính dùng iter_segments để không giữ toàn bộ sách trong RAM."""
    return list(iter_segments(path, max_chars))

def default_output_path(source: Path) -> Path:
    if source.suffix.lower() in {".txt", ".md"}:
        return source.with_name(f"{source.stem}_vi{source.suffix}")
    return source.with_name(f"{source.stem}_vi.docx")


def _new_output_doc(title: str) -> Document:
    doc = Document()
    doc.add_heading(title, level=0)
    return doc


def _append_doc_row(doc: Document, row: Any, current_page):
    text = (row["translated_text"] or row["source_text"]).strip()
    meta = json.loads(row["meta_json"] or "{}")
    page = current_page
    if meta.get("kind") == "pdf_paragraph":
        new_page = meta.get("page")
        if page is not None and new_page != page:
            doc.add_page_break()
        page = new_page
    style = meta.get("style", "Normal")
    try:
        doc.add_paragraph(text, style=style)
    except Exception:
        doc.add_paragraph(text)
    return page


def export_project(project: Any, rows: Iterable[Any], output_path: Path | None = None) -> Path:
    source = Path(project["source_path"])
    output = output_path or Path(project["output_path"] or default_output_path(source))
    output.parent.mkdir(parents=True, exist_ok=True)
    output_suffix = output.suffix.lower()

    if output_suffix in {".txt", ".md"}:
        with output.open("w", encoding="utf-8-sig", newline="") as f:
            first = True
            for row in rows:
                if not first:
                    f.write("\n\n")
                f.write((row["translated_text"] or row["source_text"]).strip())
                first = False
        return output

    if output_suffix != ".docx":
        output = output.with_suffix(".docx")
    total = int(project["total_segments"] or 0)
    part_limit = 4000
    if total > 6000:
        parts_dir = output.with_suffix("").with_name(output.stem + "_parts")
        parts_dir.mkdir(parents=True, exist_ok=True)
        manifest: list[str] = []
        doc = None
        current_page = None
        part_no = 0
        in_part = 0
        for row in rows:
            if doc is None or in_part >= part_limit:
                if doc is not None:
                    part_path = parts_dir / f"{output.stem}_part_{part_no:03d}.docx"
                    doc.save(part_path)
                    manifest.append(part_path.name)
                part_no += 1
                in_part = 0
                current_page = None
                doc = _new_output_doc(f"{source.stem} — Bản dịch tiếng Việt — Phần {part_no}")
            current_page = _append_doc_row(doc, row, current_page)
            in_part += 1
        if doc is not None:
            part_path = parts_dir / f"{output.stem}_part_{part_no:03d}.docx"
            doc.save(part_path)
            manifest.append(part_path.name)
        (parts_dir / "DANH_SACH_CAC_PHAN.txt").write_text("\n".join(manifest), encoding="utf-8-sig")
        return parts_dir

    doc = _new_output_doc(source.stem + " — Bản dịch tiếng Việt")
    current_page = None
    for row in rows:
        current_page = _append_doc_row(doc, row, current_page)
    doc.save(output)
    return output
