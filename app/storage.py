from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .config import DB_PATH


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Database:
    def __init__(self, path: Path = DB_PATH):
        self.path = path
        self._local = threading.local()
        self.initialize()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=60, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    @contextmanager
    def transaction(self):
        conn = self._conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def initialize(self) -> None:
        conn = sqlite3.connect(self.path, timeout=60)
        try:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    output_path TEXT,
                    source_type TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'ready',
                    total_segments INTEGER NOT NULL DEFAULT 0,
                    completed_segments INTEGER NOT NULL DEFAULT 0,
                    failed_segments INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    options_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    seq INTEGER NOT NULL,
                    source_text TEXT NOT NULL,
                    translated_text TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    retries INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    UNIQUE(project_id, seq)
                );
                CREATE INDEX IF NOT EXISTS idx_segments_work
                    ON segments(project_id, status, seq);
                CREATE TABLE IF NOT EXISTS glossary (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL UNIQUE,
                    target TEXT NOT NULL,
                    case_sensitive INTEGER NOT NULL DEFAULT 1,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            conn.execute("UPDATE segments SET status='pending' WHERE status='working'")
            conn.execute("UPDATE projects SET status='paused' WHERE status='translating'")
            conn.commit()
        finally:
            conn.close()

    def create_project(self, name: str, source_path: str, source_type: str, output_path: str, options: dict[str, Any]) -> int:
        with self.transaction() as conn:
            cur = conn.execute(
                """INSERT INTO projects(name, source_path, output_path, source_type, status,
                   created_at, updated_at, options_json) VALUES(?,?,?,?,?,?,?,?)""",
                (name, source_path, output_path, source_type, "importing", now_iso(), now_iso(), json.dumps(options, ensure_ascii=False)),
            )
            return int(cur.lastrowid)

    def add_segments(self, project_id: int, segments: Iterable[dict[str, Any]], batch_size: int = 500) -> int:
        count = 0
        batch: list[tuple] = []
        conn = self._conn()
        try:
            for item in segments:
                batch.append((project_id, item["seq"], item["text"], "pending", json.dumps(item.get("meta", {}), ensure_ascii=False)))
                if len(batch) >= batch_size:
                    conn.executemany(
                        "INSERT INTO segments(project_id, seq, source_text, status, meta_json) VALUES(?,?,?,?,?)",
                        batch,
                    )
                    count += len(batch)
                    batch.clear()
                    conn.commit()
            if batch:
                conn.executemany(
                    "INSERT INTO segments(project_id, seq, source_text, status, meta_json) VALUES(?,?,?,?,?)",
                    batch,
                )
                count += len(batch)
                conn.commit()
            conn.execute(
                "UPDATE projects SET total_segments=?, status='ready', updated_at=? WHERE id=?",
                (count, now_iso(), project_id),
            )
            conn.commit()
            return count
        except Exception:
            conn.rollback()
            raise

    def delete_project(self, project_id: int) -> None:
        with self.transaction() as conn:
            conn.execute("DELETE FROM projects WHERE id=?", (project_id,))

    def list_projects(self) -> list[sqlite3.Row]:
        return list(self._conn().execute("SELECT * FROM projects ORDER BY id DESC"))

    def get_project(self, project_id: int) -> sqlite3.Row | None:
        return self._conn().execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()

    def set_project_status(self, project_id: int, status: str) -> None:
        with self.transaction() as conn:
            conn.execute("UPDATE projects SET status=?, updated_at=? WHERE id=?", (status, now_iso(), project_id))

    def next_pending(self, project_id: int, limit: int, max_chars: int) -> list[sqlite3.Row]:
        rows = list(
            self._conn().execute(
                "SELECT * FROM segments WHERE project_id=? AND status='pending' ORDER BY seq LIMIT ?",
                (project_id, max(1, limit * 3)),
            )
        )
        selected: list[sqlite3.Row] = []
        chars = 0
        for row in rows:
            length = len(row["source_text"])
            if selected and (len(selected) >= limit or chars + length > max_chars):
                break
            selected.append(row)
            chars += length
        return selected

    def mark_working(self, segment_ids: list[int]) -> None:
        if not segment_ids:
            return
        marks = ",".join("?" for _ in segment_ids)
        with self.transaction() as conn:
            conn.execute(f"UPDATE segments SET status='working' WHERE id IN ({marks})", segment_ids)

    def complete_segment(self, segment_id: int, translated: str) -> None:
        with self.transaction() as conn:
            row = conn.execute("SELECT project_id, status FROM segments WHERE id=?", (segment_id,)).fetchone()
            if not row:
                return
            was_done = row["status"] == "done"
            conn.execute(
                "UPDATE segments SET translated_text=?, status='done', error=NULL WHERE id=?",
                (translated, segment_id),
            )
            if not was_done:
                conn.execute(
                    "UPDATE projects SET completed_segments=completed_segments+1, updated_at=? WHERE id=?",
                    (now_iso(), row["project_id"]),
                )

    def fail_segment(self, segment_id: int, error: str, retry: bool = True) -> None:
        with self.transaction() as conn:
            row = conn.execute("SELECT project_id, retries, status FROM segments WHERE id=?", (segment_id,)).fetchone()
            if not row:
                return
            status = "pending" if retry else "failed"
            was_failed = row["status"] == "failed"
            conn.execute(
                "UPDATE segments SET status=?, retries=retries+1, error=? WHERE id=?",
                (status, error[:2000], segment_id),
            )
            if status == "failed" and not was_failed:
                conn.execute(
                    "UPDATE projects SET failed_segments=failed_segments+1, updated_at=? WHERE id=?",
                    (now_iso(), row["project_id"]),
                )
            else:
                conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now_iso(), row["project_id"]))

    def retry_failed(self, project_id: int) -> int:
        with self.transaction() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM segments WHERE project_id=? AND status='failed'", (project_id,)).fetchone()
            count = int(row["n"] if row else 0)
            conn.execute(
                "UPDATE segments SET status='pending', error=NULL WHERE project_id=? AND status='failed'",
                (project_id,),
            )
            conn.execute(
                "UPDATE projects SET failed_segments=0, status='paused', updated_at=? WHERE id=?",
                (now_iso(), project_id),
            )
            return count

    def reset_working(self, project_id: int) -> None:
        with self.transaction() as conn:
            conn.execute("UPDATE segments SET status='pending' WHERE project_id=? AND status='working'", (project_id,))

    def iter_segments(self, project_id: int):
        cursor = self._conn().execute("SELECT * FROM segments WHERE project_id=? ORDER BY seq", (project_id,))
        for row in cursor:
            yield row

    def all_segments(self, project_id: int) -> list[sqlite3.Row]:
        return list(self._conn().execute("SELECT * FROM segments WHERE project_id=? ORDER BY seq", (project_id,)))

    def project_finished(self, project_id: int) -> bool:
        row = self._conn().execute(
            "SELECT COUNT(*) AS n FROM segments WHERE project_id=? AND status IN ('pending','working')", (project_id,)
        ).fetchone()
        return bool(row and row["n"] == 0)

    def list_glossary(self) -> list[sqlite3.Row]:
        return list(self._conn().execute("SELECT * FROM glossary ORDER BY LENGTH(source) DESC, source"))

    def upsert_glossary(self, source: str, target: str, case_sensitive: bool = True, enabled: bool = True) -> None:
        source, target = source.strip(), target.strip()
        if not source or not target:
            return
        with self.transaction() as conn:
            conn.execute(
                """INSERT INTO glossary(source,target,case_sensitive,enabled,created_at,updated_at)
                   VALUES(?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET target=excluded.target,
                   case_sensitive=excluded.case_sensitive, enabled=excluded.enabled, updated_at=excluded.updated_at""",
                (source, target, int(case_sensitive), int(enabled), now_iso(), now_iso()),
            )

    def delete_glossary(self, ids: list[int]) -> None:
        if not ids:
            return
        marks = ",".join("?" for _ in ids)
        with self.transaction() as conn:
            conn.execute(f"DELETE FROM glossary WHERE id IN ({marks})", ids)

    def enabled_glossary(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self._conn().execute("SELECT * FROM glossary WHERE enabled=1 ORDER BY LENGTH(source) DESC")]
