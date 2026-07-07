from __future__ import annotations

import asyncio

from src.config.settings import Settings
from src.engines.deepseek_web import DeepSeekWebEngine


async def _extract_from_fake_chat(tmp_path, include_answer: bool) -> str:
    from playwright.async_api import async_playwright

    prompt_text = "请把下面 SRT 字幕翻译成简体中文，只输出 srt 格式。"
    answer_html = '<div class="markdown">{"1":"你好"}</div>' if include_answer else ""
    html = f"""
    <main>
      <div class="message">{prompt_text}</div>
      {answer_html}
    </main>
    """
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    engine = DeepSeekWebEngine(settings)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html)
        await engine._install_capture_observer(page, lambda _text, _event_type: None)
        await engine._set_prompt_capture_filter(page, prompt_text)
        await page.evaluate("window.__dstCaptureEnabled = true")
        text = await engine._extract_visible_text(page)
        await browser.close()
        return text


def test_capture_filter_ignores_user_prompt_and_keeps_assistant_answer(tmp_path) -> None:
    text = asyncio.run(_extract_from_fake_chat(tmp_path, include_answer=True))

    assert text == '{"1":"你好"}'


def test_capture_filter_returns_empty_when_only_user_prompt_exists(tmp_path) -> None:
    text = asyncio.run(_extract_from_fake_chat(tmp_path, include_answer=False))

    assert text == ""


async def _extract_from_streaming_srt_chunks(tmp_path) -> str:
    from playwright.async_api import async_playwright

    prompt_text = "请把下面 SRT 字幕翻译成简体中文，只输出 srt 格式。"
    html = f"""
    <main>
      <div class="message">{prompt_text}</div>
      <article>
        <div class="markdown">
1
00:00:01,000 --> 00:00:02,000
你好
        </div>
        <pre>
1109
00:46:55,366 --> 00:46:56,166
一直

1110
00:46:56,266 --> 00:46:57,332
硬着 嗯
        </pre>
      </article>
    </main>
    """
    settings = Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )
    engine = DeepSeekWebEngine(settings)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.set_content(html)
        await engine._install_capture_observer(page, lambda _text, _event_type: None)
        await engine._set_prompt_capture_filter(page, prompt_text)
        await page.evaluate("window.__dstCaptureEnabled = true")
        text = await engine._extract_visible_text(page)
        await browser.close()
        return text


def test_capture_filter_keeps_newer_srt_chunks_for_sync(tmp_path) -> None:
    text = asyncio.run(_extract_from_streaming_srt_chunks(tmp_path))

    assert "1109\n00:46:55,366 --> 00:46:56,166\n一直" in text
    assert "请把下面 SRT 字幕翻译成简体中文" not in text
