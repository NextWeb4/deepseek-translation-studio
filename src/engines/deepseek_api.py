from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from typing import Callable

from src.config.settings import Settings
from src.engines.base import TranslationEngine

LogCallback = Callable[[str], None]


class DeepSeekApiEngine(TranslationEngine):
    name = "api"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def translate(
        self,
        prompt_text: str,
        on_log: LogCallback | None = None,
        api_key: str = "",
        api_base_url: str = "",
        model: str = "",
    ) -> str:
        log = on_log or (lambda _message: None)
        effective_api_key = api_key.strip() or self.settings.deepseek_api_key
        effective_base_url = api_base_url.strip() or self.settings.deepseek_api_base
        effective_model = model.strip() or self.settings.deepseek_model
        if not effective_api_key:
            raise RuntimeError(
                "未填写 DeepSeek API Key。请在左侧 API 设置中填写后再使用 API 模式。"
            )
        return await asyncio.to_thread(
            self._request_chat_completion,
            prompt_text,
            log,
            effective_api_key,
            effective_base_url,
            effective_model,
        )

    async def list_models(
        self,
        api_key: str = "",
        api_base_url: str = "",
    ) -> list[str]:
        effective_api_key = api_key.strip() or self.settings.deepseek_api_key
        effective_base_url = api_base_url.strip() or self.settings.deepseek_api_base
        if not effective_api_key:
            raise RuntimeError("未填写 DeepSeek API Key，无法获取模型列表。")
        return await asyncio.to_thread(
            self._request_models,
            effective_api_key,
            effective_base_url,
        )

    async def test_connection(
        self,
        api_key: str = "",
        api_base_url: str = "",
    ) -> str:
        models = await self.list_models(api_key=api_key, api_base_url=api_base_url)
        if models:
            preview = "、".join(models[:3])
            suffix = "..." if len(models) > 3 else ""
            return f"API 连接成功，已获取 {len(models)} 个模型：{preview}{suffix}"
        return "API 连接成功，但未返回可用模型。"

    def _request_chat_completion(
        self,
        prompt_text: str,
        log: LogCallback,
        api_key: str,
        api_base_url: str,
        model: str,
    ) -> str:
        base_url = api_base_url.rstrip("/")
        url = f"{base_url}/chat/completions"
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a professional Chinese-English translation assistant.",
                },
                {"role": "user", "content": prompt_text},
            ],
            "stream": False,
        }
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
        )
        log(f"正在请求 DeepSeek API: {base_url}")
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"DeepSeek API HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"DeepSeek API 网络错误: {exc.reason}") from exc

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("DeepSeek API 返回中没有 choices。")
        message = choices[0].get("message") or {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("DeepSeek API 返回内容为空。")
        return content.strip()

    def _request_models(self, api_key: str, api_base_url: str) -> list[str]:
        base_url = api_base_url.rstrip("/")
        url = f"{base_url}/models"
        request = urllib.request.Request(
            url,
            method="GET",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"DeepSeek API HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"DeepSeek API 网络错误: {exc.reason}") from exc

        models = data.get("data")
        if not isinstance(models, list):
            raise RuntimeError("DeepSeek API 模型列表格式不正确。")
        model_ids = sorted(
            str(item.get("id")).strip()
            for item in models
            if isinstance(item, dict) and str(item.get("id", "")).strip()
        )
        return model_ids
