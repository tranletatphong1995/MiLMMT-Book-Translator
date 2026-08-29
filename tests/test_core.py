from pathlib import Path
import tempfile

from app.documents import split_long_text
from app.glossary import GlossaryProtector
from app.storage import Database


def test_split():
    text = "这是第一句。" * 500
    parts = split_long_text(text, 300)
    assert len(parts) > 1
    assert all(len(p) <= 320 for p in parts)


def test_glossary():
    p = GlossaryProtector([{"source": "用神", "target": "Dụng thần", "case_sensitive": True}])
    protected, mapping = p.protect("用神旺相")
    assert "用神" not in protected
    restored, missing = p.restore(protected, mapping)
    assert restored == "Dụng thần旺相"
    assert not missing


def test_db():
    with tempfile.TemporaryDirectory() as td:
        db = Database(Path(td) / "test.sqlite3")
        pid = db.create_project("x", "a.txt", ".txt", "b.txt", {})
        db.add_segments(pid, [{"seq": 0, "text": "你好", "meta": {}}])
        rows = db.next_pending(pid, 5, 1000)
        assert len(rows) == 1
        db.complete_segment(rows[0]["id"], "Xin chào")
        assert db.project_finished(pid)


if __name__ == "__main__":
    test_split(); test_glossary(); test_db(); print("OK")


def test_prompt_parse():
    from app.engine import build_batch_prompt, parse_batch, build_single_prompt
    prompt = build_batch_prompt([(1, "你好"), (2, "世界")])
    assert "Chinese (Simplified)" in prompt
    parsed = parse_batch("<<<SEG_000001>>>\nXin chào\n<<<SEG_000002>>>\nThế giới", [1, 2])
    assert parsed == {1: "Xin chào", 2: "Thế giới"}
    assert "Chinese (Traditional)" in build_single_prompt("你好", "Chinese (Traditional)")
