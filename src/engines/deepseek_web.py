from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Callable

from src.config.constants import (
    DEFAULT_BUSY_RETRY_INTERVAL_SECONDS,
    DEFAULT_CONTINUE_CHECK_INTERVAL_MS,
    DEFAULT_CONTINUE_CLICK_COOLDOWN_MS,
    DEFAULT_MAX_CONTINUE_CLICKS,
)
from src.config.settings import Settings

CaptureCallback = Callable[[str, str], None]
LogCallback = Callable[[str], None]
ContinueCallback = Callable[[str, int], None]
StopCallback = Callable[[], bool]
CaptureCompleteCallback = Callable[[tuple[str, ...]], bool]

MAX_PLAYWRIGHT_FILL_CHARS = 20000
MAX_KEYBOARD_INSERT_CHARS = 8000
UNKNOWN_GENERATION_STABLE_SECONDS = 8.0
CAPTURE_POLL_INTERVAL_SECONDS = 0.15
CONTINUE_BUTTON_APPEARANCE_GRACE_SECONDS = 2.0
MAX_WEB_PROMPT_RUNS = 6


class BrowserClosedByUserError(RuntimeError):
    pass


def is_browser_closed_error(exc: BaseException) -> bool:
    message = str(exc)
    return (
        "Target page, context or browser has been closed" in message
        or "Browser has been closed" in message
        or "browser has been closed" in message
        or "Target closed" in message
    )


def raise_if_browser_closed(exc: BaseException) -> None:
    if is_browser_closed_error(exc):
        raise BrowserClosedByUserError("浏览器已关闭，任务已取消。") from exc


def ensure_page_open(page: object) -> None:
    try:
        if bool(page.is_closed()):
            raise BrowserClosedByUserError("浏览器已关闭，任务已取消。")
    except AttributeError:
        return


@dataclass(frozen=True)
class ContinueGenerationConfig:
    auto_continue_enabled: bool = True
    max_continue_clicks: int = DEFAULT_MAX_CONTINUE_CLICKS
    continue_check_interval_ms: int = DEFAULT_CONTINUE_CHECK_INTERVAL_MS
    continue_click_cooldown_ms: int = DEFAULT_CONTINUE_CLICK_COOLDOWN_MS
    busy_retry_interval_seconds: float = DEFAULT_BUSY_RETRY_INTERVAL_SECONDS
    max_busy_retry_clicks: int = 0


@dataclass(frozen=True)
class WebTranslationResult:
    latest_text: str
    continue_click_count: int
    outputs: tuple[str, ...] = ()
    stopped_by_user: bool = False


@dataclass(frozen=True)
class WebCaptureResult:
    text: str
    stopped_by_user: bool = False


NextPromptCallback = Callable[[tuple[str, ...]], str | None]


class ContinueGenerationDetector:
    _continue_pattern = re.compile(
        r"^\s*(继续生成|继续|Continue generating|Continue)\s*$",
        re.IGNORECASE,
    )
    _continue_compact_labels = {
        "继续生成",
        "继续",
        "continuegenerating",
        "continue",
    }
    _unsafe_pattern = re.compile(r"(登录|注册|验证|充值|订阅|删除|清空)")
    def __init__(
        self,
        config: ContinueGenerationConfig,
        on_log: LogCallback,
        on_before_continue: ContinueCallback | None,
    ) -> None:
        self.config = config
        self.on_log = on_log
        self.on_before_continue = on_before_continue
        self.continue_click_count = 0
        self._normal_continue_click_count = 0
        self.busy_retry_click_count = 0
        self._next_check_at = 0.0
        self._next_busy_retry_at = 0.0
        self._cooldown_until = 0.0
        self._max_reported = False
        self._busy_wait_reported = False
        self._busy_max_reported = False

    @property
    def truncation_check_delay_seconds(self) -> float:
        return max(self.config.continue_check_interval_ms, 0) / 1000

    async def maybe_click(self, page: object, latest_text: str) -> bool:
        if not self.config.auto_continue_enabled:
            return False
        now = time.monotonic()
        interval = max(self.config.continue_check_interval_ms, 500) / 1000
        if now < self._next_check_at or now < self._cooldown_until:
            return False
        self._next_check_at = now + interval

        if self._normal_continue_click_count >= self.config.max_continue_clicks:
            if not self._max_reported:
                self.on_log("已达到最大继续生成次数，请用户手动检查。")
                self._max_reported = True
            return False

        button = await self._find_continue_button(page)
        if button is None:
            return False

        return await self._click_and_record(button, latest_text)

    async def click_available_now(self, page: object, latest_text: str) -> bool:
        if not self.config.auto_continue_enabled:
            return False
        if self._normal_continue_click_count >= self.config.max_continue_clicks:
            return False
        button = await self._find_continue_button(page)
        if button is None:
            return False

        return await self._click_and_record(button, latest_text)

    async def maybe_click_busy_retry(self, page: object, latest_text: str) -> bool:
        if not self.config.auto_continue_enabled:
            return False
        if self.config.max_busy_retry_clicks > 0 and (
            self.busy_retry_click_count >= self.config.max_busy_retry_clicks
        ):
            if not self._busy_max_reported:
                self.on_log("服务器繁忙重试次数已达到上限，请用户手动检查。")
                self._busy_max_reported = True
            return False

        now = time.monotonic()
        interval = max(self.config.busy_retry_interval_seconds, 0.0)
        if self._next_busy_retry_at <= 0:
            self._next_busy_retry_at = now + interval
            if interval > 0 and not self._busy_wait_reported:
                self.on_log(
                    "检测到 DeepSeek 服务器繁忙，将保持当前页面，"
                    f"约 {interval:g} 秒后自动点击继续生成重试；不会切换快速模式。"
                )
                self._busy_wait_reported = True
            if interval > 0:
                return False
        if now < self._next_busy_retry_at or now < self._cooldown_until:
            return False

        button = await self._find_continue_button(page)
        self._next_busy_retry_at = now + interval
        if button is None:
            return False

        return await self._click_and_record(
            button,
            latest_text,
            count_towards_normal_limit=False,
            success_log=(
                "检测到服务器繁忙提示，已按间隔自动点击继续生成"
                f"第 {self.busy_retry_click_count + 1} 次，继续等待恢复。"
            ),
        )

    async def _click_and_record(
        self,
        button: object,
        latest_text: str,
        count_towards_normal_limit: bool = True,
        success_log: str | None = None,
    ) -> bool:
        next_count = self.continue_click_count + 1
        if not await self._click_continue_candidate(button):
            self.on_log("检测到继续生成按钮，但自动点击未成功，将继续等待页面状态。")
            return False
        if self.on_before_continue is not None:
            self.on_before_continue(latest_text, next_count)
        self.continue_click_count = next_count
        if count_towards_normal_limit:
            self._normal_continue_click_count += 1
        else:
            self.busy_retry_click_count += 1
        self.on_log(success_log or f"检测到继续生成按钮，已自动点击第 {next_count} 次")
        self._cooldown_until = time.monotonic() + (
            max(self.config.continue_click_cooldown_ms, 1000) / 1000
        )
        return True

    async def _click_continue_candidate(self, button: object) -> bool:
        try:
            clicked = await button.evaluate(
                """
                (element) => {
                    function clickableAncestor(node) {
                        let current = node;
                        let depth = 0;
                        while (current && current instanceof HTMLElement && depth < 6) {
                            const role = (current.getAttribute("role") || "").toLowerCase();
                            const tabIndex = current.getAttribute("tabindex");
                            const cursor = window.getComputedStyle(current).cursor;
                            if (
                                current.tagName === "BUTTON"
                                || role === "button"
                                || current.tagName === "A"
                                || current.hasAttribute("onclick")
                                || tabIndex !== null
                                || cursor === "pointer"
                            ) {
                                return current;
                            }
                            current = current.parentElement;
                            depth += 1;
                        }
                        return null;
                    }
                    const control = clickableAncestor(element);
                    if (!(control instanceof HTMLElement)) return false;
                    if (control.disabled) return false;
                    if (control.getAttribute("aria-disabled") === "true") return false;
                    if (control.getAttribute("disabled") !== null) return false;
                    control.scrollIntoView({ block: "center", inline: "center" });
                    for (const eventName of ["pointerdown", "mousedown", "pointerup", "mouseup"]) {
                        control.dispatchEvent(new MouseEvent(eventName, {
                            bubbles: true,
                            cancelable: true,
                            view: window
                        }));
                    }
                    control.click();
                    return true;
                }
                """
            )
            if clicked:
                return True
        except Exception as exc:
            raise_if_browser_closed(exc)

        try:
            await button.click(timeout=1500)
            return True
        except Exception as exc:
            raise_if_browser_closed(exc)

        try:
            clicked = await button.evaluate(
                """
                (element) => {
                    function clickableAncestor(node) {
                        let current = node;
                        let depth = 0;
                        while (current && current instanceof HTMLElement && depth < 6) {
                            const role = (current.getAttribute("role") || "").toLowerCase();
                            const tabIndex = current.getAttribute("tabindex");
                            const cursor = window.getComputedStyle(current).cursor;
                            if (
                                current.tagName === "BUTTON"
                                || role === "button"
                                || current.tagName === "A"
                                || current.hasAttribute("onclick")
                                || tabIndex !== null
                                || cursor === "pointer"
                            ) {
                                return current;
                            }
                            current = current.parentElement;
                            depth += 1;
                        }
                        return null;
                    }
                    const control = clickableAncestor(element);
                    if (!(control instanceof HTMLElement)) return false;
                    if (control.disabled) return false;
                    if (control.getAttribute("aria-disabled") === "true") return false;
                    if (control.getAttribute("disabled") !== null) return false;
                    control.scrollIntoView({ block: "center", inline: "center" });
                    for (const eventName of ["pointerdown", "mousedown", "pointerup", "mouseup"]) {
                        control.dispatchEvent(new MouseEvent(eventName, {
                            bubbles: true,
                            cancelable: true,
                            view: window
                        }));
                    }
                    control.click();
                    return true;
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return False
        return bool(clicked)

    async def _find_continue_button(self, page: object) -> object | None:
        dom_candidate = await self._find_continue_button_by_dom(page)
        if dom_candidate is not None:
            return dom_candidate

        locators = [
            page.get_by_role("button", name=self._continue_pattern),
            page.locator("button").filter(has_text=self._continue_pattern),
            page.locator("[role='button']").filter(has_text=self._continue_pattern),
            page.locator(
                "button[aria-label*='继续'], button[title*='继续'], "
                "[role='button'][aria-label*='继续'], [role='button'][title*='继续'], "
                "button[aria-label*='Continue'], button[title*='Continue'], "
                "[role='button'][aria-label*='Continue'], [role='button'][title*='Continue']"
            ),
            page.get_by_text(self._continue_pattern),
        ]
        for locator in locators:
            try:
                count = min(await locator.count(), 48)
            except Exception as exc:
                # If the user closes the browser, propagate cancellation instead
                # of hiding it as "no continue button".
                raise_if_browser_closed(exc)
                continue
            for index in range(count - 1, -1, -1):
                button = locator.nth(index)
                try:
                    if not await button.is_visible(timeout=200):
                        continue
                    if not await button.is_enabled(timeout=200):
                        continue
                    label = await self._candidate_label(button)
                    if not self._is_continue_label(label):
                        continue
                    if not await self._has_clickable_ancestor(button):
                        continue
                    if not await self._is_safe_button_context(button):
                        continue
                    return button
                except Exception as exc:
                    raise_if_browser_closed(exc)
                    continue
        return None

    async def _find_continue_button_by_dom(self, page: object) -> object | None:
        try:
            handle = await page.evaluate_handle(
                """
                () => {
                    const continuePattern = /^\\s*(继续生成|继续|Continue generating|Continue)\\s*$/i;
                    const unsafePattern = /(登录|注册|验证|充值|订阅|删除|清空)/;

                    function isVisible(element) {
                        if (!(element instanceof HTMLElement)) return false;
                        const style = window.getComputedStyle(element);
                        const rect = element.getBoundingClientRect();
                        return style.display !== "none"
                            && style.visibility !== "hidden"
                            && rect.width > 0
                            && rect.height > 0;
                    }

                    function isDisabled(element) {
                        return element.disabled
                            || element.getAttribute("aria-disabled") === "true"
                            || element.getAttribute("disabled") !== null;
                    }

                    function compactLabel(label) {
                        return String(label || "")
                            .replace(/[\\s:：,，.。!！?？·•|\\-_/]+/g, "")
                            .toLowerCase();
                    }

                    function isContinueLabel(label) {
                        const normalized = String(label || "").replace(/\\s+/g, " ").trim();
                        if (continuePattern.test(normalized)) return true;
                        const compact = compactLabel(normalized);
                        return compact === "继续生成"
                            || compact === "继续"
                            || compact === "continuegenerating"
                            || compact === "continue";
                    }

                    function labelFor(control, element) {
                        const parts = [
                            control.innerText || control.textContent || "",
                            control.getAttribute("aria-label") || "",
                            control.getAttribute("title") || "",
                            element.innerText || element.textContent || "",
                            element.getAttribute("aria-label") || "",
                            element.getAttribute("title") || ""
                        ].map((part) => String(part).trim()).filter(Boolean);
                        const unique = [];
                        for (const part of parts) {
                            if (!unique.includes(part)) unique.push(part);
                        }
                        return unique.join(" ");
                    }

                    function clickableAncestor(node) {
                        let current = node;
                        let depth = 0;
                        while (current && current instanceof HTMLElement && depth < 6) {
                            const role = (current.getAttribute("role") || "").toLowerCase();
                            const tabIndex = current.getAttribute("tabindex");
                            const cursor = window.getComputedStyle(current).cursor;
                            const semanticLabel = [
                                current.getAttribute("aria-label") || "",
                                current.getAttribute("title") || ""
                            ].join(" ");
                            if (
                                current.tagName === "BUTTON"
                                || role === "button"
                                || current.tagName === "A"
                                || current.hasAttribute("onclick")
                                || tabIndex !== null
                                || cursor === "pointer"
                                || /继续|Continue/i.test(semanticLabel)
                            ) {
                                return current;
                            }
                            current = current.parentElement;
                            depth += 1;
                        }
                        return null;
                    }

                    function isSafeContext(control) {
                        const parent = control.parentElement;
                        const grandParent = parent ? parent.parentElement : null;
                        const nearText = [
                            control.innerText || control.textContent || "",
                            parent ? (parent.innerText || parent.textContent || "") : "",
                            grandParent ? (grandParent.innerText || grandParent.textContent || "") : ""
                        ].join(" ").slice(0, 500);
                        return !unsafePattern.test(nearText);
                    }

                    const root = document.querySelector("main") || document.body;
                    const elements = Array.from(root.querySelectorAll(
                        "button,[role='button'],a,[onclick],[tabindex],[aria-label],[title],div,span"
                    ));
                    let latest = null;
                    for (const element of elements) {
                        const roughText = [
                            element.innerText || element.textContent || "",
                            element.getAttribute("aria-label") || "",
                            element.getAttribute("title") || ""
                        ].join(" ");
                        if (!/继续|Continue/i.test(roughText)) continue;
                        if (!isVisible(element)) continue;
                        const control = clickableAncestor(element);
                        if (!control || !isVisible(control) || isDisabled(control)) continue;
                        const label = labelFor(control, element);
                        if (!isContinueLabel(label)) continue;
                        if (!isSafeContext(control)) continue;
                        latest = control;
                    }
                    return latest;
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return None
        try:
            return handle.as_element()
        except AttributeError:
            return None

    async def _has_clickable_ancestor(self, button: object) -> bool:
        try:
            return bool(
                await button.evaluate(
                    """
                    (element) => {
                        let current = element;
                        let depth = 0;
                        while (current && current instanceof HTMLElement && depth < 6) {
                            const role = (current.getAttribute("role") || "").toLowerCase();
                            const tabIndex = current.getAttribute("tabindex");
                            const cursor = window.getComputedStyle(current).cursor;
                            const semanticLabel = [
                                current.getAttribute("aria-label") || "",
                                current.getAttribute("title") || ""
                            ].join(" ");
                            if (
                                current.tagName === "BUTTON"
                                || role === "button"
                                || current.tagName === "A"
                                || current.hasAttribute("onclick")
                                || tabIndex !== null
                                || cursor === "pointer"
                                || /继续|Continue/i.test(semanticLabel)
                            ) {
                                return true;
                            }
                            current = current.parentElement;
                            depth += 1;
                        }
                        return false;
                    }
                    """
                )
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise

    async def _candidate_label(self, button: object) -> str:
        try:
            label = await button.evaluate(
                """
                (element) => {
                    const control = element.closest("button,[role='button']") || element;
                    const parts = [
                        control.innerText || control.textContent || "",
                        control.getAttribute("aria-label") || "",
                        control.getAttribute("title") || "",
                        element.innerText || element.textContent || "",
                        element.getAttribute("aria-label") || "",
                        element.getAttribute("title") || ""
                    ].map((part) => String(part).trim()).filter(Boolean);
                    const unique = [];
                    for (const part of parts) {
                        if (!unique.includes(part)) unique.push(part);
                    }
                    return unique.join(" ");
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise
        return re.sub(r"\s+", " ", str(label)).strip()

    @classmethod
    def _is_continue_label(cls, label: str) -> bool:
        if cls._continue_pattern.fullmatch(label):
            return True
        compact = re.sub(r"[\s:：,，.。!！?？·•|\-_/]+", "", label).lower()
        return compact in cls._continue_compact_labels

    async def _is_safe_button_context(self, button: object) -> bool:
        try:
            text = await button.evaluate(
                """
                (element) => {
                    const button = element.closest("button,[role='button']") || element;
                    const parent = button.parentElement;
                    const grandParent = parent ? parent.parentElement : null;
                    const nearText = [
                        button.innerText || button.textContent || "",
                        parent ? (parent.innerText || parent.textContent || "") : "",
                        grandParent ? (grandParent.innerText || grandParent.textContent || "") : ""
                    ].join(" ").slice(0, 500);
                    return nearText;
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise
        return not self._unsafe_pattern.search(str(text))


class DeepSeekWebEngine:
    name = "web"

    def __init__(
        self,
        settings: Settings,
        response_timeout_seconds: float = 600.0,
        stable_seconds: float = 2.0,
        unknown_stable_seconds: float = UNKNOWN_GENERATION_STABLE_SECONDS,
    ) -> None:
        self.settings = settings
        self.response_timeout_seconds = response_timeout_seconds
        self.stable_seconds = stable_seconds
        self.unknown_stable_seconds = unknown_stable_seconds

    async def translate(
        self,
        prompt_text: str,
        on_capture: CaptureCallback,
        on_log: LogCallback | None = None,
        continue_config: ContinueGenerationConfig | None = None,
        on_before_continue: ContinueCallback | None = None,
        next_prompt_callback: NextPromptCallback | None = None,
        should_stop: StopCallback | None = None,
        capture_complete_callback: CaptureCompleteCallback | None = None,
        enable_deep_thinking: bool = True,
        start_new_page: bool = False,
    ) -> WebTranslationResult:
        log = on_log or (lambda _message: None)
        try:
            from playwright.async_api import TimeoutError as PlaywrightTimeoutError
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "未安装 Playwright。请先运行: pip install -r requirements.txt && python -m playwright install chromium"
            ) from exc

        self.settings.browser_profile_dir.mkdir(parents=True, exist_ok=True)
        detector = ContinueGenerationDetector(
            continue_config or ContinueGenerationConfig(),
            log,
            on_before_continue,
        )
        async with async_playwright() as playwright:
            try:
                context = await playwright.chromium.launch_persistent_context(
                    user_data_dir=str(self.settings.browser_profile_dir),
                    headless=False,
                    viewport={"width": 1280, "height": 900},
                    args=[
                        "--disable-background-timer-throttling",
                        "--disable-renderer-backgrounding",
                        "--disable-backgrounding-occluded-windows",
                        "--disable-features=CalculateNativeWinOcclusion",
                    ],
                )
            except Exception as exc:
                message = str(exc)
                if "Executable doesn't exist" in message:
                    raise RuntimeError(
                        "Web 模式缺少 Playwright Chromium 浏览器文件。"
                        "请使用重新打包后的完整 dist\\DeepSeek Translation Studio 文件夹，"
                        "不要只复制单个 exe；开发环境可运行 python -m playwright install chromium。"
                    ) from exc
                raise
            try:
                if start_new_page:
                    page = await context.new_page()
                    log("已打开新的 DeepSeek 网页窗口用于补译。")
                else:
                    page = context.pages[0] if context.pages else await context.new_page()
                await page.goto(self.settings.deepseek_web_url, wait_until="domcontentloaded")
                log("DeepSeek 网页已打开。首次使用时请在浏览器中手动登录。")
                await self._wait_for_prompt_box(page, log, PlaywrightTimeoutError)
                await self._select_expert_mode(page, log)
                if enable_deep_thinking:
                    await self._enable_deep_thinking(page, log)
                else:
                    await self._disable_deep_thinking(page, log)
                await self._install_capture_observer(page, on_capture)

                outputs: list[str] = []
                current_prompt = prompt_text
                stopped_by_user = False
                for prompt_index in range(MAX_WEB_PROMPT_RUNS):
                    await self._wait_for_prompt_box(page, log, PlaywrightTimeoutError)
                    await self._set_capture_enabled(page, False)
                    await self._set_prompt_capture_filter(page, current_prompt)
                    baseline_text = await self._extract_visible_text(page)
                    await self._set_capture_baseline_filter(page, baseline_text)
                    if prompt_index > 0:
                        log("在当前 DeepSeek 对话中继续发送剩余字幕。")
                    await self._fill_prompt(page, current_prompt, log)
                    await self._send_prompt(page)
                    await self._set_capture_enabled(page, True)
                    log("Prompt 已发送，开始捕获页面已显示文本。")
                    existing_outputs = tuple(outputs)
                    is_capture_complete = (
                        (
                            lambda text, existing_outputs=existing_outputs: capture_complete_callback(
                                existing_outputs + (text,)
                            )
                        )
                        if capture_complete_callback is not None
                        else None
                    )
                    capture_result = await self._capture_until_stable(
                        page,
                        on_capture,
                        detector,
                        should_stop=should_stop,
                        is_capture_complete=is_capture_complete,
                        baseline_text=baseline_text,
                    )
                    outputs.append(capture_result.text)
                    if capture_result.stopped_by_user:
                        stopped_by_user = True
                        log("已请求停止网页输出，开始整理当前捕获内容。")
                        break

                    if next_prompt_callback is None:
                        break
                    decision = next_prompt_callback(tuple(outputs))
                    if not decision:
                        break
                    current_prompt = decision
                else:
                    log("已达到当前对话内最大连续发送次数，停止自动续译。")

                latest_text = next(
                    (output for output in reversed(outputs) if output.strip()),
                    outputs[-1] if outputs else "",
                )
                return WebTranslationResult(
                    latest_text=latest_text,
                    continue_click_count=detector.continue_click_count,
                    outputs=tuple(outputs),
                    stopped_by_user=stopped_by_user,
                )
            finally:
                try:
                    await context.close()
                except Exception as exc:
                    if not is_browser_closed_error(exc):
                        raise

    async def _wait_for_prompt_box(self, page: object, log: LogCallback, timeout_error: type[Exception]) -> None:
        selectors = self._prompt_selectors()
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            ensure_page_open(page)
            for selector in selectors:
                locator = page.locator(selector).last
                try:
                    if await locator.count() > 0 and await locator.is_visible(timeout=500):
                        return
                except timeout_error:
                    continue
                except Exception as exc:
                    raise_if_browser_closed(exc)
                    continue
            log("等待输入框出现；如果页面要求登录，请在打开的浏览器中手动完成。")
            await asyncio.sleep(3)
        raise RuntimeError("等待 DeepSeek 输入框超时。")

    async def _select_expert_mode(self, page: object, log: LogCallback) -> None:
        ensure_page_open(page)
        locators = [
            page.get_by_role("button", name=re.compile(r"^\s*专家模式\s*$")),
            page.get_by_text("专家模式", exact=True),
        ]
        for locator in locators:
            try:
                count = min(await locator.count(), 3)
            except Exception as exc:
                raise_if_browser_closed(exc)
                continue
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if await candidate.is_visible(timeout=300):
                        await candidate.click(timeout=1000)
                        log("已切换 DeepSeek 网页为专家模式。")
                        await asyncio.sleep(0.3)
                        return
                except Exception as exc:
                    raise_if_browser_closed(exc)
                    continue

    async def _enable_deep_thinking(self, page: object, log: LogCallback) -> None:
        await self._set_deep_thinking(page, log, enabled=True)

    async def _disable_deep_thinking(self, page: object, log: LogCallback) -> None:
        await self._set_deep_thinking(page, log, enabled=False)

    async def _set_deep_thinking(
        self,
        page: object,
        log: LogCallback,
        *,
        enabled: bool,
    ) -> None:
        ensure_page_open(page)
        locators = [
            page.get_by_role("button", name=re.compile(r"^\s*深度思考\s*$")),
            page.locator("button").filter(has_text=re.compile(r"^\s*深度思考\s*$")),
            page.get_by_text("深度思考", exact=True),
        ]
        for locator in locators:
            try:
                count = min(await locator.count(), 5)
            except Exception as exc:
                raise_if_browser_closed(exc)
                continue
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if not await candidate.is_visible(timeout=300):
                        continue
                    control = await self._deep_thinking_control_state(candidate)
                    if enabled and control == "enabled":
                        log("DeepSeek 网页深度思考模式已开启。")
                        return
                    if not enabled and control != "enabled":
                        log("DeepSeek 网页深度思考模式当前未开启。")
                        return
                    await candidate.click(timeout=1000)
                    await asyncio.sleep(0.2)
                    if enabled:
                        log("已开启 DeepSeek 网页深度思考模式。")
                    else:
                        log("已关闭 DeepSeek 网页深度思考模式，避免输出思考过程。")
                    return
                except Exception as exc:
                    raise_if_browser_closed(exc)
                    continue

    async def _deep_thinking_control_state(self, candidate: object) -> str:
        try:
            state = await candidate.evaluate(
                """
                (element) => {
                    const control = element.closest("button,[role='button']") || element;
                    const nodes = [
                        control,
                        ...Array.from(control.querySelectorAll("*")),
                        control.parentElement,
                        control.parentElement ? control.parentElement.parentElement : null
                    ].filter(Boolean);
                    const truthy = new Set(["true", "1", "on", "active", "selected", "checked"]);
                    for (const node of nodes) {
                        for (const attr of [
                            "aria-pressed",
                            "aria-selected",
                            "aria-checked",
                            "data-active",
                            "data-selected",
                            "data-state"
                        ]) {
                            const value = (node.getAttribute(attr) || "").toLowerCase();
                            if (truthy.has(value)) return "enabled";
                        }
                        const classes = String(node.className || "").toLowerCase();
                        if (/(^|[-_\\s])(active|selected|checked|enabled)([-_\\s]|$)/.test(classes)) {
                            return "enabled";
                        }
                        const dataset = Object.values(node.dataset || {}).join(" ").toLowerCase();
                        if (/(^|[-_\\s])(active|selected|checked|enabled|on)([-_\\s]|$)/.test(dataset)) {
                            return "enabled";
                        }
                    }
                    const parseRgb = (value) => {
                        const match = String(value).match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/);
                        return match ? [Number(match[1]), Number(match[2]), Number(match[3])] : null;
                    };
                    for (const node of nodes) {
                        const style = window.getComputedStyle(node);
                        const color = parseRgb(style.color);
                        const background = parseRgb(style.backgroundColor);
                        const border = parseRgb(style.borderColor);
                        if (color && color[2] > color[0] + 25 && color[2] >= color[1]) {
                            return "enabled";
                        }
                        if (background && background[2] > background[0] + 12 && background[2] > background[1] + 4) {
                            return "enabled";
                        }
                        if (border && border[2] > border[0] + 12 && border[2] > border[1] + 4) {
                            return "enabled";
                        }
                    }
                    return "unknown";
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise
        return str(state)

    async def _install_capture_observer(self, page: object, on_capture: CaptureCallback) -> None:
        ensure_page_open(page)
        def capture_from_page(text: str, event_type: str = "mutation_capture") -> None:
            if isinstance(text, str):
                on_capture(text, event_type)

        try:
            await page.expose_function("dstCaptureVisibleText", capture_from_page)
            await page.evaluate(
                """
            () => {
                if (window.__dstObserver) {
                    window.__dstObserver.disconnect();
                }
                window.__dstCaptureEnabled = false;
                window.__dstLastCapture = "";
                window.__dstPromptMarker = "";
                window.__dstIgnoredCaptureText = "";

                function visibleText(element) {
                    if (!element || !(element instanceof HTMLElement)) return "";
                    const style = window.getComputedStyle(element);
                    const rect = element.getBoundingClientRect();
                    if (style.display === "none" || style.visibility === "hidden") return "";
                    if (rect.width === 0 || rect.height === 0) return "";
                    return (element.innerText || element.textContent || "").trim();
                }

                function normalizedText(text) {
                    return String(text || "").replace(/\\s+/g, "");
                }

                function isEditableOrUserInput(element) {
                    return Boolean(element.closest("textarea,input,[contenteditable='true'],[contenteditable='plaintext-only'],form"));
                }

                function isUserPromptText(text) {
                    const marker = window.__dstPromptMarker || "";
                    return Boolean(marker && normalizedText(text).includes(marker));
                }

                function isUiChromeText(text) {
                    return /(使用专家模式开始对话|快速模式|专家模式|识图模式|给\\s*DeepSeek\\s*发送消息|深度思考)/.test(text);
                }

                function isSubstantialAnswerText(text) {
                    return text.length >= 12 || /^\\s*[\\[{]/.test(text);
                }

                function isSrtLikeText(text) {
                    return /(^|\\n)\\s*\\d+\\s*\\n\\s*\\d{2}:\\d{2}:\\d{2}[,.]\\d{0,3}\\s*-->/.test(text);
                }

                function collectCandidateText() {
                    const selectors = [
                        "[data-testid*='message']",
                        "[class*='ds-markdown']",
                        "[class*='message-content']",
                        "[class*='markdown']",
                        "[class*='Markdown']",
                        "[class*='answer']",
                        "[class*='response']",
                        "[class*='message']",
                        "main article",
                        "main pre",
                        "main code"
                    ];
                    const candidates = [];
                    for (const selector of selectors) {
                        document.querySelectorAll(selector).forEach((node) => {
                            if (isEditableOrUserInput(node)) return;
                            const text = visibleText(node);
                            if (isUserPromptText(text)) return;
                            if (isUiChromeText(text)) return;
                            if (text && isSubstantialAnswerText(text)) {
                                candidates.push({ node, text });
                            }
                        });
                    }
                    if (candidates.length === 0) {
                        const fallbackNodes = Array.from(
                            document.querySelectorAll("main div, main section, main article")
                        ).filter((node) => {
                            if (!(node instanceof HTMLElement)) return false;
                            if (isEditableOrUserInput(node)) return false;
                            const text = visibleText(node);
                            if (!text || !isSubstantialAnswerText(text) || isUserPromptText(text)) return false;
                            if (isUiChromeText(text)) return false;
                            const childText = Array.from(node.children)
                                .map((child) => visibleText(child))
                                .filter(Boolean)
                                .join("\\n");
                            return !childText || childText.length < text.length * 0.9;
                        });
                        for (const node of fallbackNodes) {
                            const text = visibleText(node);
                            if (text && !isUserPromptText(text)) {
                                candidates.push({ node, text });
                            }
                        }
                    }
                    const srtTexts = candidates
                        .filter((candidate) => isSrtLikeText(candidate.text))
                        .sort((a, b) => {
                            if (a.node === b.node) return 0;
                            return a.node.compareDocumentPosition(b.node) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1;
                        })
                        .map((candidate) => candidate.text);
                    if (srtTexts.length > 0) {
                        return compactUnique(srtTexts).join("\\n\\n").trim();
                    }
                    const texts = candidates.map((candidate) => candidate.text);
                    return compactUnique(texts).join("\\n\\n").trim();
                }

                function compactUnique(texts) {
                    const unique = [];
                    for (const text of texts) {
                        if (unique.some((existing) => existing === text || existing.includes(text))) {
                            continue;
                        }
                        for (let i = unique.length - 1; i >= 0; i -= 1) {
                            if (text.includes(unique[i])) unique.splice(i, 1);
                        }
                        unique.push(text);
                    }
                    return unique;
                }

                function emitCapture() {
                    if (!window.__dstCaptureEnabled) return;
                    const text = collectCandidateText();
                    if (!text || text === window.__dstLastCapture) return;
                    const ignored = window.__dstIgnoredCaptureText || "";
                    if (ignored && normalizedText(text) === ignored) return;
                    window.__dstLastCapture = text;
                    window.dstCaptureVisibleText(text, "mutation_capture");
                }

                let timer = null;
                window.__dstCollectCandidateText = collectCandidateText;
                window.__dstEmitCapture = emitCapture;
                window.__dstObserver = new MutationObserver(() => {
                    window.clearTimeout(timer);
                    timer = window.setTimeout(emitCapture, 30);
                });
                const observeRoot = document.querySelector("main") || document.body;
                window.__dstObserver.observe(observeRoot, {
                    childList: true,
                    subtree: true,
                    characterData: true
                });
                if (window.__dstInterval) window.clearInterval(window.__dstInterval);
                window.__dstInterval = window.setInterval(emitCapture, 150);
            }
            """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise

    async def _set_prompt_capture_filter(self, page: object, prompt_text: str) -> None:
        marker = self._prompt_marker(prompt_text)
        try:
            await page.evaluate(
                """
                (marker) => {
                    window.__dstPromptMarker = marker || "";
                    window.__dstLastCapture = "";
                }
                """,
                marker,
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise

    async def _set_capture_baseline_filter(self, page: object, baseline_text: str) -> None:
        try:
            await page.evaluate(
                """
                (baselineText) => {
                    const normalized = String(baselineText || "").replace(/\\s+/g, "");
                    window.__dstIgnoredCaptureText = normalized;
                    window.__dstLastCapture = "";
                }
                """,
                baseline_text,
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise

    async def _set_capture_enabled(self, page: object, enabled: bool) -> None:
        try:
            await page.evaluate(
                """
                (enabled) => {
                    window.__dstCaptureEnabled = Boolean(enabled);
                    window.__dstLastCapture = "";
                }
                """,
                enabled,
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise

    async def _fill_prompt(self, page: object, prompt_text: str, log: LogCallback) -> None:
        ensure_page_open(page)
        if not prompt_text.strip():
            raise RuntimeError("最终 Prompt 为空，已停止发送。")
        log(f"准备填入 Prompt，长度 {len(prompt_text)}。")
        if await self._fill_prompt_with_dom_script(page, prompt_text):
            await asyncio.sleep(0.2)
            if await self._editor_contains_prompt(page, prompt_text):
                log("Prompt 已填入网页输入框。")
                return

        last_error: Exception | None = None
        for selector in self._prompt_selectors():
            try:
                locator = page.locator(selector)
                count = min(await locator.count(), 12)
            except Exception as exc:
                raise_if_browser_closed(exc)
                last_error = exc
                continue
            for index in range(count - 1, -1, -1):
                candidate = locator.nth(index)
                try:
                    if not await self._is_prompt_candidate(candidate):
                        continue
                    if await self._try_fill_prompt_candidate(page, candidate, prompt_text):
                        log("Prompt 已填入网页输入框。")
                        return
                except Exception as exc:
                    raise_if_browser_closed(exc)
                    last_error = exc
                    continue
        raise RuntimeError(f"未找到可输入 Prompt 的控件: {last_error}")

    async def _fill_prompt_with_dom_script(self, page: object, prompt_text: str) -> bool:
        marker = self._prompt_marker(prompt_text)
        try:
            result = await page.evaluate(
                """
                ({ value, marker }) => {
                    const selectors = [
                        "textarea[name='search']",
                        "main form textarea",
                        "main textarea",
                        "textarea[placeholder*='DeepSeek']",
                        "textarea[placeholder*='发送']",
                        "textarea[placeholder*='消息']",
                        "textarea[placeholder]",
                        "textarea",
                        "main form [contenteditable]",
                        "main [contenteditable][data-placeholder*='DeepSeek']",
                        "main [contenteditable][data-placeholder*='发送']",
                        "main [contenteditable][data-placeholder*='消息']",
                        "main [contenteditable][aria-label*='消息']",
                        "[contenteditable='true'][data-placeholder*='DeepSeek']",
                        "[contenteditable='true'][data-placeholder*='发送']",
                        "[contenteditable='true'][data-placeholder*='消息']",
                        "[contenteditable='true'][data-placeholder]",
                        "[contenteditable='plaintext-only']",
                        "[contenteditable='true']",
                        "[contenteditable]",
                        "main [role='textbox']",
                        "[role='textbox']"
                    ];
                    const seen = new Set();
                    const candidates = [];

                    function isEditable(element) {
                        if (!element || !(element instanceof HTMLElement)) return false;
                        if (element instanceof HTMLTextAreaElement || element instanceof HTMLInputElement) {
                            const type = (element.getAttribute("type") || "").toLowerCase();
                            return type !== "hidden" && !element.disabled && !element.readOnly;
                        }
                        const editable = (element.getAttribute("contenteditable") || "").toLowerCase();
                        return editable === "" || editable === "true" || editable === "plaintext-only"
                            || element.getAttribute("role") === "textbox";
                    }

                    function resolveEditable(element) {
                        if (!element) return null;
                        if (isEditable(element)) {
                            return element;
                        }
                        return element.querySelector(
                            "textarea,input:not([type='hidden']),[contenteditable],[role='textbox']"
                        );
                    }

                    function isVisible(element) {
                        const style = window.getComputedStyle(element);
                        const rect = element.getBoundingClientRect();
                        const parentRect = element.parentElement
                            ? element.parentElement.getBoundingClientRect()
                            : { width: 0, height: 0 };
                        return style.display !== "none"
                            && style.visibility !== "hidden"
                            && Math.max(rect.width, parentRect.width) >= 120
                            && Math.max(rect.height, parentRect.height) >= 16;
                    }

                    function readEditableText(element) {
                        if (element instanceof HTMLTextAreaElement || element instanceof HTMLInputElement) {
                            return element.value || "";
                        }
                        return element.innerText || element.textContent || "";
                    }

                    function normalizedText(text) {
                        return String(text || "").replace(/\\s+/g, "");
                    }

                    function containsMarker(element) {
                        return Boolean(marker && normalizedText(readEditableText(element)).includes(marker));
                    }

                    function selectEditable(element) {
                        element.focus();
                        if (element instanceof HTMLTextAreaElement || element instanceof HTMLInputElement) {
                            if (typeof element.setSelectionRange === "function") {
                                element.setSelectionRange(0, element.value.length);
                            }
                            return;
                        }
                        const selection = window.getSelection();
                        if (!selection) return;
                        const range = document.createRange();
                        range.selectNodeContents(element);
                        selection.removeAllRanges();
                        selection.addRange(range);
                    }

                    function dispatchTextInput(element, inputType) {
                        try {
                            element.dispatchEvent(new InputEvent("beforeinput", {
                                bubbles: true,
                                cancelable: true,
                                composed: true,
                                inputType,
                                data: value
                            }));
                        } catch (_error) {
                            element.dispatchEvent(new Event("beforeinput", {
                                bubbles: true,
                                cancelable: true,
                                composed: true
                            }));
                        }
                        try {
                            element.dispatchEvent(new InputEvent("input", {
                                bubbles: true,
                                cancelable: true,
                                composed: true,
                                inputType,
                                data: value
                            }));
                        } catch (_error) {
                            element.dispatchEvent(new Event("input", {
                                bubbles: true,
                                composed: true
                            }));
                        }
                        element.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
                    }

                    function trySyntheticPaste(element) {
                        try {
                            selectEditable(element);
                            const data = new DataTransfer();
                            data.setData("text/plain", value);
                            const event = new ClipboardEvent("paste", {
                                bubbles: true,
                                cancelable: true,
                                composed: true,
                                clipboardData: data
                            });
                            element.dispatchEvent(event);
                            return containsMarker(element);
                        } catch (_error) {
                            return false;
                        }
                    }

                    function writeEditable(element) {
                        element.focus();
                        if (element instanceof HTMLTextAreaElement || element instanceof HTMLInputElement) {
                            const prototype = element instanceof HTMLTextAreaElement
                                ? HTMLTextAreaElement.prototype
                                : HTMLInputElement.prototype;
                            const descriptor = Object.getOwnPropertyDescriptor(prototype, "value");
                            if (descriptor && descriptor.set) {
                                descriptor.set.call(element, value);
                            } else {
                                element.value = value;
                            }
                            if (typeof element.setSelectionRange === "function") {
                                element.setSelectionRange(value.length, value.length);
                            }
                            dispatchTextInput(element, "insertText");
                            return containsMarker(element);
                        }

                        if (trySyntheticPaste(element)) return true;

                        selectEditable(element);
                        try {
                            document.execCommand("insertText", false, value);
                        } catch (_error) {
                            // Fall through to direct DOM assignment below.
                        }
                        if (containsMarker(element)) {
                            dispatchTextInput(element, "insertText");
                            return true;
                        }

                        element.innerText = value;
                        dispatchTextInput(element, "insertText");
                        return containsMarker(element);
                    }

                    function score(element) {
                        const rect = element.getBoundingClientRect();
                        const placeholder = [
                            element.getAttribute("placeholder") || "",
                            element.getAttribute("data-placeholder") || "",
                            element.getAttribute("aria-label") || "",
                            element.getAttribute("title") || ""
                        ].join(" ");
                        const cls = String(element.className || "");
                        const id = String(element.id || "");
                        const testId = element.getAttribute("data-testid") || "";
                        let value = rect.width * rect.height;
                        if (element.tagName === "TEXTAREA") value += 1000000;
                        if (element.getAttribute("name") === "search") value += 500000;
                        if (/DeepSeek|发送|消息|message|send/i.test(placeholder)) value += 500000;
                        if (/chat|composer|input|textarea|editor|prose/i.test(cls + " " + id + " " + testId)) {
                            value += 100000;
                        }
                        if (element.closest("form")) value += 75000;
                        if (element.closest("main")) value += 50000;
                        value += rect.y;
                        return value;
                    }

                    for (const selector of selectors) {
                        document.querySelectorAll(selector).forEach((element) => {
                            const editable = resolveEditable(element);
                            if (!editable || seen.has(editable) || !isVisible(editable)) return;
                            seen.add(editable);
                            candidates.push(editable);
                        });
                    }
                    candidates.sort((a, b) => score(b) - score(a));
                    const target = candidates[0] || null;
                    if (!target) return { ok: false, reason: "no_visible_editable" };

                    const ok = writeEditable(target);
                    const text = readEditableText(target);
                    const normalized = normalizedText(text);
                    return {
                        ok: ok || normalized.includes(marker),
                        tag: target.tagName,
                        length: text.length,
                        placeholder: target.getAttribute("placeholder") || target.getAttribute("data-placeholder") || "",
                        className: String(target.className || "")
                    };
                }
                """,
                {"value": prompt_text, "marker": marker},
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return False
        return bool(isinstance(result, dict) and result.get("ok"))

    async def _editor_contains_prompt(self, page: object, prompt_text: str) -> bool:
        marker = self._prompt_marker(prompt_text)
        try:
            result = await page.evaluate(
                """
                (marker) => {
                    const selectors = [
                        "textarea",
                        "input:not([type='hidden'])",
                        "[contenteditable]",
                        "[role='textbox']"
                    ];
                    const normalizedMarker = String(marker || "");
                    if (!normalizedMarker) return false;
                    const normalizedText = (text) => String(text || "").replace(/\\s+/g, "");
                    const isVisible = (element) => {
                        if (!(element instanceof HTMLElement)) return false;
                        const style = window.getComputedStyle(element);
                        const rect = element.getBoundingClientRect();
                        const parentRect = element.parentElement
                            ? element.parentElement.getBoundingClientRect()
                            : { width: 0, height: 0 };
                        return style.display !== "none"
                            && style.visibility !== "hidden"
                            && Math.max(rect.width, parentRect.width) >= 80
                            && Math.max(rect.height, parentRect.height) >= 12;
                    };
                    for (const element of document.querySelectorAll(selectors.join(","))) {
                        if (!isVisible(element)) continue;
                        const text = element instanceof HTMLTextAreaElement || element instanceof HTMLInputElement
                            ? element.value || ""
                            : element.innerText || element.textContent || "";
                        if (normalizedText(text).includes(normalizedMarker)) return true;
                    }
                    return false;
                }
                """,
                marker,
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return False
        if isinstance(result, dict):
            return bool(result.get("ok"))
        return bool(result)

    async def _is_prompt_candidate(self, candidate: object) -> bool:
        if not await candidate.is_visible(timeout=500):
            return False
        box = await candidate.bounding_box()
        if not box:
            return False
        return float(box.get("width", 0)) >= 160 and float(box.get("height", 0)) >= 18

    async def _try_fill_prompt_candidate(self, page: object, candidate: object, prompt_text: str) -> bool:
        await candidate.click(timeout=1000)
        if await self._set_candidate_value(candidate, prompt_text):
            return True

        if len(prompt_text) > MAX_PLAYWRIGHT_FILL_CHARS:
            return False

        try:
            await candidate.fill(prompt_text, timeout=2500)
        except Exception as exc:
            raise_if_browser_closed(exc)
        if await self._candidate_contains_prompt(candidate, prompt_text):
            return True

        if len(prompt_text) > MAX_KEYBOARD_INSERT_CHARS:
            return False

        await candidate.click(timeout=1000)
        await page.keyboard.press("Control+A")
        await page.keyboard.insert_text(prompt_text)
        if await self._candidate_contains_prompt(candidate, prompt_text):
            return True

        return await self._set_candidate_value(candidate, prompt_text)

    async def _set_candidate_value(self, candidate: object, prompt_text: str) -> bool:
        try:
            await candidate.evaluate(
                """
                (element, value) => {
                    const target = element.matches("textarea,input,[contenteditable],[role='textbox']")
                        ? element
                        : element.querySelector("textarea,input,[contenteditable],[role='textbox']");
                    if (!target) return;
                    target.focus();
                    if (target instanceof HTMLTextAreaElement || target instanceof HTMLInputElement) {
                        const prototype = target instanceof HTMLTextAreaElement
                            ? HTMLTextAreaElement.prototype
                            : HTMLInputElement.prototype;
                        const descriptor = Object.getOwnPropertyDescriptor(prototype, "value");
                        if (descriptor && descriptor.set) {
                            descriptor.set.call(target, value);
                        } else {
                            target.value = value;
                        }
                        target.dispatchEvent(new Event("beforeinput", { bubbles: true, cancelable: true, composed: true }));
                        target.dispatchEvent(new Event("input", { bubbles: true, composed: true }));
                        target.dispatchEvent(new Event("change", { bubbles: true, composed: true }));
                        if (typeof target.setSelectionRange === "function") {
                            target.setSelectionRange(value.length, value.length);
                        }
                        return;
                    }
                    if (target.isContentEditable || target.getAttribute("role") === "textbox") {
                        try {
                            const selection = window.getSelection();
                            const range = document.createRange();
                            range.selectNodeContents(target);
                            selection.removeAllRanges();
                            selection.addRange(range);
                            document.execCommand("insertText", false, value);
                        } catch (_error) {
                            target.innerText = value;
                        }
                        if (!(target.innerText || target.textContent || "").replace(/\\s+/g, "")) {
                            target.innerText = value;
                        }
                        target.dispatchEvent(new InputEvent("beforeinput", {
                            bubbles: true,
                            cancelable: true,
                            composed: true,
                            inputType: "insertText",
                            data: value
                        }));
                        target.dispatchEvent(new InputEvent("input", {
                            bubbles: true,
                            cancelable: true,
                            composed: true,
                            inputType: "insertText",
                            data: value
                        }));
                    }
                }
                """,
                prompt_text,
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return False
        return await self._candidate_contains_prompt(candidate, prompt_text)

    async def _candidate_contains_prompt(self, candidate: object, prompt_text: str) -> bool:
        try:
            value = await candidate.evaluate(
                """
                (element) => {
                    const target = element.matches("textarea,input,[contenteditable],[role='textbox']")
                        ? element
                        : element.querySelector("textarea,input,[contenteditable],[role='textbox']");
                    const node = target || element;
                    if (node instanceof HTMLTextAreaElement || node instanceof HTMLInputElement) {
                        return node.value || "";
                    }
                    return (node.innerText || node.textContent || "");
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return False
        return self._contains_prompt_marker(str(value), prompt_text)

    @staticmethod
    def _contains_prompt_marker(candidate_text: str, prompt_text: str) -> bool:
        marker = DeepSeekWebEngine._prompt_marker(prompt_text)
        normalized_candidate = re.sub(r"\s+", "", candidate_text)
        return bool(marker and marker in normalized_candidate)

    @staticmethod
    def _prompt_marker(prompt_text: str) -> str:
        normalized_prompt = re.sub(r"\s+", "", prompt_text)
        return normalized_prompt[: min(len(normalized_prompt), 32)]

    async def _send_prompt(self, page: object) -> None:
        ensure_page_open(page)
        selectors = [
            "button[type='submit']",
            "button:has-text('发送')",
            "button:has-text('Send')",
            "button[aria-label*='发送']",
            "button[title*='发送']",
            "button[aria-label*='Send']",
            "button[title*='Send']",
            "[aria-label*='发送']",
            "[aria-label*='Send']",
            "[role='button'][aria-label*='发送']",
            "[role='button'][aria-label*='Send']",
            "[data-testid*='send']",
        ]
        for selector in selectors:
            locator = page.locator(selector).last
            try:
                if await locator.count() == 0:
                    continue
                if await locator.is_visible(timeout=500) and await locator.is_enabled(timeout=500):
                    await locator.click(timeout=3000)
                    return
            except Exception as exc:
                raise_if_browser_closed(exc)
                continue
        try:
            await page.keyboard.press("Enter")
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise

    async def _capture_until_stable(
        self,
        page: object,
        on_capture: CaptureCallback,
        detector: ContinueGenerationDetector,
        should_stop: StopCallback | None = None,
        is_capture_complete: Callable[[str], bool] | None = None,
        baseline_text: str = "",
    ) -> WebCaptureResult:
        last_text = ""
        last_change = time.monotonic()
        deadline = time.monotonic() + self.response_timeout_seconds
        quiet_continue_check_started_at: float | None = None
        truncated_state_started_at: float | None = None
        stop_requested = should_stop or (lambda: False)
        while time.monotonic() < deadline:
            ensure_page_open(page)
            if stop_requested():
                return await self._stop_generation_and_collect(page, on_capture, last_text)
            try:
                current = await self._extract_visible_text(page)
            except Exception as exc:
                raise_if_browser_closed(exc)
                current = ""
            if current and self._same_capture_text(current, baseline_text):
                generation_state = await self._generation_state(page)
                if generation_state == "busy_retry":
                    deadline = time.monotonic() + self.response_timeout_seconds
                    if await detector.maybe_click_busy_retry(
                        page,
                        last_text or current or baseline_text,
                    ):
                        last_change = time.monotonic()
                    await asyncio.sleep(CAPTURE_POLL_INTERVAL_SECONDS)
                    continue
                await asyncio.sleep(CAPTURE_POLL_INTERVAL_SECONDS)
                continue
            if not current:
                generation_state = await self._generation_state(page)
                if generation_state == "busy_retry":
                    deadline = time.monotonic() + self.response_timeout_seconds
                    if await detector.maybe_click_busy_retry(
                        page,
                        last_text or baseline_text,
                    ):
                        last_change = time.monotonic()
                    await asyncio.sleep(CAPTURE_POLL_INTERVAL_SECONDS)
                    continue
            if current and current != last_text:
                last_text = current
                last_change = time.monotonic()
                quiet_continue_check_started_at = None
                on_capture(current, "snapshot_capture")
                if is_capture_complete is not None and is_capture_complete(current):
                    on_capture(current, "target_complete_capture")
                    return WebCaptureResult(current)
            if last_text:
                now = time.monotonic()
                quiet_seconds = time.monotonic() - last_change
                generation_state = await self._generation_state(page)
                truncation_check_seconds = max(
                    self.stable_seconds,
                    detector.truncation_check_delay_seconds,
                )
                if generation_state == "generating":
                    quiet_continue_check_started_at = None
                    truncated_state_started_at = None
                if generation_state == "busy_retry":
                    quiet_continue_check_started_at = None
                    truncated_state_started_at = None
                    deadline = time.monotonic() + self.response_timeout_seconds
                    if await detector.maybe_click_busy_retry(page, last_text):
                        after_click_text = await self._extract_visible_text(page)
                        if after_click_text and after_click_text != last_text:
                            last_text = after_click_text
                            on_capture(after_click_text, "after_continue_click")
                        last_change = time.monotonic()
                    await asyncio.sleep(CAPTURE_POLL_INTERVAL_SECONDS)
                    continue
                if generation_state == "truncated":
                    if truncated_state_started_at is None:
                        truncated_state_started_at = now
                    if quiet_continue_check_started_at is None:
                        quiet_continue_check_started_at = now
                    if (
                        now - truncated_state_started_at
                        >= detector.truncation_check_delay_seconds
                        and await detector.maybe_click(page, last_text)
                    ):
                        after_click_text = await self._extract_visible_text(page)
                        if after_click_text:
                            last_text = after_click_text
                            on_capture(after_click_text, "after_continue_click")
                        last_change = time.monotonic()
                        quiet_continue_check_started_at = None
                        truncated_state_started_at = None
                        deadline = time.monotonic() + self.response_timeout_seconds
                        continue
                else:
                    truncated_state_started_at = None
                if (
                    generation_state in {"idle", "truncated"}
                    and quiet_seconds >= truncation_check_seconds
                ):
                    if quiet_continue_check_started_at is None:
                        quiet_continue_check_started_at = now
                    if (
                        generation_state == "truncated"
                        and await detector.maybe_click(page, last_text)
                    ):
                        after_click_text = await self._extract_visible_text(page)
                        if after_click_text:
                            last_text = after_click_text
                            on_capture(after_click_text, "after_continue_click")
                        last_change = time.monotonic()
                        quiet_continue_check_started_at = None
                        deadline = time.monotonic() + self.response_timeout_seconds
                        continue
                continue_grace_elapsed = (
                    not detector.config.auto_continue_enabled
                    or (
                        quiet_continue_check_started_at is not None
                        and now - quiet_continue_check_started_at
                        >= CONTINUE_BUTTON_APPEARANCE_GRACE_SECONDS
                    )
                )
                if (
                    generation_state == "truncated"
                    and quiet_seconds >= self.stable_seconds
                    and continue_grace_elapsed
                ):
                    break
                if (
                    generation_state == "idle"
                    and quiet_seconds >= self.stable_seconds
                    and continue_grace_elapsed
                ):
                    break
                if (
                    generation_state == "unknown"
                    and quiet_seconds >= self.unknown_stable_seconds
                ):
                    break
            await asyncio.sleep(CAPTURE_POLL_INTERVAL_SECONDS)
        return WebCaptureResult(last_text)

    @staticmethod
    def _same_capture_text(left: str, right: str) -> bool:
        if not left.strip() or not right.strip():
            return False
        return re.sub(r"\s+", "", left) == re.sub(r"\s+", "", right)

    async def _stop_generation_and_collect(
        self,
        page: object,
        on_capture: CaptureCallback,
        last_text: str,
    ) -> WebCaptureResult:
        await self._click_stop_generation(page)
        await asyncio.sleep(0.4)
        try:
            current = await self._extract_visible_text(page)
        except Exception as exc:
            raise_if_browser_closed(exc)
            current = ""
        if current and current != last_text:
            last_text = current
            on_capture(current, "stop_requested_capture")
        return WebCaptureResult(last_text, stopped_by_user=True)

    async def _click_stop_generation(self, page: object) -> bool:
        stop_pattern = re.compile(
            r"^\s*(停止生成|停止回答|停止|Stop generating|Stop responding|Stop)\s*$",
            re.IGNORECASE,
        )
        locators = [
            page.get_by_role("button", name=stop_pattern),
            page.locator("button").filter(has_text=stop_pattern),
            page.locator("[role='button']").filter(has_text=stop_pattern),
            page.locator(
                "button[aria-label*='停止'], button[title*='停止'], "
                "[role='button'][aria-label*='停止'], [role='button'][title*='停止'], "
                "button[aria-label*='Stop'], button[title*='Stop'], "
                "[role='button'][aria-label*='Stop'], [role='button'][title*='Stop']"
            ),
        ]
        for locator in locators:
            try:
                count = min(await locator.count(), 12)
            except Exception as exc:
                raise_if_browser_closed(exc)
                continue
            for index in range(count):
                candidate = locator.nth(index)
                try:
                    if not await candidate.is_visible(timeout=200):
                        continue
                    if not await candidate.is_enabled(timeout=200):
                        continue
                    label = await self._control_label(candidate)
                    if not stop_pattern.fullmatch(label):
                        continue
                    if await self._click_control(candidate):
                        return True
                except Exception as exc:
                    raise_if_browser_closed(exc)
                    continue
        return False

    async def _control_label(self, candidate: object) -> str:
        try:
            label = await candidate.evaluate(
                """
                (element) => {
                    const control = element.closest("button,[role='button']") || element;
                    const parts = [
                        control.innerText || control.textContent || "",
                        control.getAttribute("aria-label") || "",
                        control.getAttribute("title") || "",
                        element.innerText || element.textContent || "",
                        element.getAttribute("aria-label") || "",
                        element.getAttribute("title") || ""
                    ].map((part) => String(part).trim()).filter(Boolean);
                    const unique = [];
                    for (const part of parts) {
                        if (!unique.includes(part)) unique.push(part);
                    }
                    return unique.join(" ");
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise
        return re.sub(r"\s+", " ", str(label)).strip()

    async def _click_control(self, candidate: object) -> bool:
        try:
            await candidate.click(timeout=1200)
            return True
        except Exception as exc:
            raise_if_browser_closed(exc)

        try:
            clicked = await candidate.evaluate(
                """
                (element) => {
                    const control = element.closest("button,[role='button']") || element;
                    if (!(control instanceof HTMLElement)) return false;
                    if (control.disabled) return false;
                    if (control.getAttribute("aria-disabled") === "true") return false;
                    if (control.getAttribute("disabled") !== null) return false;
                    control.click();
                    return true;
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return False
        return bool(clicked)

    async def _generation_state(self, page: object) -> str:
        ensure_page_open(page)
        try:
            state = await page.evaluate(
                """
                () => {
                    const stopPattern = /(停止生成|停止回答|停止|Stop generating|Stop responding|Stop)/i;
                    const sendPattern = /^(发送|Send)$/i;
                    const continuePattern = /^\\s*(继续生成|继续|Continue generating|Continue)\\s*$/i;
                    const busyPattern = /(服务器繁忙|请稍后再试|Server\\s+busy|server\\s+is\\s+busy|try\\s+again\\s+later)/i;
                    const unsafePattern = /(登录|注册|验证|充值|订阅|删除|清空)/;

                    function isVisible(element) {
                        if (!(element instanceof HTMLElement)) return false;
                        const style = window.getComputedStyle(element);
                        const rect = element.getBoundingClientRect();
                        return style.display !== "none"
                            && style.visibility !== "hidden"
                            && rect.width > 0
                            && rect.height > 0;
                    }

                    function isDisabled(element) {
                        return element.disabled
                            || element.getAttribute("aria-disabled") === "true"
                            || element.getAttribute("disabled") !== null;
                    }

                    function labelFor(element) {
                        return [
                            element.innerText || element.textContent || "",
                            element.getAttribute("aria-label") || "",
                            element.getAttribute("title") || ""
                        ].map((part) => String(part).trim()).filter(Boolean).join(" ");
                    }

                    function isContinueLabel(label) {
                        const normalized = String(label || "").replace(/\\s+/g, " ").trim();
                        if (continuePattern.test(normalized)) return true;
                        const compact = normalized.replace(/[\\s:：,，.。!！?？·•|\\-_/]+/g, "").toLowerCase();
                        return compact === "继续生成"
                            || compact === "继续"
                            || compact === "continuegenerating"
                            || compact === "continue";
                    }

                    function isSafeContext(control) {
                        const parent = control.parentElement;
                        const grandParent = parent ? parent.parentElement : null;
                        const nearText = [
                            control.innerText || control.textContent || "",
                            parent ? (parent.innerText || parent.textContent || "") : "",
                            grandParent ? (grandParent.innerText || grandParent.textContent || "") : ""
                        ].join(" ").slice(0, 500);
                        return !unsafePattern.test(nearText);
                    }

                    const root = document.querySelector("main") || document.body;
                    const rootText = root ? (root.innerText || root.textContent || "") : "";

                    function clickableAncestor(node) {
                        let current = node;
                        let depth = 0;
                        while (current && current instanceof HTMLElement && depth < 6) {
                            const role = (current.getAttribute("role") || "").toLowerCase();
                            const tabIndex = current.getAttribute("tabindex");
                            const cursor = window.getComputedStyle(current).cursor;
                            const semanticLabel = [
                                current.getAttribute("aria-label") || "",
                                current.getAttribute("title") || ""
                            ].join(" ");
                            if (
                                current.tagName === "BUTTON"
                                || role === "button"
                                || current.tagName === "A"
                                || current.hasAttribute("onclick")
                                || tabIndex !== null
                                || cursor === "pointer"
                                || /(停止|Stop|继续|Continue|发送|Send)/i.test(semanticLabel)
                            ) {
                                return current;
                            }
                            current = current.parentElement;
                            depth += 1;
                        }
                        return null;
                    }

                    function collectControls() {
                        const elements = Array.from(root.querySelectorAll(
                            "button,[role='button'],a,[onclick],[tabindex],[aria-label],[title],div,span"
                        ));
                        const controls = [];
                        const seen = new Set();
                        for (const element of elements) {
                            const roughText = [
                                element.innerText || element.textContent || "",
                                element.getAttribute("aria-label") || "",
                                element.getAttribute("title") || ""
                            ].join(" ");
                            if (!/(停止|Stop|继续|Continue|发送|Send)/i.test(roughText)) continue;
                            if (!isVisible(element)) continue;
                            const control = clickableAncestor(element);
                            if (!control || seen.has(control) || !isVisible(control)) continue;
                            seen.add(control);
                            controls.push(control);
                        }
                        return controls;
                    }

                    const controls = collectControls();

                    for (const control of controls) {
                        const label = labelFor(control);
                        if (stopPattern.test(label) && !isDisabled(control)) {
                            return "generating";
                        }
                    }

                    if (busyPattern.test(rootText)) {
                        for (const control of controls) {
                            const label = labelFor(control);
                            if (!isDisabled(control) && isContinueLabel(label) && isSafeContext(control)) {
                                return "busy_retry";
                            }
                        }
                    }

                    for (const control of controls) {
                        const label = labelFor(control);
                        if (!isDisabled(control) && isContinueLabel(label) && isSafeContext(control)) {
                            return "truncated";
                        }
                    }

                    for (const control of controls) {
                        const label = labelFor(control).replace(/\\s+/g, " ").trim();
                        if (!isDisabled(control) && sendPattern.test(label)) {
                            return "idle";
                        }
                    }

                    const submit = document.querySelector("main button[type='submit'], button[type='submit']");
                    if (submit && isVisible(submit) && !isDisabled(submit)) {
                        return "idle";
                    }

                    return "unknown";
                }
                """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            return "unknown"
        if state in {"generating", "idle", "truncated", "busy_retry", "unknown"}:
            return str(state)
        return "unknown"

    async def _extract_visible_text(self, page: object) -> str:
        ensure_page_open(page)
        try:
            text = await page.evaluate(
                """
            () => {
                if (window.__dstCollectCandidateText) {
                    return window.__dstCollectCandidateText();
                }
                const root = document.querySelector("main") || document.body;
                return (root && root.innerText ? root.innerText : "").trim();
            }
            """
            )
        except Exception as exc:
            raise_if_browser_closed(exc)
            raise
        return text if isinstance(text, str) else ""

    @staticmethod
    def _prompt_selectors() -> list[str]:
        return [
            "textarea[placeholder*='DeepSeek']",
            "textarea[placeholder*='发送']",
            "textarea[placeholder*='Send']",
            "textarea[placeholder*='消息']",
            "main form textarea",
            "main textarea",
            "[contenteditable='true'][data-placeholder*='DeepSeek']",
            "[contenteditable='true'][data-placeholder*='发送']",
            "[contenteditable='true'][data-placeholder*='消息']",
            "[contenteditable][data-placeholder*='DeepSeek']",
            "[contenteditable][data-placeholder*='发送']",
            "[contenteditable][data-placeholder*='消息']",
            "[contenteditable][aria-label*='消息']",
            "[role='textbox'][aria-label*='消息']",
            "[role='textbox'][data-placeholder*='消息']",
            "[role='textbox'][aria-label*='message']",
            "[data-testid*='chat-input'] [contenteditable='true']",
            "[data-testid*='chat-input'] [contenteditable]",
            "[class*='chat-input'] [contenteditable='true']",
            "[class*='chat-input'] [contenteditable]",
            "[class*='composer'] [contenteditable='true']",
            "[class*='composer'] [contenteditable]",
            "[contenteditable='plaintext-only']",
            "[contenteditable]",
            "textarea",
            "[contenteditable='true']",
            "[role='textbox']",
            "div[contenteditable='true']",
        ]
