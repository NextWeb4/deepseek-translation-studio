from __future__ import annotations

from src.models.history import HistoryRecord
from src.services.export_service import ExportService


def test_export_txt_and_markdown(tmp_path) -> None:
    record = HistoryRecord(
        id=1,
        source_text="source",
        translated_text="translated",
        prompt_text="prompt",
        engine="api",
        status="success",
        created_at="2026-07-04T00:00:00+08:00",
        updated_at="2026-07-04T00:00:00+08:00",
        note="note",
    )
    service = ExportService()
    txt_path = tmp_path / "out.txt"
    md_path = tmp_path / "out.md"
    srt_path = tmp_path / "out.srt"

    service.export_txt(record, txt_path)
    service.export_markdown(record, md_path)
    service.export_srt(record, srt_path)

    assert "translated" in txt_path.read_text(encoding="utf-8-sig")
    assert "## 译文" in md_path.read_text(encoding="utf-8")
    assert srt_path.read_text(encoding="utf-8-sig") == "translated\n"


def test_export_markdown_uses_longer_fence_when_prompt_contains_backticks(tmp_path) -> None:
    record = HistoryRecord(
        id=1,
        source_text="source",
        translated_text="translated",
        prompt_text='请按下面格式输出：\n```json\n{"text": "..."}\n```',
        engine="web",
        status="success",
        created_at="2026-07-04T00:00:00+08:00",
        updated_at="2026-07-04T00:00:00+08:00",
        note="",
    )
    md_path = tmp_path / "out.md"

    ExportService().export_markdown(record, md_path)

    markdown = md_path.read_text(encoding="utf-8")
    assert "````text\n" in markdown
    assert "\n````\n\n## 元数据" in markdown
