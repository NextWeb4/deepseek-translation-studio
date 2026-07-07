from __future__ import annotations

from typing import Any, Callable

from src.config.constants import ENGINE_API, ENGINE_WEB, TASK_MODE_GENERAL_CAPTURE
from src.engines.deepseek_api import DeepSeekApiEngine
from src.engines.deepseek_web import (
    BrowserClosedByUserError,
    ContinueGenerationConfig,
    DeepSeekWebEngine,
    WebTranslationResult,
)
from src.models.translation_task import TranslationRequest, TranslationResult
from src.services.capture_service import CaptureService, contains_error_message
from src.services.history_service import HistoryService
from src.services.subtitle_translation import (
    build_srt_continuation_prompt,
    clean_srt_response,
    enforce_srt_translation_prompt,
    is_srt_text,
    merge_srt_outputs,
    parse_srt,
    render_srt_segments,
    srt_completion_report,
    SrtOutputMerger,
)

LogCallback = Callable[[str], None]
TextCallback = Callable[[str], None]
StatusCallback = Callable[[dict[str, Any]], None]
StopCallback = Callable[[], bool]
MAX_SRT_COMPLETION_ATTEMPTS = 3
MAX_SRT_NEW_WINDOW_ATTEMPTS = 2
LARGE_INTERNAL_GAP_RESTART_MIN_SEGMENTS = 25
LARGE_INTERNAL_GAP_RESTART_MIN_RATIO = 0.05
LARGE_INTERNAL_GAPS_RESTART_MIN_SEGMENTS = 80
LARGE_INTERNAL_GAPS_RESTART_MIN_RATIO = 0.10


class TranslationService:
    def __init__(
        self,
        history_service: HistoryService,
        capture_service: CaptureService,
        api_engine: DeepSeekApiEngine,
        web_engine: DeepSeekWebEngine,
    ) -> None:
        self.history_service = history_service
        self.capture_service = capture_service
        self.api_engine = api_engine
        self.web_engine = web_engine

    async def translate(
        self,
        request: TranslationRequest,
        on_text: TextCallback | None = None,
        on_log: LogCallback | None = None,
        on_status: StatusCallback | None = None,
        should_stop: StopCallback | None = None,
    ) -> TranslationResult:
        history_id = self.history_service.create_running(
            source_text=request.source_text,
            prompt_text=request.prompt_text,
            engine=request.engine,
        )
        log = on_log or (lambda _message: None)
        emit_text = on_text or (lambda _text: None)
        emit_status = on_status or (lambda _status: None)
        continue_click_count = 0
        active_continue_click_offset = 0
        is_srt_request = (
            request.task_mode != TASK_MODE_GENERAL_CAPTURE
            and is_srt_text(request.source_text)
        )
        latest_srt_result_text = ""
        srt_incomplete_after_retry = False
        suppress_raw_capture_emit = False
        web_stopped_by_user = False

        try:
            if request.engine == ENGINE_API:
                log("API 模式开始执行。")
                translated_text = await self.api_engine.translate(
                    request.prompt_text,
                    log,
                    api_key=request.api_key,
                    api_base_url=request.api_base_url,
                    model=request.api_model,
                )
                translated_text = self._postprocess_translated_text(
                    request.source_text,
                    translated_text,
                    log,
                    enable_srt_cleanup=is_srt_request,
                )
                status = "success"
                note = ""
            elif request.engine == ENGINE_WEB:
                log("Web 模式开始执行，浏览器将使用 persistent context。")
                is_srt_source = is_srt_request
                srt_completion_attempt_count = 0
                srt_no_output_attempt_count = 0
                srt_latest_merged_text = ""
                srt_complete_seen = False
                last_emitted_srt_text = ""
                srt_merger = SrtOutputMerger(request.source_text) if is_srt_source else None
                web_prompt_text = (
                    enforce_srt_translation_prompt(request.prompt_text)
                    if is_srt_source
                    else request.prompt_text
                )

                def status_payload(
                    capture_status: str,
                    text: str = "",
                    best_length: int | None = None,
                    click_count: int | None = None,
                ) -> dict[str, Any]:
                    payload: dict[str, Any] = {
                        "capture_status": capture_status,
                        "best_length": len(text) if best_length is None else best_length,
                        "continue_click_count": continue_click_count
                        if click_count is None
                        else click_count,
                    }
                    if is_srt_source:
                        report = srt_completion_report(request.source_text, text)
                        payload["subtitle_completed_count"] = report.covered_count
                        payload["subtitle_total_count"] = report.total_count
                    return payload

                def merged_outputs(outputs: tuple[str, ...]) -> tuple[list[str], str]:
                    cleaned_outputs = []
                    for output in outputs:
                        if not output.strip():
                            continue
                        cleaned = clean_srt_response(output)
                        if cleaned.strip() and is_srt_text(cleaned):
                            cleaned_outputs.append(cleaned)
                    merged = merge_srt_outputs(request.source_text, cleaned_outputs)
                    if (
                        not merged.strip()
                        and cleaned_outputs
                    ):
                        merged = cleaned_outputs[-1]
                    return cleaned_outputs, merged

                def srt_text_rank(text: str) -> tuple[int, int, int, int]:
                    if not text.strip():
                        return (-1, 0, 0, 0)
                    report = srt_completion_report(request.source_text, text)
                    return (
                        1 if report.is_complete else 0,
                        report.covered_count,
                        report.completed_count,
                        len(text),
                    )

                def best_srt_text(*texts: str) -> str:
                    candidates = [text for text in texts if text.strip()]
                    if not candidates:
                        return ""
                    return max(candidates, key=srt_text_rank)

                def current_merged_srt_text(outputs: tuple[str, ...]) -> str:
                    cleaned_outputs, fresh_merged = merged_outputs(outputs)
                    persistent_merged = (
                        srt_merger.merged_text()
                        if srt_merger is not None
                        else ""
                    )
                    return best_srt_text(
                        srt_latest_merged_text,
                        persistent_merged,
                        fresh_merged,
                        *(cleaned_outputs[-1:] if cleaned_outputs else []),
                    )

                def missing_segments_for_report(report: Any) -> tuple[Any, ...]:
                    restart_segments = restart_segments_for_report(report)
                    if restart_segments:
                        return restart_segments
                    return report.missing_segments if report.missing_segments else report.internal_missing_segments

                def continuation_mode_for_report(report: Any) -> str:
                    if restart_segments_for_report(report):
                        return "tail"
                    return "tail" if report.missing_segments else "listed"

                def restart_segments_for_report(report: Any) -> tuple[Any, ...]:
                    sparse_restart = sparse_restart_segments_for_report(report)
                    if sparse_restart:
                        return sparse_restart
                    return large_internal_gap_restart_segments_for_report(report)

                def sparse_restart_segments_for_report(report: Any) -> tuple[Any, ...]:
                    if (
                        not report.missing_segments
                        or not report.internal_missing_segments
                        or report.prefix_density >= 0.5
                    ):
                        return ()
                    source_segments = srt_merger.source_segments if srt_merger is not None else []
                    start = max(0, int(getattr(report, "contiguous_completed_count", 0)))
                    return tuple(source_segments[start:])

                def large_internal_gap_start_for_report(report: Any) -> int | None:
                    if not report.internal_missing_segments:
                        return None
                    source_segments = srt_merger.source_segments if srt_merger is not None else []
                    if not source_segments:
                        return None
                    position_by_key = {
                        (segment.index_label, segment.timecode): position
                        for position, segment in enumerate(source_segments)
                    }
                    positions = sorted(
                        position
                        for segment in report.internal_missing_segments
                        if (
                            position := position_by_key.get(
                                (segment.index_label, segment.timecode)
                            )
                        )
                        is not None
                    )
                    if not positions:
                        return None

                    longest_start = positions[0]
                    longest_length = 1
                    current_start = positions[0]
                    current_length = 1
                    for previous, current in zip(positions, positions[1:]):
                        if current == previous + 1:
                            current_length += 1
                        else:
                            if current_length > longest_length:
                                longest_start = current_start
                                longest_length = current_length
                            current_start = current
                            current_length = 1
                    if current_length > longest_length:
                        longest_start = current_start
                        longest_length = current_length

                    total_count = max(1, int(getattr(report, "total_count", 0)))
                    internal_count = len(positions)
                    has_large_run = (
                        longest_length >= LARGE_INTERNAL_GAP_RESTART_MIN_SEGMENTS
                        and longest_length / total_count
                        >= LARGE_INTERNAL_GAP_RESTART_MIN_RATIO
                    )
                    has_too_many_internal_gaps = (
                        internal_count >= LARGE_INTERNAL_GAPS_RESTART_MIN_SEGMENTS
                        and internal_count / total_count
                        >= LARGE_INTERNAL_GAPS_RESTART_MIN_RATIO
                    )
                    if not has_large_run and not has_too_many_internal_gaps:
                        return None
                    return longest_start if has_large_run else positions[0]

                def large_internal_gap_restart_segments_for_report(report: Any) -> tuple[Any, ...]:
                    source_segments = srt_merger.source_segments if srt_merger is not None else []
                    start = large_internal_gap_start_for_report(report)
                    if start is None:
                        return ()
                    return tuple(source_segments[start:])

                def display_srt_text_for_user(text: str) -> str:
                    if not text.strip() or srt_merger is None:
                        return text
                    report = srt_completion_report(request.source_text, text)
                    gap_start = large_internal_gap_start_for_report(report)
                    if gap_start is None:
                        return text
                    translated_segments = parse_srt(clean_srt_response(text))
                    translated_by_key = {
                        (segment.index_label, segment.timecode): segment
                        for segment in translated_segments
                    }
                    display_segments = []
                    for source_segment in srt_merger.source_segments[:gap_start]:
                        translated_segment = translated_by_key.get(
                            (source_segment.index_label, source_segment.timecode)
                        )
                        if translated_segment is None:
                            break
                        display_segments.append(translated_segment)
                    return render_srt_segments(display_segments)

                def continuation_choice_for_report(report: Any) -> tuple[tuple[Any, ...], str, bool]:
                    restart_segments = restart_segments_for_report(report)
                    if restart_segments:
                        return restart_segments, "tail", True
                    if report.missing_segments:
                        return report.missing_segments, "tail", False
                    return report.internal_missing_segments, "listed", False

                def srt_capture_complete(outputs: tuple[str, ...]) -> bool:
                    nonlocal latest_srt_result_text
                    nonlocal srt_complete_seen
                    if not is_srt_source:
                        return False
                    merged = current_merged_srt_text(outputs)
                    if not merged.strip():
                        return False
                    report = srt_completion_report(request.source_text, merged)
                    if report.is_complete:
                        latest_srt_result_text = merged
                        if not srt_complete_seen:
                            log(
                                "检测到 SRT 已覆盖全部字幕："
                                f"{report.covered_count}/{report.total_count} 条，准备结束捕获并合并。"
                            )
                            srt_complete_seen = True
                        return True
                    return False

                if is_srt_source:
                    emit_status(status_payload("srt_progress", ""))

                def record_capture(text: str, event_type: str = "snapshot_capture") -> None:
                    nonlocal latest_srt_result_text
                    nonlocal last_emitted_srt_text
                    nonlocal srt_latest_merged_text
                    decision = self.capture_service.record_version(
                        history_id,
                        text,
                        event_type=event_type,
                    )
                    if decision.saved and decision.version:
                        if is_srt_source:
                            display_text = srt_latest_merged_text
                            if not decision.contains_error_message:
                                cleaned = clean_srt_response(decision.version.captured_text)
                                if (
                                    srt_merger is not None
                                    and cleaned.strip()
                                    and is_srt_text(cleaned)
                                ):
                                    srt_merger.add_output(cleaned)
                                    merged = srt_merger.merged_text()
                                else:
                                    merged = srt_latest_merged_text
                                if merged.strip():
                                    display_text = display_srt_text_for_user(merged)
                                    srt_latest_merged_text = display_text
                            if display_text and display_text != last_emitted_srt_text:
                                emit_text(display_text)
                                last_emitted_srt_text = display_text
                            if display_text:
                                latest_srt_result_text = display_text
                            emit_status(
                                status_payload(
                                    decision.version.event_type,
                                    display_text,
                                    best_length=len(display_text)
                                    if display_text
                                    else 0,
                                )
                            )
                        elif not suppress_raw_capture_emit:
                            emit_text(decision.version.captured_text)
                            best_length = (
                                decision.best_version.text_length
                                if decision.best_version is not None
                                else 0
                            )
                            emit_status(
                                status_payload(
                                    decision.version.event_type,
                                    decision.version.captured_text,
                                    best_length=best_length,
                                )
                            )
                        should_log_capture = (
                            decision.version.version_index <= 3
                            or decision.version.version_index % 10 == 0
                            or decision.version.event_type
                            not in {"mutation_capture", "snapshot_capture"}
                        )
                        if should_log_capture:
                            log(
                                "捕获版本 "
                                f"{decision.version.version_index}，长度 "
                                f"{decision.version.text_length}，事件 "
                                f"{decision.version.event_type}。"
                            )

                def before_continue(text: str, click_count: int) -> None:
                    nonlocal continue_click_count
                    total_click_count = active_continue_click_offset + click_count
                    continue_click_count = total_click_count
                    self.history_service.update_continue_click_count(
                        history_id,
                        total_click_count,
                    )
                    self.capture_service.record_version(
                        history_id,
                        text,
                        event_type="before_continue_click",
                        force=True,
                    )
                    best_version = self.capture_service.best_version(history_id)
                    emit_status(
                        status_payload(
                            "before_continue_click",
                            text,
                            best_length=best_version.text_length if best_version else 0,
                            click_count=total_click_count,
                        )
                    )

                def next_srt_prompt(outputs: tuple[str, ...]) -> str | None:
                    nonlocal latest_srt_result_text
                    nonlocal suppress_raw_capture_emit
                    nonlocal srt_completion_attempt_count
                    nonlocal srt_no_output_attempt_count
                    nonlocal srt_incomplete_after_retry
                    nonlocal srt_latest_merged_text
                    nonlocal last_emitted_srt_text
                    if not is_srt_source:
                        return None

                    cleaned_outputs, merged = merged_outputs(outputs)
                    if not cleaned_outputs and not srt_latest_merged_text.strip():
                        if srt_no_output_attempt_count >= MAX_SRT_COMPLETION_ATTEMPTS:
                            srt_incomplete_after_retry = True
                            suppress_raw_capture_emit = False
                            log("当前对话未捕获到 SRT 格式译文，已达到最大重试次数。")
                            return None
                        srt_no_output_attempt_count += 1
                        suppress_raw_capture_emit = True
                        log(
                            "当前捕获内容不是 SRT 译文，"
                            f"将在当前对话重新请求 SRT 输出（第 {srt_no_output_attempt_count} 次）。"
                        )
                        emit_status(
                            status_payload(
                                f"srt_no_output_retry_{srt_no_output_attempt_count}",
                                srt_latest_merged_text,
                            )
                        )
                        return enforce_srt_translation_prompt(
                            "上一轮没有输出任何 SRT 格式译文。"
                            "请立刻重新翻译下面的 SRT 字幕，只输出翻译后的 SRT，"
                            "不要分析、不要解释、不要复制原文。\n\n"
                            f"{request.source_text.strip()}"
                        )
                    if not merged.strip():
                        merged = srt_latest_merged_text

                    merged = best_srt_text(srt_latest_merged_text, merged)
                    srt_latest_merged_text = merged
                    if merged.strip():
                        latest_srt_result_text = merged

                    self.capture_service.record_version(
                        history_id,
                        merged,
                        event_type="srt_completion_merged",
                        force=True,
                    )
                    display_merged = display_srt_text_for_user(merged)
                    if display_merged.strip():
                        srt_latest_merged_text = display_merged
                        latest_srt_result_text = display_merged
                    if display_merged and display_merged != last_emitted_srt_text:
                        emit_text(display_merged)
                        last_emitted_srt_text = display_merged
                    emit_status(status_payload("srt_completion_merged", display_merged))

                    report = srt_completion_report(request.source_text, merged)
                    if report.is_complete:
                        suppress_raw_capture_emit = False
                        return None

                    tail_missing_segments = report.missing_segments
                    internal_missing_segments = report.internal_missing_segments
                    missing_segments, continuation_mode, restart_from_gap = (
                        continuation_choice_for_report(report)
                    )
                    if not missing_segments or srt_completion_attempt_count >= MAX_SRT_COMPLETION_ATTEMPTS:
                        suppress_raw_capture_emit = False
                        srt_incomplete_after_retry = True
                        log("当前对话 SRT 续译尝试次数已用完，等待本轮捕获收尾后复核覆盖情况。")
                        return None

                    srt_completion_attempt_count += 1
                    suppress_raw_capture_emit = True
                    first_missing = missing_segments[0]
                    first_label = first_missing.index_label if first_missing else "未知"
                    sparse_restart = bool(sparse_restart_segments_for_report(report))
                    large_internal_restart = bool(
                        large_internal_gap_restart_segments_for_report(report)
                    )
                    if sparse_restart:
                        log(
                            "检测到当前 SRT 捕获为稀疏片段："
                            f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                            f"连续前缀仅 {report.contiguous_completed_count} 条，"
                            f"将从第 {first_label} 条重新补译后续字幕。"
                        )
                    elif large_internal_restart:
                        log(
                            "检测到当前 SRT 存在内部大块缺口："
                            f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                            f"内部缺失 {len(internal_missing_segments)} 条，"
                            f"将从第 {first_label} 条重新补译后续字幕。"
                        )
                    elif tail_missing_segments:
                        log(
                            "检测到 SRT 输出不完整："
                            f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                            f"将在当前对话续译第 {first_label} 条及之后。"
                        )
                        if internal_missing_segments:
                            log(
                                "检测到早期内部缺口："
                                f"{len(internal_missing_segments)} 条；先续译尾段，"
                                "避免从早期编号重译整段。"
                            )
                    else:
                        log(
                            "检测到 SRT 内部缺口："
                            f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                            f"将在当前对话只补译 {len(internal_missing_segments)} 条缺失字幕，"
                            f"第一条为第 {first_label} 条。"
                        )
                    emit_status(
                        status_payload(
                            f"srt_completion_attempt_{srt_completion_attempt_count}",
                            merged,
                        )
                    )
                    continuation_prompt = build_srt_continuation_prompt(
                        original_prompt=web_prompt_text,
                        source_text=request.source_text,
                        missing_segments=missing_segments,
                        completed_count=report.covered_count,
                        total_count=report.total_count,
                        continuation_mode=continuation_mode,
                    )
                    if outputs and contains_error_message(outputs[-1]):
                        log("检测到拒答/异常提示，保留当前对话并继续请求剩余 SRT。")
                    return continuation_prompt

                continue_config = ContinueGenerationConfig(
                    auto_continue_enabled=request.auto_continue_enabled,
                    max_continue_clicks=request.max_continue_clicks,
                    continue_check_interval_ms=request.continue_check_interval_ms,
                    continue_click_cooldown_ms=request.continue_click_cooldown_ms,
                )
                all_web_outputs: list[str] = []

                async def run_web_translation(
                    prompt_text: str,
                    start_new_page: bool = False,
                ) -> WebTranslationResult:
                    nonlocal active_continue_click_offset
                    nonlocal continue_click_count
                    nonlocal web_stopped_by_user
                    active_continue_click_offset = continue_click_count
                    result = await self.web_engine.translate(
                        prompt_text,
                        record_capture,
                        log,
                        continue_config=continue_config,
                        on_before_continue=before_continue,
                        next_prompt_callback=next_srt_prompt if is_srt_source else None,
                        should_stop=should_stop,
                        capture_complete_callback=srt_capture_complete if is_srt_source else None,
                        enable_deep_thinking=True,
                        start_new_page=start_new_page,
                    )
                    continue_click_count = (
                        active_continue_click_offset + result.continue_click_count
                    )
                    active_continue_click_offset = continue_click_count
                    web_stopped_by_user = web_stopped_by_user or result.stopped_by_user
                    all_web_outputs.extend(result.outputs)
                    return result

                def final_srt_text_from_outputs() -> str:
                    if not is_srt_source:
                        return ""
                    merged = current_merged_srt_text(tuple(all_web_outputs))
                    return self._postprocess_translated_text(
                        request.source_text,
                        merged,
                        log,
                        enable_srt_cleanup=is_srt_source,
                    )

                def srt_continuation_prompt_from_report(report) -> str:
                    missing_segments = missing_segments_for_report(report)
                    return build_srt_continuation_prompt(
                        original_prompt=web_prompt_text,
                        source_text=request.source_text,
                        missing_segments=missing_segments,
                        completed_count=report.covered_count,
                        total_count=report.total_count,
                        continuation_mode=continuation_mode_for_report(report),
                    )

                async def fill_missing_srt_in_new_windows(current_text: str) -> str:
                    nonlocal latest_srt_result_text
                    nonlocal srt_completion_attempt_count
                    nonlocal srt_no_output_attempt_count
                    nonlocal srt_incomplete_after_retry
                    nonlocal suppress_raw_capture_emit
                    nonlocal srt_latest_merged_text

                    translated = current_text
                    for attempt_index in range(1, MAX_SRT_NEW_WINDOW_ATTEMPTS + 1):
                        report = srt_completion_report(request.source_text, translated)
                        if report.is_complete or web_stopped_by_user:
                            break
                        missing_segments = missing_segments_for_report(report)
                        if not missing_segments:
                            break

                        first_missing = missing_segments[0]
                        sparse_restart = bool(sparse_restart_segments_for_report(report))
                        large_internal_restart = bool(
                            large_internal_gap_restart_segments_for_report(report)
                        )
                        if sparse_restart:
                            log(
                                "复核当前合并结果仍是稀疏 SRT："
                                f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                                f"连续前缀 {report.contiguous_completed_count} 条，"
                                f"准备打开新窗口从第 {first_missing.index_label} 条补译。"
                            )
                        elif large_internal_restart:
                            log(
                                "复核当前合并结果仍存在内部大块缺口："
                                f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                                f"内部缺失 {len(report.internal_missing_segments)} 条，"
                                f"准备打开新窗口从第 {first_missing.index_label} 条补译后续字幕。"
                            )
                        elif report.missing_segments:
                            log(
                                "复核当前合并结果后仍未覆盖全部字幕："
                                f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                                f"准备打开新窗口补译第 {first_missing.index_label} 条及之后。"
                            )
                        else:
                            log(
                                "复核当前合并结果后仍存在内部缺口："
                                f"已覆盖 {report.covered_count}/{report.total_count} 条，"
                                f"准备打开新窗口只补译 {len(missing_segments)} 条缺失字幕；"
                                f"第一条为第 {first_missing.index_label} 条。"
                            )
                        emit_status(
                            status_payload(
                                f"srt_new_window_attempt_{attempt_index}",
                                translated,
                            )
                        )

                        srt_completion_attempt_count = 0
                        srt_no_output_attempt_count = 0
                        srt_incomplete_after_retry = False
                        suppress_raw_capture_emit = False
                        await run_web_translation(
                            srt_continuation_prompt_from_report(report),
                            start_new_page=True,
                        )
                        merged = final_srt_text_from_outputs()
                        translated = best_srt_text(translated, merged)
                        if translated.strip():
                            srt_latest_merged_text = best_srt_text(
                                srt_latest_merged_text,
                                translated,
                            )
                            translated = srt_latest_merged_text or translated
                            latest_srt_result_text = translated
                            self.capture_service.record_version(
                                history_id,
                                translated,
                                event_type=f"srt_new_window_merged_{attempt_index}",
                                force=True,
                            )
                            emit_status(
                                status_payload(
                                    f"srt_new_window_merged_{attempt_index}",
                                    translated,
                                )
                            )
                            after_report = srt_completion_report(
                                request.source_text,
                                translated,
                            )
                            log(
                                f"新窗口补译第 {attempt_index} 轮完成，"
                                f"当前覆盖 {after_report.covered_count}/{after_report.total_count} 条。"
                            )
                            if after_report.is_complete:
                                break
                    return translated

                web_result = await run_web_translation(web_prompt_text)
                if web_stopped_by_user:
                    stop_display_text = srt_latest_merged_text if is_srt_source else web_result.latest_text
                    stop_status = (
                        "stop_requested_srt_cleanup"
                        if is_srt_source
                        else "stop_requested_capture_cleanup"
                    )
                    emit_status(
                        status_payload(stop_status, stop_display_text)
                    )
                if is_srt_source and all_web_outputs:
                    translated_text = final_srt_text_from_outputs()
                elif is_srt_source:
                    translated_text = srt_latest_merged_text
                else:
                    translated_text = self.capture_service.final_text(history_id)
                translated_text = self._postprocess_translated_text(
                    request.source_text,
                    translated_text,
                    log,
                    enable_srt_cleanup=is_srt_source,
                )
                if is_srt_source and translated_text.strip():
                    current_report = srt_completion_report(
                        request.source_text,
                        translated_text,
                    )
                    if not current_report.is_complete and not web_stopped_by_user:
                        log(
                            "复核当前 SRT 合并结果："
                            f"已覆盖 {current_report.covered_count}/{current_report.total_count} 条。"
                        )
                        translated_text = await fill_missing_srt_in_new_windows(
                            translated_text
                        )
                        translated_text = self._postprocess_translated_text(
                            request.source_text,
                            translated_text,
                            log,
                            enable_srt_cleanup=is_srt_source,
                        )
                    final_report = srt_completion_report(
                        request.source_text,
                        translated_text,
                    )
                    srt_incomplete_after_retry = not final_report.is_complete
                    latest_srt_result_text = translated_text
                if translated_text:
                    self.capture_service.record_version(
                        history_id,
                        translated_text,
                        event_type="final_selected",
                        force=True,
                    )
                    emit_status(status_payload("final_selected", translated_text))
                final_srt_report = (
                    srt_completion_report(request.source_text, translated_text)
                    if is_srt_source and translated_text.strip()
                    else None
                )
                if web_stopped_by_user and is_srt_source and translated_text:
                    status = "warning"
                    note = "用户已停止网页输出，已整理当前已捕获 SRT 字幕；请检查缺失片段。"
                elif web_stopped_by_user and translated_text:
                    status = "warning"
                    note = "用户已停止网页输出，已整理当前已捕获内容。"
                elif (
                    srt_incomplete_after_retry
                    and translated_text
                    and final_srt_report is not None
                ):
                    status = "warning"
                    note = (
                        "SRT 自动补译后仍未覆盖全部字幕："
                        f"当前覆盖 {final_srt_report.covered_count}/{final_srt_report.total_count} 条，"
                        "请检查缺失片段。"
                    )
                elif self.capture_service.has_error_version(history_id) and translated_text:
                    status = "warning"
                    note = "检测到异常提示，已保留异常出现前捕获到的内容。"
                elif translated_text:
                    status = "success"
                    note = ""
                else:
                    status = "error"
                    note = "未捕获到有效网页译文。"
            else:
                raise ValueError(f"未知引擎: {request.engine}")

            self.history_service.finish(
                history_id,
                translated_text,
                status,
                note,
                continue_click_count=continue_click_count,
            )
            emit_text(translated_text)
            return TranslationResult(
                translated_text=translated_text,
                status=status,
                note=note,
                history_id=history_id,
            )
        except BrowserClosedByUserError as exc:
            raw_final_text = self.capture_service.final_text(history_id)
            if is_srt_request and latest_srt_result_text.strip():
                translated_text = self._postprocess_translated_text(
                    request.source_text,
                    latest_srt_result_text,
                    log,
                    enable_srt_cleanup=is_srt_request,
                )
            elif is_srt_request:
                translated_text = self._postprocess_translated_text(
                    request.source_text,
                    raw_final_text,
                    log,
                    enable_srt_cleanup=is_srt_request,
                )
            else:
                translated_text = raw_final_text
            note = str(exc)
            self.history_service.finish(
                history_id,
                translated_text,
                "cancelled",
                note,
                continue_click_count=continue_click_count,
            )
            if translated_text:
                emit_text(translated_text)
            log(f"任务已取消: {note}")
            return TranslationResult(
                translated_text=translated_text,
                status="cancelled",
                note=note,
                history_id=history_id,
            )
        except Exception as exc:
            message = str(exc)
            self.history_service.finish(history_id, "", "error", message)
            log(f"任务失败: {message}")
            return TranslationResult(
                translated_text="",
                status="error",
                note=message,
                history_id=history_id,
            )

    def _postprocess_translated_text(
        self,
        source_text: str,
        translated_text: str,
        log: LogCallback,
        *,
        enable_srt_cleanup: bool = True,
    ) -> str:
        if (
            not enable_srt_cleanup
            or not translated_text.strip()
            or not is_srt_text(source_text)
        ):
            return translated_text
        cleaned = clean_srt_response(translated_text)
        if cleaned != translated_text:
            log("已整理 SRT 输出格式。")
        return cleaned or translated_text
