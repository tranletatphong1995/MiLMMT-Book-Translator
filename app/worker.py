from __future__ import annotations

import re
import threading
import time
from typing import Callable

from .config import Settings
from .documents import export_project
from .engine import LlamaServer, build_batch_prompt, build_single_prompt, parse_batch
from .glossary import GlossaryProtector
from .storage import Database

CHINESE_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


def chinese_ratio(text: str) -> float:
    compact = re.sub(r"\s+", "", text)
    return len(CHINESE_RE.findall(compact)) / max(1, len(compact))


class TranslationRunner:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        project_id: int,
        log: Callable[[str], None],
        progress: Callable[[int, int], None],
        state: Callable[[str], None],
        download_progress=None,
    ):
        self.db = db
        self.settings = settings
        self.project_id = project_id
        self.log = log
        self.progress = progress
        self.state = state
        self.pause_event = threading.Event()
        self.stop_event = threading.Event()
        self.server = LlamaServer(settings, log, download_progress)

    def pause(self) -> None:
        self.pause_event.set()

    def resume(self) -> None:
        self.pause_event.clear()

    def stop(self) -> None:
        self.stop_event.set()
        self.pause_event.clear()

    def _quality_ok(self, source: str, translated: str, missing_tokens: list[str]) -> tuple[bool, str]:
        if not translated.strip():
            return False, "Kết quả rỗng"
        if missing_tokens:
            return False, "Model làm mất khóa thuật ngữ"
        src_han = len(CHINESE_RE.findall(source))
        out_han = len(CHINESE_RE.findall(translated))
        src_ratio = chinese_ratio(source)
        out_ratio = chinese_ratio(translated)
        if src_han >= 2 and (out_ratio > self.settings.chinese_ratio_retry or out_han >= max(2, int(src_han * 0.45))):
            return False, f"Còn nhiều chữ Hán ({out_han} ký tự, {out_ratio:.0%})"
        if len(translated) < max(4, int(len(source) * 0.15)):
            return False, "Kết quả ngắn bất thường"
        return True, ""

    def _translate_single(self, source: str, protector: GlossaryProtector) -> str:
        protected, mapping = protector.protect(source)
        raw = self.server.complete(build_single_prompt(protected, self.settings.source_language))
        restored, missing = protector.restore(raw, mapping)
        ok, reason = self._quality_ok(source, restored, missing)
        if not ok:
            raise RuntimeError(reason)
        return restored

    def run(self) -> None:
        self.db.set_project_status(self.project_id, "translating")
        self.state("preparing")
        try:
            self.server.start()
            glossary = GlossaryProtector(self.db.enabled_glossary())
            while not self.stop_event.is_set():
                while self.pause_event.is_set() and not self.stop_event.is_set():
                    self.db.set_project_status(self.project_id, "paused")
                    self.state("paused")
                    time.sleep(0.25)
                if self.stop_event.is_set():
                    break
                self.db.set_project_status(self.project_id, "translating")
                self.state("running")
                safe_input_chars = min(
                    self.settings.max_chars_per_segment * self.settings.batch_segments,
                    max(self.settings.max_chars_per_segment, int(self.settings.context_size * 0.42)),
                )
                rows = self.db.next_pending(
                    self.project_id,
                    self.settings.batch_segments,
                    safe_input_chars,
                )
                if not rows:
                    break
                ids = [int(r["id"]) for r in rows]
                self.db.mark_working(ids)
                protected_items = []
                maps = {}
                for row in rows:
                    protected, mapping = glossary.protect(row["source_text"])
                    protected_items.append((int(row["seq"]), protected))
                    maps[int(row["seq"])] = mapping
                parsed = {}
                try:
                    raw = self.server.complete(build_batch_prompt(protected_items, self.settings.source_language))
                    parsed = parse_batch(raw, [seq for seq, _ in protected_items])
                except Exception as exc:
                    self.log(f"Batch lỗi, chuyển sang dịch từng đoạn: {exc}")
                for row in rows:
                    if self.stop_event.is_set():
                        self.db.fail_segment(int(row["id"]), "Đã dừng", retry=True)
                        continue
                    seq = int(row["seq"])
                    source = row["source_text"]
                    try:
                        translated = parsed.get(seq, "")
                        if translated:
                            restored, missing = glossary.restore(translated, maps[seq])
                            ok, reason = self._quality_ok(source, restored, missing)
                            if not ok:
                                self.log(f"Đoạn {seq + 1}: {reason}, đang dịch lại riêng.")
                                restored = self._translate_single(source, glossary)
                            translated = restored
                        else:
                            translated = self._translate_single(source, glossary)
                        self.db.complete_segment(int(row["id"]), translated)
                    except Exception as exc:
                        retry_count = int(row["retries"]) + 1
                        retry = retry_count <= self.settings.max_retries
                        self.db.fail_segment(int(row["id"]), str(exc), retry=retry)
                        self.log(f"Đoạn {seq + 1} lỗi lần {retry_count}: {exc}")
                project = self.db.get_project(self.project_id)
                if project:
                    self.progress(int(project["completed_segments"]), int(project["total_segments"]))
            if self.stop_event.is_set():
                self.db.reset_working(self.project_id)
                self.db.set_project_status(self.project_id, "paused")
                self.state("stopped")
                return
            project = self.db.get_project(self.project_id)
            if project and self.db.project_finished(self.project_id):
                final_status = "completed_with_errors" if int(project["failed_segments"]) > 0 else "completed"
                self.db.set_project_status(self.project_id, final_status)
                if self.settings.auto_export:
                    output = export_project(project, self.db.iter_segments(self.project_id))
                    self.log(f"Đã xuất bản dịch: {output}")
                self.state(final_status)
            else:
                self.db.set_project_status(self.project_id, "paused")
                self.state("paused")
        except Exception as exc:
            self.db.reset_working(self.project_id)
            self.db.set_project_status(self.project_id, "error")
            self.log(f"LỖI: {exc}")
            self.state("error")
        finally:
            self.server.stop()
