from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from src.config.constants import ERROR_MARKERS


SRT_TIMECODE_PATTERN = re.compile(
    r"^\d{2}:\d{2}:\d{2}[,.]\d{3}\s+-->\s+\d{2}:\d{2}:\d{2}[,.]\d{3}(?:\s+.*)?$"
)
SRT_INDEX_PATTERN = re.compile(r"^\d+$")


@dataclass(frozen=True)
class SubtitleSegment:
    index_label: str
    timecode: str
    text: str


@dataclass(frozen=True)
class SrtCompletionReport:
    total_count: int
    completed_count: int
    missing_segments: tuple[SubtitleSegment, ...]
    internal_missing_segments: tuple[SubtitleSegment, ...] = ()
    contiguous_completed_count: int = 0

    @property
    def is_complete(self) -> bool:
        return (
            self.total_count > 0
            and self.completed_count >= self.total_count
            and not self.internal_missing_segments
        )

    @property
    def covered_count(self) -> int:
        return max(0, self.completed_count - len(self.internal_missing_segments))

    @property
    def prefix_density(self) -> float:
        if self.completed_count <= 0:
            return 0.0
        return self.covered_count / self.completed_count

    @property
    def uncovered_segments(self) -> tuple[SubtitleSegment, ...]:
        return self.internal_missing_segments + self.missing_segments

    @property
    def first_missing(self) -> SubtitleSegment | None:
        return self.uncovered_segments[0] if self.uncovered_segments else None


class SrtOutputMerger:
    def __init__(self, source_text: str) -> None:
        self.source_segments = parse_srt(source_text)
        self._source_by_key = {
            _segment_key(segment): segment for segment in self.source_segments
        }
        self._source_by_timecode = {
            _normalize_timecode(segment.timecode): segment
            for segment in self.source_segments
        }
        self._merged_by_key: dict[tuple[str, str], SubtitleSegment] = {}

    def add_output(self, output: str) -> bool:
        changed = False
        output_segments = parse_srt(clean_srt_response(output))
        copied_source_keys = _source_copy_rejection_keys(
            self.source_segments,
            output_segments,
        )
        for segment in output_segments:
            source_segment = self._matching_source_segment(segment)
            if source_segment is None:
                continue
            if _segment_key(source_segment) in copied_source_keys:
                continue
            key = _segment_key(source_segment)
            translated_segment = SubtitleSegment(
                index_label=source_segment.index_label,
                timecode=source_segment.timecode,
                text=segment.text,
            )
            if self._merged_by_key.get(key) != translated_segment:
                self._merged_by_key[key] = translated_segment
                changed = True
        return changed

    def merge_outputs(self, outputs: list[str] | tuple[str, ...]) -> str:
        changed = False
        for output in outputs:
            changed = self.add_output(output) or changed
        return self.merged_text()

    def merged_text(self) -> str:
        merged = [
            self._merged_by_key[_segment_key(source_segment)]
            for source_segment in self.source_segments
            if _segment_key(source_segment) in self._merged_by_key
        ]
        return render_srt_segments(merged)

    def _matching_source_segment(self, segment: SubtitleSegment) -> SubtitleSegment | None:
        exact = self._source_by_key.get(_segment_key(segment))
        if exact is not None:
            return exact
        return self._source_by_timecode.get(_normalize_timecode(segment.timecode))


def parse_srt(source_text: str) -> list[SubtitleSegment]:
    normalized = source_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    blocks = re.split(r"\n\s*\n", normalized)
    segments: list[SubtitleSegment] = []
    for fallback_index, block in enumerate(blocks, 1):
        lines = [line.strip("\ufeff") for line in block.split("\n")]
        lines = [line for line in lines if line.strip()]
        if not lines:
            continue

        if len(lines) >= 2 and SRT_TIMECODE_PATTERN.match(lines[1].strip()):
            index_label = lines[0].strip()
            timecode = lines[1].strip()
            text_lines = lines[2:]
        elif SRT_TIMECODE_PATTERN.match(lines[0].strip()):
            index_label = str(fallback_index)
            timecode = lines[0].strip()
            text_lines = lines[1:]
        else:
            continue

        text = "\n".join(line.strip() for line in text_lines if line.strip())
        if text:
            segments.append(SubtitleSegment(index_label=index_label, timecode=timecode, text=text))
    return segments


def is_srt_text(source_text: str) -> bool:
    return len(parse_srt(source_text)) > 0


def enforce_srt_translation_prompt(prompt_text: str) -> str:
    directive = (
        "重要：这是 SRT 字幕翻译任务。只输出翻译后的 SRT 内容；"
        "不要输出分析、思考过程、需求解读、说明文字或原文复制。"
        "每条字幕必须保留原编号和时间轴，只翻译字幕正文。"
    )
    normalized = re.sub(r"\s+", "", prompt_text)
    if "只输出翻译后的SRT内容" in normalized and "不要输出分析" in normalized:
        return prompt_text
    return f"{directive}\n\n{prompt_text}".strip()


def clean_srt_response(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return ""

    fenced = _extract_srt_fence(normalized)
    if fenced:
        normalized = fenced.strip()

    lines = [_clean_line(line) for line in normalized.split("\n")]
    lines = _drop_code_block_chrome(lines)
    lines = _slice_from_first_srt_block(lines)
    lines = _drop_answer_footer(lines)
    return _normalize_srt_spacing(lines)


def render_srt_segments(segments: list[SubtitleSegment] | tuple[SubtitleSegment, ...]) -> str:
    blocks = [
        f"{segment.index_label}\n{segment.timecode}\n{segment.text.strip()}"
        for segment in segments
        if segment.text.strip()
    ]
    return "\n\n".join(blocks).strip() + ("\n" if blocks else "")


def srt_completion_report(source_text: str, translated_text: str) -> SrtCompletionReport:
    source_segments = parse_srt(source_text)
    if not source_segments:
        return SrtCompletionReport(0, 0, ())

    translated_segments = parse_srt(clean_srt_response(translated_text))
    if _looks_like_source_copy(source_segments, translated_segments):
        return SrtCompletionReport(len(source_segments), 0, tuple(source_segments), ())
    copied_source_keys = _source_copy_rejection_keys(source_segments, translated_segments)
    translated_by_key, translated_by_timecode = _translated_segment_maps(translated_segments)

    matched_positions: set[int] = set()
    for position, source_segment in enumerate(source_segments):
        if _segment_key(source_segment) in copied_source_keys:
            continue
        translated_segment = translated_by_key.get(_segment_key(source_segment))
        if translated_segment is None:
            translated_segment = translated_by_timecode.get(_normalize_timecode(source_segment.timecode))
        if translated_segment is None:
            continue
        matched_positions.add(position)

    completed_count = max(matched_positions) + 1 if matched_positions else 0
    contiguous_completed_count = 0
    while contiguous_completed_count in matched_positions:
        contiguous_completed_count += 1
    internal_missing_segments = tuple(
        segment
        for position, segment in enumerate(source_segments[:completed_count])
        if position not in matched_positions
    )

    return SrtCompletionReport(
        total_count=len(source_segments),
        completed_count=completed_count,
        missing_segments=tuple(source_segments[completed_count:]),
        internal_missing_segments=internal_missing_segments,
        contiguous_completed_count=contiguous_completed_count,
    )


def merge_srt_outputs(source_text: str, outputs: list[str] | tuple[str, ...]) -> str:
    source_segments = parse_srt(source_text)
    if not source_segments:
        return clean_srt_response(outputs[-1]) if outputs else ""
    return SrtOutputMerger(source_text).merge_outputs(outputs)


def build_srt_continuation_prompt(
    original_prompt: str,
    source_text: str,
    missing_segments: list[SubtitleSegment] | tuple[SubtitleSegment, ...],
    completed_count: int,
    total_count: int,
    continuation_mode: str = "tail",
) -> str:
    remaining_srt = render_srt_segments(missing_segments)
    first_missing = missing_segments[0] if missing_segments else None
    instruction = (
        "上一次 SRT 字幕翻译输出未完整结束。"
        f"当前已覆盖 {completed_count}/{total_count} 条有效译文。"
    )
    if first_missing is not None:
        if continuation_mode == "listed":
            instruction += (
                " 请只翻译下面列出的缺失 SRT 字幕；这些条目可能不连续，"
                "不要补写未列出的字幕。必须保留原始编号和时间轴，只输出 SRT 内容，不要解释。"
            )
        else:
            instruction += (
                f" 请只从第 {first_missing.index_label} 条开始翻译下面剩余的 SRT 字幕；"
                "必须保留原始编号和时间轴，只输出 SRT 内容，不要解释。"
            )
    source = source_text.strip()
    if source and source in original_prompt:
        prompt = original_prompt.replace(source, remaining_srt.strip(), 1)
    else:
        prompt = f"{original_prompt.rstrip()}\n\n原文内容：\n{remaining_srt.strip()}"
    return f"{instruction}\n\n{prompt}".strip()


def _extract_srt_fence(text: str) -> str:
    fence = re.search(r"```(?:srt|字幕|text)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return fence.group(1) if fence else ""


def _clean_line(line: str) -> str:
    return re.sub(r"[ \t\f\v]+", " ", line).strip()


def _drop_code_block_chrome(lines: list[str]) -> list[str]:
    chrome = {"srt", "复制", "下载", "copy", "download"}
    while lines and lines[0].strip().lower() in chrome:
        lines.pop(0)
    return lines


def _drop_answer_footer(lines: list[str]) -> list[str]:
    kept: list[str] = []
    in_subtitle_text = False
    index = 0
    while index < len(lines):
        line = lines[index]
        is_block_start = (
            SRT_INDEX_PATTERN.match(line)
            and index + 1 < len(lines)
            and SRT_TIMECODE_PATTERN.match(lines[index + 1])
        )
        if is_block_start:
            in_subtitle_text = False
            kept.append(line)
            index += 1
            continue
        if SRT_TIMECODE_PATTERN.match(line):
            in_subtitle_text = True
            kept.append(line)
            index += 1
            continue
        if not line.strip():
            in_subtitle_text = False
            kept.append(line)
            index += 1
            continue
        if in_subtitle_text:
            kept.append(line)
            index += 1
            continue
        if (
            re.search(r"本回答由\s*AI\s*生成.*内容仅供参考", line, re.IGNORECASE)
            or any(marker in line for marker in ERROR_MARKERS)
            or _is_non_srt_page_chatter(line)
        ):
            next_srt_index = _next_srt_block_index(lines, index + 1)
            if next_srt_index is None:
                return kept
            while kept and not kept[-1].strip():
                kept.pop()
            if kept:
                kept.append("")
            index = next_srt_index
            in_subtitle_text = False
            continue
        kept.append(line)
        index += 1
    return kept


def _is_non_srt_page_chatter(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if "用户要求" in stripped or "这些要求" in stripped:
        return True
    if stripped == "正在思考":
        return True
    if re.match(r"^已思考[（(]?\s*用时", stripped):
        return True
    chatter_prefixes = (
        "用户要求",
        "这些要求",
        "需要处理的原文",
        "直接翻译",
        "这不需要",
        "这里要",
        "这里需要",
    )
    return stripped.startswith(chatter_prefixes)


def _slice_from_first_srt_block(lines: list[str]) -> list[str]:
    for index in range(len(lines) - 1):
        if SRT_INDEX_PATTERN.match(lines[index]) and SRT_TIMECODE_PATTERN.match(lines[index + 1]):
            return lines[index:]
    return []


def _next_srt_block_index(lines: list[str], start_index: int) -> int | None:
    for index in range(start_index, len(lines) - 1):
        if SRT_INDEX_PATTERN.match(lines[index]) and SRT_TIMECODE_PATTERN.match(lines[index + 1]):
            return index
    return None


def _normalize_srt_spacing(lines: list[str]) -> str:
    output: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line:
            index += 1
            continue
        if (
            SRT_INDEX_PATTERN.match(line)
            and index + 1 < len(lines)
            and SRT_TIMECODE_PATTERN.match(lines[index + 1])
        ):
            if output:
                output.append("")
            output.append(line)
            output.append(lines[index + 1])
            index += 2
            while index < len(lines):
                current = lines[index]
                next_is_block = (
                    SRT_INDEX_PATTERN.match(current)
                    and index + 1 < len(lines)
                    and SRT_TIMECODE_PATTERN.match(lines[index + 1])
                )
                if next_is_block:
                    break
                if _is_incomplete_streamed_block_fragment(lines, index):
                    index = _skip_incomplete_streamed_block_fragment(lines, index)
                    continue
                if current:
                    output.append(current)
                    index += 1
                    continue
                index += 1
                break
            continue
        if _is_incomplete_streamed_block_fragment(lines, index):
            index = _skip_incomplete_streamed_block_fragment(lines, index)
            continue
        index += 1

    return "\n".join(output).strip() + ("\n" if output else "")


def _is_incomplete_streamed_block_fragment(lines: list[str], index: int) -> bool:
    current = lines[index].strip()
    if not SRT_INDEX_PATTERN.match(current):
        return False
    if index + 1 >= len(lines):
        return True
    next_line = lines[index + 1].strip()
    return not next_line or _is_partial_timecode_fragment(next_line)


def _skip_incomplete_streamed_block_fragment(lines: list[str], index: int) -> int:
    index += 1
    while index < len(lines):
        current = lines[index].strip()
        if (
            SRT_INDEX_PATTERN.match(current)
            and index + 1 < len(lines)
            and SRT_TIMECODE_PATTERN.match(lines[index + 1].strip())
        ):
            break
        if current and not _is_partial_timecode_fragment(current):
            break
        index += 1
    return index


def _is_partial_timecode_fragment(line: str) -> bool:
    stripped = line.strip()
    if SRT_TIMECODE_PATTERN.match(stripped):
        return False
    return bool(
        re.match(
            r"^\d{1,2}(?::\d{0,2}){0,2}(?:[,.]\d{0,3})?"
            r"(?:\s*-->\s*\d{0,2}(?::\d{0,2}){0,2}(?:[,.]\d{0,3})?)?$",
            stripped,
        )
    )


def _segment_key(segment: SubtitleSegment) -> tuple[str, str]:
    return (segment.index_label.strip(), _normalize_timecode(segment.timecode))


def _normalize_timecode(timecode: str) -> str:
    return re.sub(r"\s+", " ", timecode.strip().replace(".", ","))


def _normalize_segment_text(text: str) -> str:
    return re.sub(r"\s+", "", text.strip()).casefold()


def _is_untranslated_copy(source_text: str, translated_text: str) -> bool:
    return _normalize_segment_text(source_text) == _normalize_segment_text(translated_text)


def _looks_like_source_copy(
    source_segments: list[SubtitleSegment],
    translated_segments: list[SubtitleSegment],
) -> bool:
    bad_copy_keys = _source_copy_rejection_keys(source_segments, translated_segments)
    return len(translated_segments) >= 2 and len(bad_copy_keys) == len(translated_segments)


def _source_copy_rejection_keys(
    source_segments: list[SubtitleSegment],
    translated_segments: list[SubtitleSegment],
) -> set[tuple[str, str]]:
    if not source_segments or not translated_segments:
        return set()

    source_by_key = {_segment_key(segment): segment for segment in source_segments}
    source_by_timecode = {
        _normalize_timecode(segment.timecode): segment
        for segment in source_segments
    }
    matched = 0
    identical = 0
    copied_keys: set[tuple[str, str]] = set()
    for segment in translated_segments:
        source_segment = source_by_key.get(_segment_key(segment))
        if source_segment is None:
            source_segment = source_by_timecode.get(
                _normalize_timecode(segment.timecode)
            )
        if source_segment is None:
            continue
        matched += 1
        if _is_untranslated_copy(source_segment.text, segment.text):
            identical += 1
            if not _can_keep_identical_translation(source_segment.text):
                copied_keys.add(_segment_key(source_segment))

    if matched and identical:
        return copied_keys
    return set()


def _can_keep_identical_translation(text: str) -> bool:
    compact = _normalize_segment_text(text)
    if not compact or len(compact) > 4:
        return False
    if re.search(r"[A-Za-z\u3040-\u30ff\uac00-\ud7af]", compact):
        return False
    return any(
        "\u4e00" <= char <= "\u9fff"
        or char.isdigit()
        or unicodedata.category(char).startswith(("P", "S"))
        for char in compact
    )


def _translated_segment_maps(
    segments: list[SubtitleSegment],
) -> tuple[dict[tuple[str, str], SubtitleSegment], dict[str, SubtitleSegment]]:
    exact: dict[tuple[str, str], SubtitleSegment] = {}
    by_timecode: dict[str, SubtitleSegment] = {}
    for segment in segments:
        exact[_segment_key(segment)] = segment
        by_timecode[_normalize_timecode(segment.timecode)] = segment
    return exact, by_timecode
