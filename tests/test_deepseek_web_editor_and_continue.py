from __future__ import annotations

import asyncio

from src.config.settings import Settings
from src.engines.deepseek_web import (
    ContinueGenerationConfig,
    ContinueGenerationDetector,
    DeepSeekWebEngine,
)


def _engine(tmp_path) -> DeepSeekWebEngine:
    return DeepSeekWebEngine(
        Settings(
            app_data_dir=tmp_path,
            database_path=tmp_path / "studio.sqlite3",
            browser_profile_dir=tmp_path / "browser",
            log_dir=tmp_path / "logs",
            deepseek_api_key="",
            deepseek_api_base="https://api.deepseek.com",
            deepseek_model="deepseek-chat",
            deepseek_web_url="https://chat.deepseek.com/",
        )
    )


async def _fill_contenteditable_editor(tmp_path) -> tuple[str, list[str]]:
    from playwright.async_api import async_playwright

    prompt = "最终 Prompt 内容\n第二行"
    logs: list[str] = []
    html = """
    <main>
      <form class="chat-composer">
        <div
          class="ProseMirror"
          contenteditable="true"
          data-placeholder="给 DeepSeek 发送消息"
          style="display:block;width:720px;min-height:80px;"
        ><p><br></p></div>
        <button type="button" aria-label="发送"></button>
      </form>
    </main>
    """
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html)
        await _engine(tmp_path)._fill_prompt(page, prompt, logs.append)
        text = await page.locator(".ProseMirror").inner_text()
        await browser.close()
    return text, logs


def test_fill_prompt_writes_visible_contenteditable_editor(tmp_path) -> None:
    text, logs = asyncio.run(_fill_contenteditable_editor(tmp_path))

    assert "最终 Prompt 内容" in text
    assert "第二行" in text
    assert logs[-1] == "Prompt 已填入网页输入框。"


async def _click_continue_button(markup: str) -> tuple[bool, int, list[str]]:
    from playwright.async_api import async_playwright

    logs: list[str] = []
    before_clicks: list[tuple[str, int]] = []
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(),
        logs.append,
        lambda text, count: before_clicks.append((text, count)),
    )
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(f"<main>{markup}</main>")
        clicked = await detector.maybe_click(page, "当前已捕获文本")
        did_click = await page.evaluate("Boolean(window.__clickedContinue)")
        await browser.close()
    return clicked and did_click, len(before_clicks), logs


def test_continue_detector_clicks_role_button_text(tmp_path) -> None:
    clicked, before_count, logs = asyncio.run(
        _click_continue_button(
            """
            <div
              role="button"
              tabindex="0"
              onclick="window.__clickedContinue = true"
              style="width:120px;height:32px;"
            >继续生成</div>
            """
        )
    )

    assert clicked is True
    assert before_count == 1
    assert logs == ["检测到继续生成按钮，已自动点击第 1 次"]


def test_continue_detector_clicks_aria_label_button(tmp_path) -> None:
    clicked, before_count, _logs = asyncio.run(
        _click_continue_button(
            """
            <button
              aria-label="继续生成"
              onclick="window.__clickedContinue = true"
              style="width:32px;height:32px;"
            ><svg></svg></button>
            """
        )
    )

    assert clicked is True
    assert before_count == 1


def test_continue_detector_falls_back_when_text_span_is_not_stable(tmp_path) -> None:
    clicked, before_count, logs = asyncio.run(
        _click_continue_button(
            """
            <style>
              @keyframes pulse {
                from { transform: translateX(0); }
                to { transform: translateX(1px); }
              }
            </style>
            <div
              onclick="window.__clickedContinue = true"
              style="width:120px;height:32px;"
            >
              <span style="display:inline-block;animation:pulse 1ms infinite alternate;">继续</span>
            </div>
            """
        )
    )

    assert clicked is True
    assert before_count == 1
    assert logs == ["检测到继续生成按钮，已自动点击第 1 次"]


class _TimeoutContinueCandidate:
    def __init__(self) -> None:
        self.evaluate_calls = 0

    async def evaluate(self, _script: str) -> bool:
        self.evaluate_calls += 1
        return False

    async def click(self, timeout: int) -> None:
        raise RuntimeError(
            "Locator.click: Timeout 1500ms exceeded.\n"
            "Call log:\n"
            "  - waiting for get_by_text(re.compile(...)).first\n"
            "    - locator resolved to <span>继续</span>\n"
            "  - attempting click action\n"
            "    - waiting for element to be visible, enabled and stable\n"
        )


def test_continue_click_timeout_does_not_fail_task(tmp_path) -> None:
    logs: list[str] = []
    before_clicks: list[tuple[str, int]] = []
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(),
        logs.append,
        lambda text, count: before_clicks.append((text, count)),
    )

    clicked = asyncio.run(
        detector._click_and_record(_TimeoutContinueCandidate(), "当前已捕获文本")
    )

    assert clicked is False
    assert before_clicks == []
    assert detector.continue_click_count == 0
    assert logs == ["检测到继续生成按钮，但自动点击未成功，将继续等待页面状态。"]


async def _find_unsafe_continue_button() -> bool:
    from playwright.async_api import async_playwright

    detector = ContinueGenerationDetector(ContinueGenerationConfig(), lambda _msg: None, None)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <main>
              <section>登录后继续 <button style="width:80px;height:32px;">继续</button></section>
            </main>
            """
        )
        button = await detector._find_continue_button(page)
        await browser.close()
    return button is not None


def test_continue_detector_rejects_unsafe_context(tmp_path) -> None:
    assert asyncio.run(_find_unsafe_continue_button()) is False


def test_default_capture_stable_wait_is_responsive(tmp_path) -> None:
    assert _engine(tmp_path).stable_seconds == 2.0


async def _generation_state_for(tmp_path, markup: str) -> str:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(f"<main>{markup}</main>")
        state = await _engine(tmp_path)._generation_state(page)
        await browser.close()
    return state


def test_generation_state_detects_generating_stop_button(tmp_path) -> None:
    state = asyncio.run(
        _generation_state_for(
            tmp_path,
            '<button aria-label="停止生成" style="width:32px;height:32px;"></button>',
        )
    )

    assert state == "generating"


def test_generation_state_detects_truncated_continue_button(tmp_path) -> None:
    state = asyncio.run(
        _generation_state_for(
            tmp_path,
            '<button style="width:96px;height:32px;">继续生成</button>',
        )
    )

    assert state == "truncated"


def test_generation_state_detects_busy_retry_before_truncated(tmp_path) -> None:
    state = asyncio.run(
        _generation_state_for(
            tmp_path,
            """
            <section>服务器繁忙，请稍后再试，或使用快速模式</section>
            <button style="width:96px;height:32px;">继续生成</button>
            <button onclick="window.__clickedFast = true" style="width:96px;height:32px;">快速模式</button>
            """,
        )
    )

    assert state == "busy_retry"


def test_generation_state_detects_idle_send_button(tmp_path) -> None:
    state = asyncio.run(
        _generation_state_for(
            tmp_path,
            '<button aria-label="发送" style="width:32px;height:32px;"></button>',
        )
    )

    assert state == "idle"


class _FakeCapturePage:
    def __init__(self) -> None:
        self.extract_count = 0

    def is_closed(self) -> bool:
        return False

    async def evaluate(self, script: str, *_args: object) -> str | None:
        if "window.__dstEmitCapture && window.__dstEmitCapture()" in script:
            return None
        if "__dstCollectCandidateText" in script:
            self.extract_count += 1
            if self.extract_count < 3:
                return "第一段字幕"
            return "第一段字幕\n第二段字幕"
        if "const stopPattern" in script:
            return "generating" if self.extract_count < 3 else "idle"
        return None


class _FakeContinuationCapturePage:
    def __init__(self) -> None:
        self.extract_count = 0

    def is_closed(self) -> bool:
        return False

    async def evaluate(self, script: str, *_args: object) -> str | None:
        if "__dstCollectCandidateText" in script:
            self.extract_count += 1
            if self.extract_count < 3:
                return "第一轮已显示字幕"
            return "第一轮已显示字幕\n\n第二轮新字幕"
        if "const stopPattern" in script:
            return "idle"
        return None


def test_capture_waits_when_generation_is_active(tmp_path) -> None:
    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        stable_seconds=0.0,
        unknown_stable_seconds=0.0,
    )
    page = _FakeCapturePage()
    captures: list[tuple[str, str]] = []
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(auto_continue_enabled=False),
        lambda _message: None,
        None,
    )

    result = asyncio.run(
        engine._capture_until_stable(
            page,
            lambda text, event_type: captures.append((text, event_type)),
            detector,
        )
    )

    assert result.text == "第一段字幕\n第二段字幕"
    assert result.stopped_by_user is False
    assert page.extract_count == 3


def test_capture_ignores_previous_round_text_after_second_prompt(tmp_path) -> None:
    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        stable_seconds=0.0,
        unknown_stable_seconds=0.0,
    )
    page = _FakeContinuationCapturePage()
    captures: list[tuple[str, str]] = []
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(auto_continue_enabled=False),
        lambda _message: None,
        None,
    )

    result = asyncio.run(
        engine._capture_until_stable(
            page,
            lambda text, event_type: captures.append((text, event_type)),
            detector,
            baseline_text="第一轮已显示字幕",
        )
    )

    assert result.text == "第一轮已显示字幕\n\n第二轮新字幕"
    assert captures == [
        ("第一轮已显示字幕\n\n第二轮新字幕", "snapshot_capture")
    ]
    assert page.extract_count == 3


async def _observer_ignores_previous_round_baseline(tmp_path) -> list[tuple[str, str]]:
    from playwright.async_api import async_playwright

    engine = _engine(tmp_path)
    captures: list[tuple[str, str]] = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <main>
              <div class="message-content" id="answer">第一轮已显示字幕</div>
            </main>
            """
        )
        await engine._install_capture_observer(
            page,
            lambda text, event_type: captures.append((text, event_type)),
        )
        baseline = await engine._extract_visible_text(page)
        await engine._set_capture_baseline_filter(page, baseline)
        await engine._set_capture_enabled(page, True)
        await page.evaluate("window.__dstEmitCapture && window.__dstEmitCapture()")
        await asyncio.sleep(0.1)
        await page.evaluate(
            """
            () => {
                document.querySelector("#answer").innerText =
                    "第一轮已显示字幕\\n\\n第二轮新字幕";
                window.__dstEmitCapture && window.__dstEmitCapture();
            }
            """
        )
        await asyncio.sleep(0.1)
        await browser.close()
    return captures


def test_mutation_observer_ignores_previous_round_baseline(tmp_path) -> None:
    captures = asyncio.run(_observer_ignores_previous_round_baseline(tmp_path))

    assert captures == [
        ("第一轮已显示字幕\n\n第二轮新字幕", "mutation_capture")
    ]


async def _capture_clicks_continue_after_quiet(tmp_path) -> tuple[str, bool, list[str]]:
    from playwright.async_api import async_playwright

    logs: list[str] = []
    captures: list[tuple[str, str]] = []
    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        stable_seconds=0.0,
        unknown_stable_seconds=1.0,
    )
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(continue_check_interval_ms=0),
        logs.append,
        None,
    )
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <main>
              <div id="answer">第一段字幕</div>
              <button
                id="continue"
                onclick="window.__clickedContinue = true; this.remove();"
                style="width:120px;height:32px;"
              >继续生成</button>
              <button aria-label="发送" style="width:32px;height:32px;"></button>
            </main>
            """
        )
        await page.evaluate(
            "window.__dstCollectCandidateText = () => document.querySelector('#answer').innerText"
        )
        result = await engine._capture_until_stable(
            page,
            lambda text, event_type: captures.append((text, event_type)),
            detector,
        )
        did_click = await page.evaluate("Boolean(window.__clickedContinue)")
        await browser.close()
    return result.text, did_click, logs


def test_capture_checks_continue_only_after_quiet_truncation(tmp_path) -> None:
    text, did_click, logs = asyncio.run(_capture_clicks_continue_after_quiet(tmp_path))

    assert text == "第一段字幕"
    assert did_click is True
    assert logs == ["检测到继续生成按钮，已自动点击第 1 次"]


async def _capture_does_not_scan_continue_when_page_is_idle(tmp_path) -> tuple[bool, list[str]]:
    from playwright.async_api import async_playwright

    logs: list[str] = []
    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        stable_seconds=0.0,
        unknown_stable_seconds=1.0,
    )
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(continue_check_interval_ms=0),
        logs.append,
        None,
    )
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <main>
              <div id="answer">第一段字幕</div>
              <section>下一步请继续处理，但页面没有截断按钮。</section>
              <button aria-label="发送" style="width:32px;height:32px;"></button>
            </main>
            """
        )
        await page.evaluate(
            "window.__dstCollectCandidateText = () => document.querySelector('#answer').innerText"
        )
        await engine._capture_until_stable(
            page,
            lambda _text, _event_type: None,
            detector,
        )
        did_click = await page.evaluate("Boolean(window.__clickedContinue)")
        await browser.close()
    return bool(did_click), logs


def test_capture_does_not_scan_continue_until_truncated(tmp_path) -> None:
    did_click, logs = asyncio.run(_capture_does_not_scan_continue_when_page_is_idle(tmp_path))

    assert did_click is False
    assert logs == []


async def _capture_clicks_continue_when_button_appears_after_idle(tmp_path) -> bool:
    from playwright.async_api import async_playwright

    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        stable_seconds=0.1,
        unknown_stable_seconds=1.0,
    )
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(continue_check_interval_ms=100),
        lambda _message: None,
        None,
    )
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <main>
              <div id="answer">第一段字幕</div>
              <button aria-label="发送" style="width:32px;height:32px;"></button>
            </main>
            """
        )
        await page.evaluate(
            """
            () => {
                window.__dstCollectCandidateText = () => document.querySelector('#answer').innerText;
                window.setTimeout(() => {
                    const button = document.createElement('button');
                    button.textContent = '继续生成';
                    button.style.width = '120px';
                    button.style.height = '32px';
                    button.onclick = () => {
                        window.__clickedLateContinue = true;
                        button.remove();
                    };
                    document.querySelector('main').appendChild(button);
                }, 600);
            }
            """
        )
        await engine._capture_until_stable(
            page,
            lambda _text, _event_type: None,
            detector,
        )
        did_click = await page.evaluate("Boolean(window.__clickedLateContinue)")
        await browser.close()
    return bool(did_click)


def test_capture_waits_briefly_for_late_continue_button(tmp_path) -> None:
    assert asyncio.run(_capture_clicks_continue_when_button_appears_after_idle(tmp_path))


async def _capture_clicks_preview_continue_while_text_changes(
    tmp_path,
) -> tuple[str, bool, list[str]]:
    from playwright.async_api import async_playwright

    logs: list[str] = []
    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        response_timeout_seconds=3.0,
        stable_seconds=1.0,
        unknown_stable_seconds=1.0,
    )
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(continue_check_interval_ms=100),
        logs.append,
        None,
    )
    plain_continue_text = "\n".join("<span>继续</span>" for _ in range(24))
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            f"""
            <main>
              <section id="old-text">{plain_continue_text}</section>
              <div id="answer">第一段字幕 0</div>
              <div
                id="preview-continue"
                onclick="
                  window.__clickedPreviewContinue = true;
                  window.clearInterval(window.__answerTicker);
                  document.querySelector('#answer').innerText = '点击继续后的字幕';
                  document.querySelector('#preview-continue').remove();
                "
                style="width:120px;height:32px;cursor:pointer;"
              ><span>继续生成</span></div>
              <button aria-label="发送" style="width:32px;height:32px;"></button>
            </main>
            """
        )
        await page.evaluate(
            """
            () => {
                let count = 1;
                window.__dstCollectCandidateText = () => document.querySelector('#answer').innerText;
                window.__answerTicker = window.setInterval(() => {
                    document.querySelector('#answer').innerText = `第一段字幕 ${count}`;
                    count += 1;
                }, 50);
            }
            """
        )
        result = await engine._capture_until_stable(
            page,
            lambda _text, _event_type: None,
            detector,
        )
        did_click = await page.evaluate("Boolean(window.__clickedPreviewContinue)")
        await browser.close()
    return result.text, bool(did_click), logs


def test_capture_clicks_preview_continue_even_while_text_keeps_changing(tmp_path) -> None:
    text, did_click, logs = asyncio.run(
        _capture_clicks_preview_continue_while_text_changes(tmp_path)
    )

    assert text == "点击继续后的字幕"
    assert did_click is True
    assert logs == ["检测到继续生成按钮，已自动点击第 1 次"]


async def _capture_retries_busy_continue_without_fast_mode(tmp_path) -> tuple[str, bool, bool, list[str]]:
    from playwright.async_api import async_playwright

    logs: list[str] = []
    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        response_timeout_seconds=3.0,
        stable_seconds=0.0,
        unknown_stable_seconds=0.2,
    )
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(
            max_continue_clicks=0,
            continue_check_interval_ms=0,
            busy_retry_interval_seconds=0.0,
        ),
        logs.append,
        None,
    )
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <main>
              <section id="busy">服务器繁忙，请稍后再试，或使用快速模式</section>
              <button
                id="continue"
                onclick="
                  window.__clickedContinue = true;
                  document.querySelector('#busy').remove();
                  document.querySelector('#continue').remove();
                  document.querySelector('#answer').innerText = '恢复后的字幕';
                "
                style="width:120px;height:32px;"
              >继续生成</button>
              <button
                id="fast"
                onclick="window.__clickedFast = true"
                style="width:96px;height:32px;"
              >快速模式</button>
              <div id="answer"></div>
            </main>
            """
        )
        await page.evaluate(
            "window.__dstCollectCandidateText = () => document.querySelector('#answer').innerText"
        )
        result = await engine._capture_until_stable(
            page,
            lambda _text, _event_type: None,
            detector,
        )
        did_click_continue = await page.evaluate("Boolean(window.__clickedContinue)")
        did_click_fast = await page.evaluate("Boolean(window.__clickedFast)")
        await browser.close()
    return result.text, did_click_continue, did_click_fast, logs


def test_capture_retries_busy_continue_without_fast_mode(tmp_path) -> None:
    text, did_click_continue, did_click_fast, logs = asyncio.run(
        _capture_retries_busy_continue_without_fast_mode(tmp_path)
    )

    assert text == "恢复后的字幕"
    assert did_click_continue is True
    assert did_click_fast is False
    assert logs == ["检测到服务器繁忙提示，已按间隔自动点击继续生成第 1 次，继续等待恢复。"]


async def _capture_stops_without_clicking_continue_while_generating(
    tmp_path,
) -> tuple[bool, bool, bool]:
    from playwright.async_api import async_playwright

    checks = {"count": 0}

    def should_stop() -> bool:
        checks["count"] += 1
        return checks["count"] >= 3

    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        stable_seconds=0.0,
        unknown_stable_seconds=1.0,
    )
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(continue_check_interval_ms=0),
        lambda _message: None,
        None,
    )
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(
            """
            <main>
              <div id="answer">第一段字幕</div>
              <button
                onclick="window.__clickedContinue = true"
                style="width:120px;height:32px;"
              >继续生成</button>
              <button
                aria-label="停止生成"
                onclick="window.__clickedStop = true"
                style="width:32px;height:32px;"
              ></button>
            </main>
            """
        )
        await page.evaluate(
            "window.__dstCollectCandidateText = () => document.querySelector('#answer').innerText"
        )
        result = await engine._capture_until_stable(
            page,
            lambda _text, _event_type: None,
            detector,
            should_stop=should_stop,
        )
        did_click_continue = await page.evaluate("Boolean(window.__clickedContinue)")
        did_click_stop = await page.evaluate("Boolean(window.__clickedStop)")
        await browser.close()
    return result.stopped_by_user, did_click_continue, did_click_stop


def test_capture_does_not_click_continue_while_generation_is_active(tmp_path) -> None:
    stopped, did_click_continue, did_click_stop = asyncio.run(
        _capture_stops_without_clicking_continue_while_generating(tmp_path)
    )

    assert stopped is True
    assert did_click_continue is False
    assert did_click_stop is True


async def _capture_finishes_when_target_complete(tmp_path) -> tuple[str, list[tuple[str, str]]]:
    from playwright.async_api import async_playwright

    captures: list[tuple[str, str]] = []
    engine = DeepSeekWebEngine(
        _engine(tmp_path).settings,
        stable_seconds=30.0,
        unknown_stable_seconds=30.0,
    )
    detector = ContinueGenerationDetector(
        ContinueGenerationConfig(auto_continue_enabled=False),
        lambda _message: None,
        None,
    )
    complete_srt = """1
00:00:01,000 --> 00:00:02,000
你好

2
00:00:03,000 --> 00:00:04,000
世界
"""
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content("<main><div id='answer'></div></main>")
        await page.evaluate(
            """
            (text) => {
                document.querySelector('#answer').innerText = text;
                window.__dstCollectCandidateText = () => document.querySelector('#answer').innerText;
            }
            """,
            complete_srt,
        )
        result = await engine._capture_until_stable(
            page,
            lambda text, event_type: captures.append((text, event_type)),
            detector,
            is_capture_complete=lambda text: text == complete_srt,
        )
        await browser.close()
    return result.text, captures


def test_capture_exits_immediately_when_target_complete(tmp_path) -> None:
    text, captures = asyncio.run(_capture_finishes_when_target_complete(tmp_path))

    assert "2\n00:00:03,000 --> 00:00:04,000\n世界" in text
    assert captures[-1][1] == "target_complete_capture"
