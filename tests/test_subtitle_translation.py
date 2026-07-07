from __future__ import annotations

import asyncio

from src.config.constants import ENGINE_API, ENGINE_WEB
from src.database.db import Database
from src.database.repositories import CaptureVersionRepository, HistoryRepository
from src.engines.deepseek_web import BrowserClosedByUserError, WebTranslationResult
from src.models.translation_task import TranslationRequest
from src.services.capture_service import CaptureService
from src.services.export_service import ExportService
from src.services.history_service import HistoryService
from src.services.subtitle_translation import (
    build_srt_continuation_prompt,
    clean_srt_response,
    merge_srt_outputs,
    parse_srt,
    srt_completion_report,
)
from src.services.translation_service import TranslationService


SAMPLE_SRT = """3946
03:12:52,300 --> 03:12:54,566
으아

3947
03:12:55,800 --> 03:12:56,600
으아
"""

THREE_BLOCK_SRT = """1
00:00:01,000 --> 00:00:02,000
Hello

2
00:00:03,000 --> 00:00:04,000
World

3
00:00:05,000 --> 00:00:06,000
Again
"""


def test_parse_srt_keeps_timing_and_text() -> None:
    segments = parse_srt(SAMPLE_SRT)

    assert segments[0].index_label == "3946"
    assert segments[0].timecode == "03:12:52,300 --> 03:12:54,566"
    assert segments[0].text == "으아"


def test_clean_srt_response_strips_code_block_chrome() -> None:
    response = """srt
复制
下载
966
00:44:04,966 --> 00:44:06,499
该怎么做好

967
00:44:38,766 --> 00:44:39,566
医生的
"""

    cleaned = clean_srt_response(response)

    assert cleaned.startswith("966\n00:44:04,966 --> 00:44:06,499\n该怎么做好")
    assert "复制" not in cleaned
    assert "下载" not in cleaned


def test_clean_srt_response_drops_deepseek_answer_footer() -> None:
    response = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界

本回答由 AI 生成，内容仅供参考，请仔细甄别
"""

    cleaned = clean_srt_response(response)

    assert "本回答由" not in cleaned
    assert len(parse_srt(cleaned)) == 2


def test_clean_srt_response_drops_deepseek_refusal_footer() -> None:
    response = """1
00:00:01,000 --> 00:00:02,000
你好

你好，这个问题我暂时无法回答，让我们换个话题再聊聊吧。
"""

    cleaned = clean_srt_response(response)

    assert "暂时无法回答" not in cleaned
    assert len(parse_srt(cleaned)) == 1


def test_clean_srt_response_drops_deepseek_reasoning_chatter() -> None:
    response = """正在思考
已思考（用时 11 秒）
1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界

用户要求将给定的日文SRT字幕文件直接翻译成中文
这些要求包括保持时间轴
"""

    cleaned = clean_srt_response(response)

    assert "用户要求" not in cleaned
    assert "这些要求" not in cleaned
    assert len(parse_srt(cleaned)) == 2


def test_clean_srt_response_keeps_subtitle_text_that_looks_like_chatter() -> None:
    response = """已思考（用时 8 秒）
用户要求只输出 SRT。

276
00:11:46,333 --> 00:11:46,999
淋巴

277
00:11:47,000 --> 00:11:48,100
在流通呢

278
00:11:48,566 --> 00:11:50,132
这里要这样

279
00:11:50,900 --> 00:11:53,066
就是这里吧 你看
"""

    cleaned = clean_srt_response(response)

    assert "278\n00:11:48,566 --> 00:11:50,132\n这里要这样" in cleaned
    assert "279\n00:11:50,900 --> 00:11:53,066\n就是这里吧 你看" in cleaned
    assert len(parse_srt(cleaned)) == 4


def test_clean_srt_response_drops_incomplete_streamed_block_fragment() -> None:
    response = """1
00:00:08,666 --> 00:00:09,466
啊

2
00:00:11,500 --> 00:00:12,300
差不多
3
00:00

3
00:00:12,366 --> 00:00:13,266
跪了
"""

    cleaned = clean_srt_response(response)

    assert "差不多\n3\n00:00" not in cleaned
    assert "2\n00:00:11,500 --> 00:00:12,300\n差不多" in cleaned
    assert "3\n00:00:12,366 --> 00:00:13,266\n跪了" in cleaned
    assert len(parse_srt(cleaned)) == 3


def test_clean_srt_response_drops_trailing_incomplete_block_after_blank_line() -> None:
    response = """1
00:00:08,666 --> 00:00:09,466
啊

2
00:00:11,500 --> 00:00:12,300
差不多

3
00:00
"""

    cleaned = clean_srt_response(response)

    assert cleaned == (
        "1\n00:00:08,666 --> 00:00:09,466\n啊\n\n"
        "2\n00:00:11,500 --> 00:00:12,300\n差不多\n"
    )
    assert "3\n00:00" not in cleaned


def test_clean_srt_response_drops_partial_next_timecode_with_arrow() -> None:
    response = """264
00:11:32,933 --> 00:11:33,399
肋骨
265
00:11:33,400 --> 00:11:34,5

265
00:11:33,400 --> 00:11:34,566
都要断了哦
"""

    cleaned = clean_srt_response(response)

    assert "肋骨\n265\n00:11:33,400 --> 00:11:34,5" not in cleaned
    assert "264\n00:11:32,933 --> 00:11:33,399\n肋骨" in cleaned
    assert "265\n00:11:33,400 --> 00:11:34,566\n都要断了哦" in cleaned


def test_clean_srt_response_skips_reasoning_between_continued_srt_runs() -> None:
    response = """1420
01:01:08,133 --> 01:01:08,933
奶

1421
01:01:09,566 --> 01:01:10,366
子

1422
01:01:12,600 --> 01:01:13,400
哥哥

1423
01:01:14,966 --> 01:01:16,999
哥哥

1424
01

已思考（用时 12 秒）

我们被要求从第1424条开始翻译，直至结束。
开始输出从1424条开始的翻译结果。

1424
01:01:17,466 --> 01:01:19,566
哥哥 棒多了

1425
01:01:22,000 --> 01:01:22,800
喂
"""

    cleaned = clean_srt_response(response)

    assert "已思考" not in cleaned
    assert "我们被要求" not in cleaned
    assert "1424\n01\n" not in cleaned
    assert "1423\n01:01:14,966 --> 01:01:16,999\n哥哥" in cleaned
    assert "1424\n01:01:17,466 --> 01:01:19,566\n哥哥 棒多了" in cleaned
    assert "1425\n01:01:22,000 --> 01:01:22,800\n喂" in cleaned
    assert [segment.index_label for segment in parse_srt(cleaned)] == [
        "1420",
        "1421",
        "1422",
        "1423",
        "1424",
        "1425",
    ]


def test_clean_srt_response_drops_plain_text_between_srt_runs() -> None:
    response = """1
00:00:01,000 --> 00:00:02,000
你好

下面是后续翻译结果：

2
00:00:03,000 --> 00:00:04,000
世界
"""

    cleaned = clean_srt_response(response)

    assert "下面是后续翻译结果" not in cleaned
    assert cleaned == (
        "1\n00:00:01,000 --> 00:00:02,000\n你好\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\n世界\n"
    )


def test_clean_srt_response_returns_empty_for_reasoning_without_srt() -> None:
    response = """已思考（用时 6 秒）
嗯，用户要求把这个日文SRT字幕文件翻译成中文。
这些要求包括保持时间轴。
"""

    cleaned = clean_srt_response(response)

    assert cleaned == ""


def test_srt_completion_report_detects_missing_tail() -> None:
    partial = """1
00:00:01,000 --> 00:00:02,000
你好
"""

    report = srt_completion_report(THREE_BLOCK_SRT, partial)

    assert report.total_count == 3
    assert report.completed_count == 1
    assert [segment.index_label for segment in report.missing_segments] == ["2", "3"]


def test_srt_completion_uses_highest_covered_segment_not_early_gap() -> None:
    source = "\n\n".join(
        f"{index}\n00:00:{index:02d},000 --> 00:00:{index:02d},500\n源{index}"
        for index in range(1, 6)
    )
    translated = """1
00:00:01,000 --> 00:00:01,500
译1

3
00:00:03,000 --> 00:00:03,500
译3

4
00:00:04,000 --> 00:00:04,500
译4
"""

    report = srt_completion_report(source, translated)

    assert report.completed_count == 4
    assert report.covered_count == 3
    assert [segment.index_label for segment in report.internal_missing_segments] == ["2"]
    assert [segment.index_label for segment in report.missing_segments] == ["5"]
    assert [segment.index_label for segment in report.uncovered_segments] == ["2", "5"]


def test_continuation_prompt_can_only_list_internal_gaps() -> None:
    source = "\n\n".join(
        f"{index}\n00:00:{index:02d},000 --> 00:00:{index:02d},500\n源{index}"
        for index in range(1, 6)
    )
    missing = parse_srt(source)[1:2]

    prompt = build_srt_continuation_prompt(
        original_prompt=f"请翻译：\n\n{source}",
        source_text=source,
        missing_segments=missing,
        completed_count=4,
        total_count=5,
        continuation_mode="listed",
    )

    assert "只翻译下面列出的缺失 SRT 字幕" in prompt
    assert "只从第 2 条开始" not in prompt
    assert "3\n00:00:03,000" not in prompt


def test_merge_srt_outputs_uses_original_timing_and_continuation_text() -> None:
    first = """1
00:00:01,000 --> 00:00:02,000
你好
"""
    continuation = """2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来
"""

    merged = merge_srt_outputs(THREE_BLOCK_SRT, [first, continuation])

    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in merged
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in merged
    assert "3\n00:00:05,000 --> 00:00:06,000\n再来" in merged
    assert srt_completion_report(THREE_BLOCK_SRT, merged).is_complete


def test_merge_srt_outputs_prefers_later_capture_for_same_segment() -> None:
    early_stream_fragment = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界
3
00:00
"""
    later_clean_capture = """2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来
"""

    merged = merge_srt_outputs(
        THREE_BLOCK_SRT,
        [early_stream_fragment, later_clean_capture],
    )

    assert "世界\n3\n00:00" not in merged
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in merged
    assert "3\n00:00:05,000 --> 00:00:06,000\n再来" in merged


def test_srt_completion_ignores_untranslated_source_copy() -> None:
    copied_source = THREE_BLOCK_SRT

    report = srt_completion_report(THREE_BLOCK_SRT, copied_source)

    assert report.completed_count == 0
    assert report.first_missing is not None
    assert report.first_missing.index_label == "1"


def test_srt_completion_ignores_partial_source_copy_continuation() -> None:
    translated_then_source_copy = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
World

3
00:00:05,000 --> 00:00:06,000
Again
"""

    report = srt_completion_report(THREE_BLOCK_SRT, translated_then_source_copy)
    merged = merge_srt_outputs(THREE_BLOCK_SRT, [translated_then_source_copy])

    assert report.covered_count == 1
    assert [segment.index_label for segment in report.uncovered_segments] == ["2", "3"]
    assert "World" not in merged
    assert "Again" not in merged
    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in merged


def test_single_identical_missing_segment_is_accepted_as_unchanged_translation() -> None:
    source = """1
00:00:01,000 --> 00:00:02,000
こんにちは

2
00:00:03,000 --> 00:00:04,000
一
"""
    translated = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
一
"""

    report = srt_completion_report(source, translated)
    merged = merge_srt_outputs(source, [translated])

    assert report.is_complete
    assert "2\n00:00:03,000 --> 00:00:04,000\n一" in merged


def test_listed_short_cjk_identical_segments_are_inserted_as_valid_translation() -> None:
    source = """546
00:32:47,566 --> 00:32:48,366
五

547
00:32:49,600 --> 00:32:50,400
四

548
00:32:51,766 --> 00:32:52,566
三

549
00:32:54,466 --> 00:32:55,266
二

550
00:32:56,533 --> 00:32:57,333
一
"""
    browser_output = source

    report = srt_completion_report(source, browser_output)
    merged = merge_srt_outputs(source, [browser_output])

    assert report.is_complete
    assert "546\n00:32:47,566 --> 00:32:48,366\n五" in merged
    assert "550\n00:32:56,533 --> 00:32:57,333\n一" in merged


def test_short_symbol_identical_segments_are_kept_as_valid_translation() -> None:
    source = """1
00:00:01,000 --> 00:00:02,000
♪

2
00:00:03,000 --> 00:00:04,000
...
"""

    report = srt_completion_report(source, source)
    merged = merge_srt_outputs(source, [source])

    assert report.is_complete
    assert "1\n00:00:01,000 --> 00:00:02,000\n♪" in merged
    assert "2\n00:00:03,000 --> 00:00:04,000\n..." in merged


def test_single_latin_source_copy_is_still_rejected() -> None:
    source = """1
00:00:01,000 --> 00:00:02,000
World
"""

    report = srt_completion_report(source, source)
    merged = merge_srt_outputs(source, [source])

    assert report.covered_count == 0
    assert merged == ""


def test_source_copy_with_wrong_index_but_same_timecode_is_rejected() -> None:
    source = """1
00:00:01,000 --> 00:00:02,000
Hello

2
00:00:03,000 --> 00:00:04,000
World
"""
    translated = """11
00:00:01,000 --> 00:00:02,000
Hello

12
00:00:03,000 --> 00:00:04,000
World
"""

    report = srt_completion_report(source, translated)
    merged = merge_srt_outputs(source, [translated])

    assert report.covered_count == 0
    assert report.missing_segments == tuple(parse_srt(source))
    assert merged == ""


def test_build_srt_continuation_prompt_replaces_source_with_missing_tail() -> None:
    report = srt_completion_report(
        THREE_BLOCK_SRT,
        "1\n00:00:01,000 --> 00:00:02,000\n你好\n",
    )
    prompt = build_srt_continuation_prompt(
        original_prompt=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
        source_text=THREE_BLOCK_SRT,
        missing_segments=report.missing_segments,
        completed_count=report.completed_count,
        total_count=report.total_count,
    )

    assert "第 2 条开始" in prompt
    assert "World" in prompt
    assert "Again" in prompt
    assert "Hello" not in prompt


class _ApiEngine:
    async def translate(self, prompt_text, on_log=None, **kwargs):
        return """```srt
3946
03:12:52,300 --> 03:12:54,566
啊

3947
03:12:55,800 --> 03:12:56,600
啊
```"""


class _UnusedWebEngine:
    pass


def test_translation_service_cleans_srt_code_block_without_json_rebuild(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=_UnusedWebEngine(),
    )

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=SAMPLE_SRT,
                prompt_text="prompt",
                engine=ENGINE_API,
            )
        )
    )

    assert result.status == "success"
    assert "```" not in result.translated_text
    assert "03:12:52,300 --> 03:12:54,566\n啊" in result.translated_text


class _CompletingWebEngine:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.translate_calls = 0

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.translate_calls += 1
        self.prompts.append(prompt_text)
        outputs: list[str] = []
        first_output = """1
00:00:01,000 --> 00:00:02,000
你好
"""
        on_capture(first_output, "snapshot_capture")
        outputs.append(first_output)

        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            next_prompt = next_prompt_callback(tuple(outputs))
            if next_prompt:
                self.prompts.append(next_prompt)
                second_output = """2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来
"""
                on_capture(second_output, "snapshot_capture")
                outputs.append(second_output)
                next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _NewWindowCompletingWebEngine:
    def __init__(self) -> None:
        self.start_new_page_flags: list[object] = []
        self.prompts: list[str] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.prompts.append(prompt_text)
        start_new_page = kwargs.get("start_new_page")
        self.start_new_page_flags.append(start_new_page)
        next_prompt_callback = kwargs.get("next_prompt_callback")
        outputs: list[str] = []
        if start_new_page:
            output = """2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来
"""
            on_capture(output, "snapshot_capture")
            outputs.append(output)
            if next_prompt_callback is not None:
                next_prompt_callback(tuple(outputs))
        else:
            output = """1
00:00:01,000 --> 00:00:02,000
你好
"""
            on_capture(output, "snapshot_capture")
            outputs.append(output)
            if next_prompt_callback is not None:
                for _ in range(4):
                    decision = next_prompt_callback(tuple(outputs))
                    if not decision:
                        break
                    self.prompts.append(decision)
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _NewWindowStillIncompleteWebEngine:
    def __init__(self) -> None:
        self.start_new_page_flags: list[object] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        start_new_page = kwargs.get("start_new_page")
        self.start_new_page_flags.append(start_new_page)
        if start_new_page:
            output = """2
00:00:03,000 --> 00:00:04,000
世界
"""
        else:
            output = """1
00:00:01,000 --> 00:00:02,000
你好
"""
        on_capture(output, "snapshot_capture")
        outputs = [output]
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None and not start_new_page:
            for _ in range(4):
                decision = next_prompt_callback(tuple(outputs))
                if not decision:
                    break
        return WebTranslationResult(
            latest_text=output,
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _NewWindowIdenticalFinalSegmentWebEngine:
    def __init__(self) -> None:
        self.start_new_page_flags: list[object] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        start_new_page = kwargs.get("start_new_page")
        self.start_new_page_flags.append(start_new_page)
        if start_new_page:
            output = """3
00:00:05,000 --> 00:00:06,000
一
"""
        else:
            output = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界
"""
        on_capture(output, "snapshot_capture")
        outputs = [output]
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None and not start_new_page:
            for _ in range(4):
                decision = next_prompt_callback(tuple(outputs))
                if not decision:
                    break
        if next_prompt_callback is not None and start_new_page:
            next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=output,
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _SparseLateSegmentsThenCompletingWebEngine:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.prompts.append(prompt_text)
        sparse_output = """4
00:00:07,000 --> 00:00:08,000
第四
"""
        outputs = [sparse_output]
        on_capture(sparse_output, "mutation_capture")
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            continuation_prompt = next_prompt_callback(tuple(outputs))
            self.prompts.append(continuation_prompt or "")
            if continuation_prompt:
                completed_output = """1
00:00:01,000 --> 00:00:02,000
第一

2
00:00:03,000 --> 00:00:04,000
第二

3
00:00:05,000 --> 00:00:06,000
第三

4
00:00:07,000 --> 00:00:08,000
第四

5
00:00:09,000 --> 00:00:10,000
第五
"""
                outputs.append(completed_output)
                on_capture(completed_output, "snapshot_capture")
                next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _ErrorThenCompletingWebEngine:
    def __init__(self) -> None:
        self.decisions: list[object] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        first_output = """1
00:00:01,000 --> 00:00:02,000
你好
"""
        error_output = first_output + "\n\n你好，这个问题我暂时无法回答，让我们换个话题再聊聊吧。"
        on_capture(error_output, "snapshot_capture")
        outputs = [error_output]
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            decision = next_prompt_callback(tuple(outputs))
            self.decisions.append(decision)
            if decision:
                second_output = """2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来
"""
                on_capture(second_output, "snapshot_capture")
                outputs.append(second_output)
                next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _SourceCopyThenCompletingWebEngine:
    def __init__(self) -> None:
        self.decisions: list[str | None] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        first_output = """1
00:00:01,000 --> 00:00:02,000
你好
"""
        source_copy_output = """2
00:00:03,000 --> 00:00:04,000
World

3
00:00:05,000 --> 00:00:06,000
Again
"""
        final_output = """2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来
"""
        outputs = [first_output]
        on_capture(first_output, "snapshot_capture")
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            first_decision = next_prompt_callback(tuple(outputs))
            self.decisions.append(first_decision)
            if first_decision:
                outputs.append(source_copy_output)
                on_capture(source_copy_output, "snapshot_capture")
                second_decision = next_prompt_callback(tuple(outputs))
                self.decisions.append(second_decision)
                if second_decision:
                    outputs.append(final_output)
                    on_capture(final_output, "snapshot_capture")
                    self.decisions.append(next_prompt_callback(tuple(outputs)))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _ReasoningThenCompletingWebEngine:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.enable_deep_thinking: object = None

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.prompts.append(prompt_text)
        self.enable_deep_thinking = kwargs.get("enable_deep_thinking")
        reasoning_output = """正在思考
嗯，用户要求把这个 SRT 字幕文件翻译成中文，并且给出了非常详细的指令。
这些要求包括保持时间轴和格式。
"""
        outputs = [reasoning_output]
        on_capture(reasoning_output, "mutation_capture")
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            retry_prompt = next_prompt_callback(tuple(outputs))
            self.prompts.append(retry_prompt or "")
            if retry_prompt:
                translated = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来
"""
                outputs.append(translated)
                on_capture(translated, "snapshot_capture")
                next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _StoppedWebEngine:
    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        assert kwargs.get("should_stop") is not None
        partial = """```srt
复制
1
00:00:01,000 --> 00:00:02,000
你好
```"""
        on_capture(partial, "stop_requested_capture")
        return WebTranslationResult(
            latest_text=partial,
            continue_click_count=0,
            outputs=(partial,),
            stopped_by_user=True,
        )


class _StoppedConversationWebEngine:
    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        raw_page_text = """正在思考
已思考（用时 11 秒）
用户要求将给定的日文SRT字幕文件直接翻译成中文

1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界

这些要求包括保持时间轴
"""
        on_capture(raw_page_text, "stop_requested_capture")
        return WebTranslationResult(
            latest_text=raw_page_text,
            continue_click_count=0,
            outputs=(raw_page_text,),
            stopped_by_user=True,
        )


class _StoppedAfterReasoningWebEngine:
    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        valid_partial = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界
"""
        raw_reasoning = """已思考（用时 6 秒）
嗯，用户要求把这个日文SRT字幕文件翻译成中文，并且给出了非常详细的指令。
这些要求包括保留原文件时间轴。
"""
        on_capture(valid_partial, "snapshot_capture")
        on_capture(raw_reasoning, "stop_requested_capture")
        return WebTranslationResult(
            latest_text=raw_reasoning,
            continue_click_count=0,
            outputs=(valid_partial, raw_reasoning),
            stopped_by_user=True,
        )


class _BrowserClosedAfterReasoningCaptureWebEngine:
    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        valid_partial = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界
"""
        raw_reasoning = """正在思考
用户要求将给定的日文SRT字幕文件直接翻译成中文
这些要求包括保持时间轴和格式
"""
        on_capture(valid_partial, "snapshot_capture")
        on_capture(raw_reasoning, "snapshot_capture")
        raise BrowserClosedByUserError("浏览器已关闭，任务已取消。")


class _AlreadyCompleteWebEngine:
    def __init__(self) -> None:
        self.capture_complete_result: bool | None = None

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        complete_output = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界

3
00:00:05,000 --> 00:00:06,000
再来

本回答由 AI 生成，内容仅供参考，请仔细甄别
"""
        on_capture(complete_output, "target_complete_capture")
        capture_complete_callback = kwargs.get("capture_complete_callback")
        if capture_complete_callback is not None:
            self.capture_complete_result = bool(capture_complete_callback((complete_output,)))
        return WebTranslationResult(
            latest_text=complete_output,
            continue_click_count=0,
            outputs=(complete_output,),
        )


class _InternalGapThenTailCompletingWebEngine:
    def __init__(self) -> None:
        self.decisions: list[str | None] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        outputs: list[str] = []
        first_output = """1
00:00:01,000 --> 00:00:01,500
译1

3
00:00:03,000 --> 00:00:03,500
译3

4
00:00:04,000 --> 00:00:04,500
译4
"""
        outputs.append(first_output)
        on_capture(first_output, "snapshot_capture")
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            tail_prompt = next_prompt_callback(tuple(outputs))
            self.decisions.append(tail_prompt)
            if tail_prompt:
                tail_output = """5
00:00:05,000 --> 00:00:05,500
译5
"""
                outputs.append(tail_output)
                on_capture(tail_output, "snapshot_capture")
                internal_prompt = next_prompt_callback(tuple(outputs))
                self.decisions.append(internal_prompt)
                if internal_prompt:
                    internal_output = """2
00:00:02,000 --> 00:00:02,500
译2
"""
                    outputs.append(internal_output)
                    on_capture(internal_output, "snapshot_capture")
                    self.decisions.append(next_prompt_callback(tuple(outputs)))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


def _numbered_srt(
    start: int,
    end: int,
    *,
    text_prefix: str = "src",
) -> str:
    return "\n\n".join(
        f"{index}\n00:00:{index:02d},000 --> 00:00:{index:02d},500\n{text_prefix}{index}"
        for index in range(start, end + 1)
    )


class _LargeInternalGapThenCompletingWebEngine:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.prompts.append(prompt_text)
        first_output = (
            _numbered_srt(1, 20, text_prefix="tr")
            + "\n\n"
            + _numbered_srt(51, 60, text_prefix="tr")
        )
        outputs = [first_output]
        on_capture(first_output, "snapshot_capture")
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            continuation_prompt = next_prompt_callback(tuple(outputs))
            self.prompts.append(continuation_prompt or "")
            if continuation_prompt:
                completed_output = _numbered_srt(21, 60, text_prefix="tr")
                outputs.append(completed_output)
                on_capture(completed_output, "snapshot_capture")
                next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _LargeInternalGapWithTailThenCompletingWebEngine:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.prompts.append(prompt_text)
        first_output = (
            _numbered_srt(1, 45, text_prefix="tr")
            + "\n\n"
            + _numbered_srt(76, 80, text_prefix="tr")
        )
        outputs = [first_output]
        on_capture(first_output, "snapshot_capture")
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            continuation_prompt = next_prompt_callback(tuple(outputs))
            self.prompts.append(continuation_prompt or "")
            if continuation_prompt:
                completed_output = _numbered_srt(46, 80, text_prefix="tr")
                outputs.append(completed_output)
                on_capture(completed_output, "snapshot_capture")
                next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


class _StreamingGapFillWebEngine:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def translate(self, prompt_text, on_capture, on_log=None, **kwargs):
        self.prompts.append(prompt_text)
        first_output = (
            _numbered_srt(1, 45, text_prefix="tr")
            + "\n\n"
            + _numbered_srt(71, 75, text_prefix="tr")
        )
        outputs = [first_output]
        on_capture(first_output, "snapshot_capture")
        next_prompt_callback = kwargs.get("next_prompt_callback")
        if next_prompt_callback is not None:
            continuation_prompt = next_prompt_callback(tuple(outputs))
            self.prompts.append(continuation_prompt or "")
            if continuation_prompt:
                for end in (50, 55, 80):
                    streamed_output = _numbered_srt(46, end, text_prefix="tr")
                    outputs.append(streamed_output)
                    on_capture(streamed_output, "mutation_capture")
                next_prompt_callback(tuple(outputs))
        return WebTranslationResult(
            latest_text=outputs[-1],
            continue_click_count=0,
            outputs=tuple(outputs),
        )


def test_web_srt_translation_resends_missing_tail_and_merges(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _CompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    emitted_texts: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
        )
    )

    assert result.status == "success"
    assert web_engine.translate_calls == 1
    assert len(web_engine.prompts) == 2
    assert "Hello" not in web_engine.prompts[1]
    assert "World" in web_engine.prompts[1]
    assert "Again" in web_engine.prompts[1]
    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in result.translated_text
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in result.translated_text
    assert "3\n00:00:05,000 --> 00:00:06,000\n再来" in result.translated_text
    assert srt_completion_report(THREE_BLOCK_SRT, result.translated_text).is_complete
    assert all(
        text.strip()
        != "2\n00:00:03,000 --> 00:00:04,000\n世界\n\n3\n00:00:05,000 --> 00:00:06,000\n再来"
        for text in emitted_texts
    )
    assert emitted_texts[-1] == result.translated_text


def test_web_srt_continuation_prefers_tail_before_internal_gap(tmp_path) -> None:
    source = "\n\n".join(
        f"{index}\n00:00:{index:02d},000 --> 00:00:{index:02d},500\n源{index}"
        for index in range(1, 6)
    )
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _InternalGapThenTailCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    logs: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=source,
                prompt_text=f"请翻译以下 SRT：\n\n{source}",
                engine=ENGINE_WEB,
            ),
            on_log=logs.append,
        )
    )

    assert result.status == "success"
    assert web_engine.decisions[0] is not None
    assert "5\n00:00:05,000 --> 00:00:05,500\n源5" in web_engine.decisions[0]
    assert "2\n00:00:02,000 --> 00:00:02,500\n源2" not in web_engine.decisions[0]
    assert web_engine.decisions[1] is not None
    assert "只翻译下面列出的缺失 SRT 字幕" in web_engine.decisions[1]
    assert "2\n00:00:02,000 --> 00:00:02,500\n源2" in web_engine.decisions[1]
    assert "只从第 2 条开始" not in web_engine.decisions[1]
    assert any("避免从早期编号重译整段" in message for message in logs)
    assert srt_completion_report(source, result.translated_text).is_complete


def test_web_srt_large_internal_gap_restarts_from_gap_instead_of_listed_prompt(tmp_path) -> None:
    source = _numbered_srt(1, 60)
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _LargeInternalGapThenCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    logs: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=source,
                prompt_text=f"请翻译以下 SRT：\n\n{source}",
                engine=ENGINE_WEB,
            ),
            on_log=logs.append,
        )
    )

    assert result.status == "success"
    assert len(web_engine.prompts) >= 2
    assert "请只从第 21 条开始翻译" in web_engine.prompts[1]
    assert "60\n00:00:60,000 --> 00:00:60,500\nsrc60" in web_engine.prompts[1]
    assert "列出的缺失 SRT 字幕" not in web_engine.prompts[1]
    assert any("内部大块缺口" in message for message in logs)
    assert srt_completion_report(source, result.translated_text).is_complete


def test_web_srt_large_internal_gap_with_tail_does_not_jump_to_last_seen_number(tmp_path) -> None:
    source = _numbered_srt(1, 80)
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _LargeInternalGapWithTailThenCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    logs: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=source,
                prompt_text=f"请翻译以下 SRT：\n\n{source}",
                engine=ENGINE_WEB,
            ),
            on_log=logs.append,
        )
    )

    assert result.status == "success"
    assert len(web_engine.prompts) >= 2
    assert "请只从第 46 条开始翻译" in web_engine.prompts[1]
    assert "请只从第 76 条开始翻译" not in web_engine.prompts[1]
    assert "80\n00:00:80,000 --> 00:00:80,500\nsrc80" in web_engine.prompts[1]
    assert any("内部大块缺口" in message for message in logs)
    assert srt_completion_report(source, result.translated_text).is_complete


def test_web_srt_gap_fill_is_emitted_incrementally_without_showing_late_sparse_tail(tmp_path) -> None:
    source = _numbered_srt(1, 80)
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _StreamingGapFillWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    emitted_texts: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=source,
                prompt_text=f"请翻译以下 SRT：\n\n{source}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
        )
    )

    assert result.status == "success"
    initial_display = next(text for text in emitted_texts if "45\n00:00:45" in text)
    assert "76\n00:00:76" not in initial_display
    partial_display = next(text for text in emitted_texts if "50\n00:00:50" in text)
    assert "49\n00:00:49" in partial_display
    assert "76\n00:00:76" not in partial_display
    assert "80\n00:00:80" in emitted_texts[-1]
    assert srt_completion_report(source, emitted_texts[-1]).is_complete


def test_web_srt_incomplete_after_current_conversation_opens_new_window(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _NewWindowCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    logs: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_log=logs.append,
        )
    )

    assert result.status == "success"
    assert web_engine.start_new_page_flags == [False, True]
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in result.translated_text
    assert "3\n00:00:05,000 --> 00:00:06,000\n再来" in result.translated_text
    assert srt_completion_report(THREE_BLOCK_SRT, result.translated_text).is_complete
    assert any("准备打开新窗口补译第 2 条及之后" in message for message in logs)
    assert any("新窗口补译第 1 轮完成，当前覆盖 3/3 条" in message for message in logs)


def test_web_srt_final_warning_uses_verified_coverage_after_new_window(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _NewWindowStillIncompleteWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    logs: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_log=logs.append,
        )
    )

    assert result.status == "warning"
    assert "当前覆盖 2/3 条" in result.note
    assert web_engine.start_new_page_flags == [False, True, True]
    assert "3\n00:00:05,000 --> 00:00:06,000\nAgain" not in result.translated_text
    assert any("新窗口补译第 1 轮完成，当前覆盖 2/3 条" in message for message in logs)


def test_web_srt_new_window_identical_final_segment_is_inserted(tmp_path) -> None:
    source = """1
00:00:01,000 --> 00:00:02,000
Hello

2
00:00:03,000 --> 00:00:04,000
World

3
00:00:05,000 --> 00:00:06,000
一
"""
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _NewWindowIdenticalFinalSegmentWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=source,
                prompt_text=f"请翻译以下 SRT：\n\n{source.strip()}",
                engine=ENGINE_WEB,
            )
        )
    )

    assert result.status == "success"
    assert web_engine.start_new_page_flags == [False, True]
    assert "3\n00:00:05,000 --> 00:00:06,000\n一" in result.translated_text
    assert srt_completion_report(source, result.translated_text).is_complete


def test_web_srt_sparse_late_capture_restarts_from_first_prefix_gap(tmp_path) -> None:
    source = """1
00:00:01,000 --> 00:00:02,000
one

2
00:00:03,000 --> 00:00:04,000
two

3
00:00:05,000 --> 00:00:06,000
three

4
00:00:07,000 --> 00:00:08,000
four

5
00:00:09,000 --> 00:00:10,000
five
"""
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _SparseLateSegmentsThenCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    logs: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=source,
                prompt_text=f"请翻译以下 SRT：\n\n{source.strip()}",
                engine=ENGINE_WEB,
            ),
            on_log=logs.append,
        )
    )

    assert result.status == "success"
    assert "请只从第 1 条开始翻译" in web_engine.prompts[1]
    assert any("稀疏片段" in message for message in logs)
    assert srt_completion_report(source, result.translated_text).is_complete


def test_web_srt_error_continuation_keeps_same_conversation_and_srt_output(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _ErrorThenCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )

    emitted_texts: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
        )
    )

    assert result.translated_text
    assert web_engine.decisions
    assert isinstance(web_engine.decisions[0], str)
    assert "你好，这个问题我暂时无法回答" not in result.translated_text
    assert all("你好，这个问题我暂时无法回答" not in text for text in emitted_texts)
    assert srt_completion_report(THREE_BLOCK_SRT, result.translated_text).is_complete


def test_web_srt_source_copy_continuation_is_not_accepted_as_translation(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _SourceCopyThenCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    emitted_texts: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
        )
    )

    assert result.status == "success"
    assert len([decision for decision in web_engine.decisions if decision]) == 2
    assert "World" not in result.translated_text
    assert "Again" not in result.translated_text
    assert all("World" not in text and "Again" not in text for text in emitted_texts)
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in result.translated_text
    assert "3\n00:00:05,000 --> 00:00:06,000\n再来" in result.translated_text
    assert srt_completion_report(THREE_BLOCK_SRT, result.translated_text).is_complete


def test_web_srt_reasoning_only_capture_retries_without_polluting_result(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _ReasoningThenCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    emitted_texts: list[str] = []
    statuses: list[dict[str, object]] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
            on_status=statuses.append,
        )
    )

    assert web_engine.enable_deep_thinking is True
    assert "不要输出分析" in web_engine.prompts[0]
    assert "上一轮没有输出任何 SRT 格式译文" in web_engine.prompts[1]
    assert statuses[1]["capture_status"] == "mutation_capture"
    assert statuses[1]["subtitle_completed_count"] == 0
    assert "用户要求" not in result.translated_text
    assert all("用户要求" not in text for text in emitted_texts)
    assert result.status == "success"
    assert srt_completion_report(THREE_BLOCK_SRT, result.translated_text).is_complete


def test_small_web_srt_flow_input_output_export_truncation_and_continuation(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _SourceCopyThenCompletingWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    emitted_texts: list[str] = []
    statuses: list[dict[str, object]] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
            on_status=statuses.append,
        )
    )

    record = history_service.get(result.history_id or 0)
    assert record is not None
    export_path = tmp_path / "translated.srt"
    ExportService().export_srt(record, export_path)
    exported = export_path.read_text(encoding="utf-8-sig")

    assert web_engine.decisions[0] is not None
    assert web_engine.decisions[1] is not None
    assert result.status == "success"
    assert statuses[-1]["capture_status"] == "final_selected"
    assert emitted_texts[-1] == result.translated_text
    assert "Hello" not in result.translated_text
    assert "World" not in result.translated_text
    assert "Again" not in result.translated_text
    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in result.translated_text
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in result.translated_text
    assert "3\n00:00:05,000 --> 00:00:06,000\n再来" in result.translated_text
    assert exported == result.translated_text.strip() + "\n"


def test_web_srt_stop_request_finalizes_cleaned_partial_srt(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=_StoppedWebEngine(),
    )
    emitted_texts: list[str] = []
    statuses: list[dict[str, object]] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
            on_status=statuses.append,
            should_stop=lambda: True,
        )
    )

    assert result.status == "warning"
    assert "用户已停止网页输出" in result.note
    assert "```" not in result.translated_text
    assert "复制" not in result.translated_text
    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in result.translated_text
    assert emitted_texts[-1] == result.translated_text
    assert statuses[-1]["capture_status"] == "final_selected"


def test_web_srt_stop_request_does_not_keep_conversation_text(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=_StoppedConversationWebEngine(),
    )

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            should_stop=lambda: True,
        )
    )

    assert result.status == "warning"
    assert "用户要求" not in result.translated_text
    assert "这些要求" not in result.translated_text
    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in result.translated_text
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in result.translated_text


def test_web_srt_stop_after_reasoning_keeps_last_clean_srt_on_right(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=_StoppedAfterReasoningWebEngine(),
    )
    emitted_texts: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
            should_stop=lambda: True,
        )
    )

    assert result.status == "warning"
    assert "用户要求" not in result.translated_text
    assert "这些要求" not in result.translated_text
    assert all("用户要求" not in text for text in emitted_texts)
    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in result.translated_text
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in result.translated_text
    assert emitted_texts[-1] == result.translated_text


def test_web_srt_browser_closed_uses_latest_merged_srt_not_raw_reasoning(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=_BrowserClosedAfterReasoningCaptureWebEngine(),
    )
    emitted_texts: list[str] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_text=emitted_texts.append,
        )
    )

    assert result.status == "cancelled"
    assert "用户要求" not in result.translated_text
    assert "这些要求" not in result.translated_text
    assert "1\n00:00:01,000 --> 00:00:02,000\n你好" in result.translated_text
    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in result.translated_text
    assert emitted_texts[-1] == result.translated_text


def test_web_srt_complete_output_auto_finalizes_matching_source_count(tmp_path) -> None:
    database = Database(tmp_path / "test.sqlite3")
    database.initialize()
    history_service = HistoryService(HistoryRepository(database))
    web_engine = _AlreadyCompleteWebEngine()
    service = TranslationService(
        history_service=history_service,
        capture_service=CaptureService(CaptureVersionRepository(database)),
        api_engine=_ApiEngine(),
        web_engine=web_engine,
    )
    statuses: list[dict[str, object]] = []

    result = asyncio.run(
        service.translate(
            TranslationRequest(
                source_text=THREE_BLOCK_SRT,
                prompt_text=f"请翻译以下 SRT：\n\n{THREE_BLOCK_SRT.strip()}",
                engine=ENGINE_WEB,
            ),
            on_status=statuses.append,
        )
    )

    assert web_engine.capture_complete_result is True
    assert result.status == "success"
    assert "本回答由" not in result.translated_text
    assert len(parse_srt(result.translated_text)) == len(parse_srt(THREE_BLOCK_SRT))
    assert srt_completion_report(THREE_BLOCK_SRT, result.translated_text).is_complete
    assert statuses[-1]["subtitle_completed_count"] == 3
    assert statuses[-1]["subtitle_total_count"] == 3
