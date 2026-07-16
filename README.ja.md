[English](README.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

# DeepSeek Translation Studio

DeepSeek API/Web 翻訳、長い SRT の継続翻訳、表示済み回答の取得、履歴、エクスポート、デスクトップ配布を扱う Windows 向け PySide6 ワークスペースです。

![最終コミット](https://img.shields.io/github/last-commit/NextWeb4/deepseek-translation-studio?style=flat-square)
![リポジトリサイズ](https://img.shields.io/github/repo-size/NextWeb4/deepseek-translation-studio?style=flat-square)
![GitHub Stars](https://img.shields.io/github/stars/NextWeb4/deepseek-translation-studio?style=flat-square)
![Python 3.12 以降](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)

![DeepSeek Translation Studio メインウィンドウ](docs/images/deepseek-translation-studio.png)

このリポジトリは、日常的な DeepSeek Web プロンプトと表示済み回答の取得に絞った独立版 **DeepSeek Conversation Capture** もビルドします。

![DeepSeek Conversation Capture 独立版ウィンドウ](docs/images/deepseek-conversation-capture.png)

## 2 つのデスクトップアプリ

### DeepSeek Translation Studio

- 原文エディター、Prompt template、編集可能な prefix/suffix、最終 Prompt preview、結果、履歴、ログ、dark mode を備えた PySide6 ワークスペースです。
- DeepSeek Web が既定で、Web と OpenAI-compatible API mode を切り替えられます。
- 翻訳/SRT 自動処理と一般会話キャプチャの task mode があります。
- Prompt template、履歴、Web capture version を SQLite に保存します。
- TXT、Markdown、SRT を出力します。SRT は翻訳本文だけを UTF-8 BOM 付きで保存します。
- API mode では `{API Base URL}/models` からモデル一覧取得と接続テストを行い、chat completion は消費しません。

### DeepSeek Conversation Capture

- `conversation_main.py` から起動し、`engine = web`、`task_mode = general_capture` に固定されます。
- Prompt 送信、表示済み Web 回答の取得、停止と整理、途切れた出力の自動継続、アカウント Profile 切り替え、履歴、TXT/Markdown 出力を残しています。
- API 設定、task mode 選択、SRT 出力、字幕補完 UI はありません。
- `%LOCALAPPDATA%\DeepSeekConversationCapture` を専用データディレクトリとして使い、フル版の状態と混在しません。

## 必要環境とセットアップ

- Windows デスクトップ環境
- Python 3.12 以降
- `requirements.txt` に記載された PySide6、Playwright、Loguru、pytest、PyInstaller
- Web mode 用の Playwright Chromium。インストール時にブラウザ Runtime をダウンロードします。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium
```

リポジトリの補助スクリプトも利用できます。

```powershell
python scripts\install_playwright.py
```

## 実行

```powershell
python main.py
python conversation_main.py
```

Web mode の初回利用時は、DeepSeek のページが開いたら手動でサインインしてください。自動ログイン、CAPTCHA、アクセス制御の回避は対象外です。

## Web mode

Web mode は Playwright persistent context を使用し、ページ DOM に実際に表示されたテキストだけを取得します。クリップボードや非表示 API 応答には依存しません。

- フル版の browser profile は `%LOCALAPPDATA%\DeepSeekTranslationStudio\browser_profile` に保存されます。
- 「Switch Web account」は現在の profile を `browser_profile_backups` に移して新しい profile を作ります。task 実行中は利用できません。
- 表示 mutation と snapshot は `web_capture_versions` に保存され、継続ボタンを実際にクリックできた場合だけ `history.continue_click_count` が増えます。
- 安全な出力途切れ状態でのみ、表示されている `继续生成`、`继续`、`Continue`、`Continue generating` を認識します。ログイン、登録、決済、削除、無関係な continue はクリックしません。
- 一般会話キャプチャは、入力が SRT 形式でも通常会話として扱い、SRT cleanup や completion を有効にしません。

DeepSeek がサーバービジーを表示し継続操作が現れた場合、約 180 秒間隔で「continue generation」だけを再試行します。fast mode を選択したり、ユーザーの deep-thinking 品質設定を無効にしたりしません。

## SRT ワークフロー

翻訳/SRT task は文字数ではなく、字幕の identity と timecode から coverage を計算します。

- 表示された SRT-like DOM block を取得し、未完成の番号/timecode 断片を除外し、同じ字幕では新しい完全な取得結果を優先します。
- そのままコピーされた非自明な原文字幕を拒否します。ただし、短い中国語の数字・名前、句読点、`♪` や `...` など、本当に翻訳後も同一になり得るものは保持できます。
- 内部の欠落なしに全字幕を覆った場合だけ完了とし、UI は `covered/total` を表示します。
- 末尾の途切れはまず現在の会話で継続します。大きな内部欠落は最初の欠落領域から、小さな欠落は末尾完了後に一覧指定で補います。
- 現在の会話が上限に達したら、実際の coverage を再計算してから、新しいページで欠落字幕だけを補います。
- 拒否回答、思考、要件分析、ページ操作テキスト、DeepSeek footer は最終 SRT に含めません。未完成結果は complete と偽らず warning で保存します。
- ブラウザを閉じると task は cancel されますが、有効な取得済みテキストは保持します。Stop はページに停止を要求してから partial result を整理します。

## API mode

API Key、Base URL、model は UI で設定するか、フル版の起動前に既定値を設定します。

```powershell
$env:DEEPSEEK_API_KEY="your-key"
$env:DEEPSEEK_API_BASE="https://api.deepseek.com"
$env:DEEPSEEK_MODEL="deepseek-chat"
python main.py
```

API Key は履歴やログに保存されません。モデル一覧と接続テストは PySide6 メインスレッド外で実行し、`/models` だけを利用します。

## Prompt とデータ

Prompt template は `src/resources/default_prompts.json` から初期化して SQLite に保存します。編集する template には次の placeholder が必要です。

```text
{{TEXT}}
```

フル版の既定データディレクトリ：

```text
%LOCALAPPDATA%\DeepSeekTranslationStudio
```

`studio.sqlite3`、`browser_profile/`、`logs/studio.log` が含まれます。フル版は `DST_APP_DATA_DIR`、独立版は `DCC_APP_DATA_DIR` で変更できます。

```powershell
$env:DST_APP_DATA_DIR="D:\runtime\translation-studio"
$env:DCC_APP_DATA_DIR="D:\runtime\conversation-capture"
```

API Key、Authorization header、Cookie、SQLite DB、ログ、browser profile、ダウンロードしたビルドツールを commit しないでください。

## テスト

```powershell
pytest
```

UI/service、capture filter、browser profile、API request、export、Prompt/history service、cancel、多数の SRT continuation/merge 境界を検証するテストがあります。lint/format コマンドは見つかっていません。

エントリーポイントには smoke mode もあります。

```powershell
python main.py --smoke-test
python main.py --playwright-smoke-test
python conversation_main.py --smoke-test
```

## ビルドとリリース

```powershell
python scripts\build_exe.py
python scripts\build_conversation_exe.py
```

想定されるアプリディレクトリ：

```text
dist\DeepSeek Translation Studio\DeepSeek Translation Studio.exe
dist\DeepSeek Conversation Capture\DeepSeek Conversation Capture.exe
```

フォルダー一式を保持してください。Web mode は同梱の `_internal\playwright\...\.local-browsers\chromium-*` を必要とし、EXE だけをコピーしても動作しません。

想定されるパッケージ：

```text
dist\packages\DeepSeek Translation Studio-0.1.0.msi
dist\packages\DeepSeek Translation Studio-0.1.0-portable.zip
dist\packages\DeepSeek Conversation Capture-0.1.0.msi
dist\packages\DeepSeek Conversation Capture-0.1.0-portable.zip
```

portable launcher は `DST_APP_DATA_DIR` または `DCC_APP_DATA_DIR` を隣接する `data\` に設定します。PyInstaller が Windows アプリを作成し、MSI が必要な場合は WiX Toolset 3.14 を `.build_tools` に取得します。Windows の長いパス問題を避けるため、release には main `chromium-*` を含め、`chromium_headless_shell-*` は含めません。

4 つのパッケージを公開するコマンド：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\publish_github_release.ps1
```

対象は `NextWeb4/deepseek-translation-studio` と `v0.1.0` です。credential は実行時だけ読み取り、リポジトリ、remote、ログには保存しません。

## プロジェクト構成

| パス | 役割 |
| --- | --- |
| `main.py`、`conversation_main.py` | フル版と独立版のエントリーポイント |
| `src/ui/` | PySide6 window、widget、theme |
| `src/services/` | 翻訳処理、capture、SRT merge、profile、Prompt、履歴、export |
| `src/engines/` | DeepSeek API と Playwright Web engine |
| `src/database/` | SQLite schema、初期化、migration、repository |
| `src/models/` | Prompt、履歴、task model |
| `src/config/` | 定数と実行時設定 |
| `tests/` | pytest regression suite |
| `scripts/` | browser setup、アプリ package、GitHub Release 公開 |

## 未実装

OCR、PDF 翻訳、DOCX 一括翻訳、翻訳メモリ、複数 model provider、複雑なテーマシステム、plugin system は未実装です。

## ライセンス

監査対象には `LICENSE` がありませんでした。ただし依存コンポーネントの配布条件は適用されます。PySide6 の配布ライセンスは個別確認が必要です。Playwright は Apache-2.0、PyInstaller は bootloader exception 付き GPL-2.0-or-later、WiX 3.14 は Microsoft Reciprocal License です。
