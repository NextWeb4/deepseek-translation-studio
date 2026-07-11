# Development Guide

This guide collects the commands and project boundaries that contributors need before changing DeepSeek Translation Studio.

## Environment

Use Python 3.12 or newer on Windows.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Install the Chromium browser used by DeepSeek Web mode:

```powershell
python -m playwright install chromium
```

The project also provides an installer helper:

```powershell
python scripts\install_playwright.py
```

## Run Locally

Start the full translation studio:

```powershell
python main.py
```

Start the standalone conversation capture edition:

```powershell
python conversation_main.py
```

Web mode opens `https://chat.deepseek.com/` by default and reuses a persistent Playwright browser profile. Sign in manually the first time the browser opens.

## Test

Run the unit test suite with:

```powershell
pytest
```

Run the full suite after changing prompt assembly, SQLite repositories, Web capture behavior, export logic, SRT continuation, or browser profile switching.

## Build

Build the full Windows app:

```powershell
python scripts\build_exe.py
```

Build the standalone conversation capture app:

```powershell
python scripts\build_conversation_exe.py
```

The packaged Web mode must include Playwright driver files and the bundled Chromium browser under the generated `_internal` directory. Do not copy only the `.exe` out of the distribution folder.

## Runtime Data

The full app stores runtime data under:

```text
%LOCALAPPDATA%\DeepSeekTranslationStudio
```

The standalone conversation capture app stores runtime data under:

```text
%LOCALAPPDATA%\DeepSeekConversationCapture
```

For portable testing, override the data folders with `DST_APP_DATA_DIR` or `DCC_APP_DATA_DIR`.

## Module Boundaries

- Keep PySide6 UI code in `src/ui/`.
- Keep task orchestration and history writes in `src/services/`.
- Keep DeepSeek Web/API integrations in `src/engines/`.
- Keep SQLite access in `src/database/`.
- Keep prompt defaults in `src/resources/default_prompts.json`.

Do not put SQL, Playwright page manipulation, API calls, or large file export work directly into the UI thread.

## Security Notes

- Do not log API keys, cookies, authorization headers, or browser session data.
- Do not automate login, registration, captcha, payment, subscription, deletion, or account-reset controls.
- Do not read hidden DeepSeek API responses; Web mode should only capture visible page text.
- Keep browser profile moves inside the configured app data directory.

