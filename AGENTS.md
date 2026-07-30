# AGENTS.md

## 1. Project structure

- `main.py` starts the full studio; `conversation_main.py` starts the stripped capture app; both assemble services in `src/app.py`.
- `src/ui/` owns PySide6 presentation, `src/services/` owns task orchestration, `src/engines/` owns DeepSeek API/Web access, and `src/database/` owns SQLite schema and repositories.
- `src/models/` defines task semantics; `src/config/` defines settings; `src/resources/default_prompts.json` contains seed templates.
- Tests live in `tests/`; browser install, packaging, and release logic live in `scripts/`.

## 2. Run commands

- Install dependencies from `requirements.txt`, then install Chromium with `python -m playwright install chromium`.
- Run the full app with `python main.py`; run the stripped edition with `python conversation_main.py`.
- Use `DEEPSEEK_API_KEY`, `DEEPSEEK_API_BASE`, and `DEEPSEEK_MODEL` only for API defaults. Use `DST_APP_DATA_DIR` and `DCC_APP_DATA_DIR` for separate runtime roots.
- Web mode may access the configured DeepSeek Web URL; do not introduce any other implicit runtime service.

## 3. Test commands

- Run the test suite with `pytest`.
- GUI smoke: `python main.py --smoke-test` and `python conversation_main.py --smoke-test`.
- Browser smoke: `python main.py --playwright-smoke-test`.
- Changes to SRT parsing/merging, Web capture, profile rotation, prompt/history repositories, exports, API requests, or task-mode switching require focused regression tests.

## 4. Build commands

- Build the full app with `python scripts\build_exe.py`; build the stripped app with `python scripts\build_conversation_exe.py`.
- Publish release assets with `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\publish_github_release.ps1`.
- Verify each app folder, its MSI, portable ZIP, portable data-variable launcher, executable smoke mode, Playwright smoke mode, and bundled `chromium-*` runtime.
- Do not package `chromium_headless_shell-*`; do not copy only the EXE; do not commit `build/`, `dist/`, or `.build_tools/`.

## 5. Code style
- The root `LICENSE` is a rights and provenance notice, not an open-source license. Preserve its no-grant language, third-party carve-out, rights holder, and exact contact address; do not replace it with an SPDX license without explicit authorization.
- Keep the opening centered language badge row byte-for-byte identical across `README.md`, `README.zh-CN.md`, and `README.ja.md`; preserve the Shields URLs and native labels `English`, `简体中文`, and `日本語`.
- Keep the three README documents in the same section order with matching commands, paths, versions, links, images, numeric facts, and code fences; translate prose and headings naturally.
- Keep type annotations on core classes and cross-module functions; use four-space Python indentation and clear user-facing errors.
- No lint/format command was found in the current repository; add and document one before claiming a lint/format gate.
- Prefer the standard library for new work. Any new dependency requires synchronized `requirements.txt`, `pyproject.toml`, README, license, packaging-size, network, and rollback notes.
- PyInstaller and WiX are build tools only; they must not enter service or engine runtime paths.

## 6. Module boundaries

- UI code emits signals and presents state; it must not execute SQL, Playwright actions, network requests, or large exports on the main thread.
- `translation_service.py` orchestrates tasks and history; `capture_service.py` owns error filtering/version selection; `subtitle_translation.py` owns SRT identity, cleanup, coverage, and merging.
- General capture is selected by explicit `TASK_MODE_GENERAL_CAPTURE`, not by inspecting whether input resembles SRT. It must bypass every SRT cleanup/continuation/export path.
- `conversation_window.py` may create only Web + general-capture requests and must not expose API, task-mode, SRT export, or subtitle-completion controls.
- Web capture reads visible DOM only. It must validate prompt insertion, exclude the user's own prompt, and never consume hidden network responses.
- Continuation clicks are permitted only for visible, enabled, context-safe controls after truncation; successful click counts must not advance on timeout or failed fallback clicks.
- SRT completion requires full identity/timecode coverage without gaps. Reject nontrivial source copies, incomplete timecodes, refusal/reasoning/footer text, and stale output from before the current prompt baseline.
- Continue a truncated tail in the current conversation first; large gaps start at the first missing region; a new page may translate missing fragments only after current-conversation limits and a fresh coverage calculation.
- Browser profile rotation may move profiles only inside `settings.app_data_dir`; it is prohibited while a task runs and must back up rather than delete the old profile.

## 7. Prohibited changes

- Never commit API keys, Authorization headers, cookies, `.env`, SQLite files, logs, browser profiles, private keys, or release binaries.
- Never automate login, registration, verification, payment, subscription, deletion, CAPTCHA bypass, access-control bypass, or hidden-data extraction.
- Never overwrite valid captured text with an error/refusal, treat an incomplete SRT as success, or copy untranslated source text to inflate coverage.
- Never use the clipboard as Web capture storage or block the PySide6 main thread with API, Playwright, or large-file work.
- Never mix `DST_APP_DATA_DIR` and `DCC_APP_DATA_DIR` in portable launchers or runtime defaults.

## 8. Completion criteria

- Both entry points start; the full app defaults to Web mode with API inputs hidden, and the stripped app exposes only general-capture controls.
- `pytest` passes, relevant GUI/browser smoke modes pass, and SQLite schema changes include old-database migration coverage.
- SRT work reports accurate `covered/total`, preserves timecodes, merges partial continuations, and warns on remaining gaps.
- Builds contain correct app identity, data launcher, resources, main Chromium runtime, MSI/portable structure, and no secrets or personal runtime data.
- The final report states dependency, license, network, packaging, architecture, and unresolved-risk changes.

## 9. Review criteria
- Confirm the three opening language badge rows are identical and render the labels inside SVG images rather than browser-translatable text.
- Compare all three README versions for matching facts, section order, commands, paths, links, images, numbers, and code fences.
- Review task-mode propagation, capture baselines, visible-input verification, selector safety, cancellation, stop cleanup, and UI-thread isolation.
- For SRT changes, cover sparse output, large internal gaps, wrong numbering with matching timecodes, repeated source copies, unchanged short symbols, incomplete timecodes, multiple answer blocks, refusal text, and footer removal.
- For performance, ensure one DOM collection per polling cycle and avoid rereading the full SQLite version history after every capture.
- For packaging, verify executable and Playwright smoke modes, portable launch variables, MSI extraction, bundled Chromium, path lengths, and author/version metadata.
- For API work, verify URL construction, `/models`-only testing, Authorization handling, redaction, and worker-thread execution.

## 10. Common risks

- DeepSeek DOM, labels, editors, and continuation controls can change without notice.
- Large prompts can appear inserted while the visible editor is still empty unless the native setter/event path is verified.
- General-capture input can accidentally enter SRT logic without explicit task-mode checks.
- Long SRT output can pause, repeat source text, skip internal blocks, or expose reasoning/footer text; length and highest number are insufficient completion checks.
- PySide6, Playwright Chromium, PyInstaller, and MSI packaging create large artifacts and license obligations.
- SQLite writes cross threads; repositories must keep short connection lifetimes.
- Author identity is inconsistent: `pyproject.toml` and release documentation use “HaoXiang Huang”, while `SECURITY.md` uses “HaoXiang Hwang”; release metadata must not be regenerated until the owner resolves the spelling.
