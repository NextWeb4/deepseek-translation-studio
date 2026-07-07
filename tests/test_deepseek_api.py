from __future__ import annotations

import asyncio
import json
from pathlib import Path

from src.config.settings import Settings
from src.engines.deepseek_api import DeepSeekApiEngine


class _FakeResponse:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        app_data_dir=tmp_path,
        database_path=tmp_path / "studio.sqlite3",
        browser_profile_dir=tmp_path / "browser",
        log_dir=tmp_path / "logs",
        deepseek_api_key="from-settings",
        deepseek_api_base="https://api.deepseek.com",
        deepseek_model="deepseek-chat",
        deepseek_web_url="https://chat.deepseek.com/",
    )


def test_list_models_uses_models_endpoint_and_returns_ids(tmp_path, monkeypatch) -> None:
    requests = []

    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return _FakeResponse(
            {
                "data": [
                    {"id": "deepseek-reasoner"},
                    {"id": "deepseek-chat"},
                    {"id": ""},
                ]
            }
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    models = asyncio.run(
        DeepSeekApiEngine(_settings(tmp_path)).list_models(
            api_key="secret",
            api_base_url="https://example.test/v1/",
        )
    )

    assert models == ["deepseek-chat", "deepseek-reasoner"]
    request, timeout = requests[0]
    assert request.full_url == "https://example.test/v1/models"
    assert request.get_method() == "GET"
    assert request.headers["Authorization"] == "Bearer secret"
    assert timeout == 30


def test_test_connection_reports_model_count(tmp_path, monkeypatch) -> None:
    def fake_urlopen(_request, *args, **kwargs):
        return _FakeResponse({"data": [{"id": "deepseek-chat"}]})

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    message = asyncio.run(DeepSeekApiEngine(_settings(tmp_path)).test_connection())

    assert message == "API 连接成功，已获取 1 个模型：deepseek-chat"
