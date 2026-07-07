from __future__ import annotations

import asyncio

from src.config.settings import Settings
from src.engines.deepseek_web import DeepSeekWebEngine


class _FakeKeyboard:
    def __init__(self, page: "_FakePage") -> None:
        self.page = page
        self.inserted_text = ""

    async def press(self, key: str) -> None:
        if key == "Control+A" and self.page.focused is not None:
            self.page.focused.value = ""

    async def insert_text(self, text: str) -> None:
        self.inserted_text += text
        if self.page.focused is not None:
            self.page.focused.value += text


class _FakePage:
    def __init__(
        self,
        selector_map: dict[str, list["_FakeElement"]],
        *,
        dom_script_works: bool = False,
    ) -> None:
        self.selector_map = selector_map
        self.dom_script_works = dom_script_works
        self.keyboard = _FakeKeyboard(self)
        self.focused: _FakeElement | None = None

    def is_closed(self) -> bool:
        return False

    def locator(self, selector: str) -> "_FakeLocator":
        return _FakeLocator(self.selector_map.get(selector, []))

    def get_by_role(self, _role: str, **_kwargs: object) -> "_FakeLocator":
        return _FakeLocator(self.selector_map.get("role_button", []))

    def get_by_text(self, _text: str, **_kwargs: object) -> "_FakeLocator":
        return _FakeLocator(self.selector_map.get("text", []))

    async def evaluate(self, _script: str, _payload: object) -> dict[str, object]:
        if self.dom_script_works:
            return {"ok": True}
        return {"ok": False}


class _FakeLocator:
    def __init__(self, elements: list["_FakeElement"]) -> None:
        self.elements = elements

    def filter(self, **_kwargs: object) -> "_FakeLocator":
        return self

    async def count(self) -> int:
        return len(self.elements)

    def nth(self, index: int) -> "_FakeElement":
        return self.elements[index]


class _FakeElement:
    def __init__(
        self,
        page: _FakePage,
        *,
        visible: bool = True,
        width: float = 480,
        height: float = 80,
        fill_works: bool = True,
        state: str = "unknown",
    ) -> None:
        self.page = page
        self.visible = visible
        self.width = width
        self.height = height
        self.fill_works = fill_works
        self.state = state
        self.value = ""
        self.clicked = False
        self.fill_called = False

    async def is_visible(self, **_kwargs: object) -> bool:
        return self.visible

    async def bounding_box(self) -> dict[str, float]:
        return {"width": self.width, "height": self.height}

    async def click(self, **_kwargs: object) -> None:
        self.clicked = True
        self.page.focused = self

    async def fill(self, text: str, **_kwargs: object) -> None:
        self.fill_called = True
        if not self.fill_works:
            raise RuntimeError("fill is not supported")
        self.value = text

    async def evaluate(self, _script: str, *args: object) -> str:
        if args:
            self.value = str(args[0])
            return ""
        return self.value or self.state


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


def test_prompt_marker_ignores_whitespace() -> None:
    assert DeepSeekWebEngine._contains_prompt_marker(
        "你是 DeepSeek Translation Studio 的专家级中英翻译顾问。",
        "你是 DeepSeek Translation Studio 的专家级\n中英翻译顾问。",
    )


def test_fill_prompt_uses_keyboard_fallback_when_fill_fails(tmp_path) -> None:
    page = _FakePage({})
    editor = _FakeElement(page, fill_works=False)
    page.selector_map["textarea[placeholder*='DeepSeek']"] = [editor]
    logs: list[str] = []

    asyncio.run(_engine(tmp_path)._fill_prompt(page, "最终 Prompt 内容", logs.append))

    assert editor.clicked is True
    assert editor.value == "最终 Prompt 内容"
    assert logs[0].startswith("准备填入 Prompt，长度 ")
    assert logs[-1] == "Prompt 已填入网页输入框。"


def test_fill_prompt_uses_fast_dom_script_before_locator_fallback(tmp_path) -> None:
    page = _FakePage({}, dom_script_works=True)
    logs: list[str] = []

    asyncio.run(_engine(tmp_path)._fill_prompt(page, "最终 Prompt 内容", logs.append))

    assert logs[0].startswith("准备填入 Prompt，长度 ")
    assert logs[-1] == "Prompt 已填入网页输入框。"


def test_large_prompt_skips_slow_fill_and_keyboard_fallback(tmp_path) -> None:
    page = _FakePage({})
    editor = _FakeElement(page, fill_works=True)
    page.selector_map["textarea[placeholder*='DeepSeek']"] = [editor]
    logs: list[str] = []
    large_prompt = "最终 Prompt 内容" * 3000

    asyncio.run(_engine(tmp_path)._fill_prompt(page, large_prompt, logs.append))

    assert editor.value == large_prompt
    assert editor.fill_called is False
    assert page.keyboard.inserted_text == ""


def test_enable_deep_thinking_clicks_when_state_is_unknown(tmp_path) -> None:
    page = _FakePage({})
    button = _FakeElement(page, state="unknown")
    page.selector_map["role_button"] = [button]
    logs: list[str] = []

    asyncio.run(_engine(tmp_path)._enable_deep_thinking(page, logs.append))

    assert button.clicked is True
    assert logs == ["已开启 DeepSeek 网页深度思考模式。"]


def test_disable_deep_thinking_clicks_when_state_is_enabled(tmp_path) -> None:
    page = _FakePage({})
    button = _FakeElement(page, state="enabled")
    page.selector_map["role_button"] = [button]
    logs: list[str] = []

    asyncio.run(_engine(tmp_path)._disable_deep_thinking(page, logs.append))

    assert button.clicked is True
    assert logs == ["已关闭 DeepSeek 网页深度思考模式，避免输出思考过程。"]


def test_disable_deep_thinking_does_not_click_unknown_state(tmp_path) -> None:
    page = _FakePage({})
    button = _FakeElement(page, state="unknown")
    page.selector_map["role_button"] = [button]
    logs: list[str] = []

    asyncio.run(_engine(tmp_path)._disable_deep_thinking(page, logs.append))

    assert button.clicked is False
    assert logs == ["DeepSeek 网页深度思考模式当前未开启。"]


async def _disable_deep_thinking_with_active_child(tmp_path) -> tuple[bool, list[str]]:
    from playwright.async_api import async_playwright

    logs: list[str] = []
    html = """
    <main>
      <button onclick="window.__clickedDeepThinking = true">
        <span style="color: rgb(77, 107, 254)">深度思考</span>
      </button>
    </main>
    """
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html)
        await _engine(tmp_path)._disable_deep_thinking(page, logs.append)
        clicked = await page.evaluate("Boolean(window.__clickedDeepThinking)")
        await browser.close()
    return bool(clicked), logs


def test_disable_deep_thinking_detects_active_child_style(tmp_path) -> None:
    clicked, logs = asyncio.run(_disable_deep_thinking_with_active_child(tmp_path))

    assert clicked is True
    assert logs == ["已关闭 DeepSeek 网页深度思考模式，避免输出思考过程。"]
