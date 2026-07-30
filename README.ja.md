<p align="center">
  <a href="README.md"><img src="https://img.shields.io/badge/English-0969da?style=flat-square" alt="English"></a>
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-c8102e?style=flat-square" alt="简体中文"></a>
  <a href="README.ja.md"><img src="https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-8250df?style=flat-square" alt="日本語"></a>
</p>

# DeepSeek Translation Studio

DeepSeek API/Web 翻訳、長い SRT の継続翻訳、表示済み回答の取得、履歴、エクスポート、デスクトップ配布を扱う Windows 向け PySide6 ワークスペースです。

![最終コミット](https://img.shields.io/github/last-commit/NextWeb4/deepseek-translation-studio?style=flat-square)
![リポジトリサイズ](https://img.shields.io/github/repo-size/NextWeb4/deepseek-translation-studio?style=flat-square)
![GitHub スター](https://img.shields.io/github/stars/NextWeb4/deepseek-translation-studio?style=flat-square)
![Python 3.12 以降](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)

![DeepSeek Translation Studio メインウィンドウ](docs/images/deepseek-translation-studio.png)

このリポジトリは、日常的な DeepSeek Web プロンプトと表示済み回答の取得に絞った独立版 **DeepSeek Conversation Capture** もビルドします。

![DeepSeek Conversation Capture 独立版ウィンドウ](docs/images/deepseek-conversation-capture.png)

## 2 つのデスクトップアプリ

### DeepSeek Translation Studio

- 原文エディター、プロンプトテンプレート、編集可能な接頭文/接尾文、最終プロンプトのプレビュー、結果、履歴、ログ、ダークモードを備えた PySide6 ワークスペースです。
- DeepSeek Web が既定で、Web モードと OpenAI 互換 API モードを切り替えられます。
- 翻訳/SRT 自動処理と一般会話キャプチャのタスクモードがあります。
- プロンプトテンプレート、履歴、Web キャプチャ版を SQLite に保存します。
- TXT、Markdown、SRT を出力します。SRT は翻訳本文だけを UTF-8 BOM 付きで保存します。
- API モードでは `{API Base URL}/models` からモデル一覧取得と接続テストを行い、チャット補完リクエストは送信しません。

### DeepSeek Conversation Capture

- `conversation_main.py` から起動し、`engine = web`、`task_mode = general_capture` に固定されます。
- プロンプト送信、表示済み Web 回答の取得、停止と整理、途切れた出力の自動継続、アカウントプロファイル切り替え、履歴、TXT/Markdown 出力を残しています。
- API 設定、タスクモード選択、SRT 出力、字幕補完 UI はありません。
- `%LOCALAPPDATA%\DeepSeekConversationCapture` を専用データディレクトリとして使い、フル版の状態と混在しません。

## 必要環境とセットアップ

- Windows デスクトップ環境
- Python 3.12 以降
- `requirements.txt` に記載された PySide6、Playwright、Loguru、pytest、PyInstaller
- Web モード用の Playwright Chromium。インストール時にブラウザランタイムをダウンロードします。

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

Web モードの初回利用時は、DeepSeek のページが開いたら手動でサインインしてください。自動ログイン、CAPTCHA、アクセス制御の回避は対象外です。

### 翻訳または SRT タスク

1. フル版を起動し、翻訳/SRT タスクモードと Web または API エンジンを選びます。
2. プロンプトテンプレートを選び、編集可能なテンプレートに `{{TEXT}}` が残っていることと、送信前の組み立て結果を確認します。
3. Web モードでは手動でサインインし、画面に表示された回答だけを取得します。API モードではキー、ベース URL、モデルを設定してから接続を確認します。
4. SRT では `covered/total` を確認し、報告された欠落を解消するまで完了として扱わないでください。
5. 保存された履歴を確認し、必要に応じて TXT、Markdown、SRT へ出力します。

### 一般会話のキャプチャ

フル版で一般会話キャプチャを選ぶか、専用版の `conversation_main.py` を起動します。専用版には Web キャプチャ、継続生成、履歴、TXT/Markdown 出力があり、ブラウザプロファイルとデータベースはフル版から分離されます。

## Web モード

Web モードは Playwright の永続コンテキストを使用し、ページ DOM に実際に表示されたテキストだけを取得します。クリップボードや非表示 API 応答には依存しません。

- フル版のブラウザプロファイルは `%LOCALAPPDATA%\DeepSeekTranslationStudio\browser_profile` に保存されます。
- `DEEPSEEK_WEB_URL` で既定の DeepSeek Web ページを変更できます。変更先でも表示 DOM と操作部品の互換性が必要であり、変数を設定しただけでは互換性を保証できません。
- 「Switch Web account」は現在のプロファイルを `browser_profile_backups` に移して新しいプロファイルを作ります。タスク実行中は利用できません。
- 表示内容の変更とスナップショットは `web_capture_versions` に保存され、継続ボタンを実際にクリックできた場合だけ `history.continue_click_count` が増えます。
- 安全な出力途切れ状態でのみ、表示されている `继续生成`、`继续`、`Continue`、`Continue generating` を認識します。ログイン、登録、決済、削除、無関係な continue はクリックしません。
- 一般会話キャプチャは、入力が SRT 形式でも通常会話として扱い、SRT の整理や完了判定を有効にしません。

DeepSeek がサーバービジーを表示し継続操作が現れた場合、約 180 秒間隔で「continue generation」だけを再試行します。高速モードを選択したり、ユーザーの深い思考に関する品質設定を無効にしたりしません。

## SRT ワークフロー

翻訳/SRT タスクは文字数ではなく、字幕の識別情報とタイムコードからカバレッジを計算します。

- 表示された SRT 形式の DOM ブロックを取得し、未完成の番号/タイムコード断片を除外し、同じ字幕では新しい完全な取得結果を優先します。
- そのままコピーされた非自明な原文字幕を拒否します。ただし、短い中国語の数字・名前、句読点、`♪` や `...` など、本当に翻訳後も同一になり得るものは保持できます。
- 内部の欠落なしに全字幕を覆った場合だけ完了とし、UI は `covered/total` を表示します。
- 末尾の途切れはまず現在の会話で継続します。大きな内部欠落は最初の欠落領域から、小さな欠落は末尾完了後に一覧指定で補います。
- 現在の会話が上限に達したら、実際のカバレッジを再計算してから、新しいページで欠落字幕だけを補います。
- 拒否回答、思考、要件分析、ページ操作テキスト、DeepSeek のフッターは最終 SRT に含めません。未完成結果を完了済みと偽らず、警告付きで保存します。
- ブラウザを閉じるとタスクはキャンセルされますが、有効な取得済みテキストは保持します。Stop はページに停止を要求してから途中結果を整理します。

## API モード

API キー、Base URL、モデルは UI で設定するか、フル版の起動前に既定値を設定します。

```powershell
$env:DEEPSEEK_API_KEY="your-key"
$env:DEEPSEEK_API_BASE="https://api.deepseek.com"
$env:DEEPSEEK_MODEL="deepseek-chat"
python main.py
```

API キーは履歴やログに保存されません。モデル一覧と接続テストは PySide6 メインスレッド外で実行し、`/models` だけを利用します。

## プロンプトとデータ

プロンプトテンプレートは `src/resources/default_prompts.json` から初期化して SQLite に保存します。編集するテンプレートには次のプレースホルダーが必要です。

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

API キー、Authorization ヘッダー、Cookie、SQLite DB、ログ、ブラウザプロファイル、ダウンロードしたビルドツールをコミットしないでください。

## テスト

```powershell
pytest
```

UI/サービス、キャプチャフィルター、ブラウザプロファイル、API リクエスト、エクスポート、プロンプト/履歴サービス、キャンセル、多数の SRT 継続/統合境界を検証するテストがあります。lint/format コマンドは見つかっていません。

エントリーポイントにはスモークテストモードもあります。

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

フォルダー一式を保持してください。Web モードは同梱の `_internal\playwright\...\.local-browsers\chromium-*` を必要とし、EXE だけをコピーしても動作しません。

想定されるパッケージ：

```text
dist\packages\DeepSeek Translation Studio-0.1.0.msi
dist\packages\DeepSeek Translation Studio-0.1.0-portable.zip
dist\packages\DeepSeek Conversation Capture-0.1.0.msi
dist\packages\DeepSeek Conversation Capture-0.1.0-portable.zip
```

ポータブルランチャーは `DST_APP_DATA_DIR` または `DCC_APP_DATA_DIR` を隣接する `data\` に設定します。PyInstaller が Windows アプリを作成し、MSI が必要な場合は WiX Toolset 3.14 を `.build_tools` に取得します。Windows の長いパス問題を避けるため、リリースにはメインの `chromium-*` を含め、`chromium_headless_shell-*` は含めません。

4 つのパッケージを公開するコマンド：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\publish_github_release.ps1
```

対象は `NextWeb4/deepseek-translation-studio` と `v0.1.0` です。資格情報は実行時だけ読み取り、リポジトリ、リモート、ログには保存しません。

## プロジェクト構成

| パス | 役割 |
| --- | --- |
| `main.py`、`conversation_main.py` | フル版と独立版のエントリーポイント |
| `src/ui/` | PySide6 ウィンドウ、ウィジェット、テーマ |
| `src/services/` | 翻訳処理、キャプチャ、SRT 統合、プロファイル、プロンプト、履歴、エクスポート |
| `src/engines/` | DeepSeek API と Playwright Web エンジン |
| `src/database/` | SQLite スキーマ、初期化、移行、リポジトリ |
| `src/models/` | プロンプト、履歴、タスクモデル |
| `src/config/` | 定数と実行時設定 |
| `tests/` | pytest 回帰テストスイート |
| `scripts/` | ブラウザセットアップ、アプリのパッケージ作成、GitHub Release 公開 |

## 保守とコントリビューション

- 最初に[開発ガイド](docs/DEVELOPMENT.md)と[セキュリティポリシー](SECURITY.md)を確認してください。画面処理は `src/ui/`、処理の統括は `src/services/`、Web/API 連携は `src/engines/`、永続化は `src/database/` に置きます。
- DeepSeek のセレクター、表示済み回答のフィルタリング、タスクモードの振り分け、SRT カバレッジ、継続生成、キャンセル、プロファイル切り替えを変更する場合は、対象の境界を再現するテストが必要です。
- レビュー前に `pytest` と該当するスモークテストを実行してください。パッケージ変更では両アプリを再ビルドし、フォルダー一式、同梱 Chromium、MSI、ポータブル ZIP、リリースメタデータを確認します。
- 3 言語の README は常に同期してください。このリポジトリはプロジェクト自体のライセンスを宣言していないため、依存コンポーネントの通知だけではプロジェクト再配布の許可になりません。
- リリース前に作者名の不一致を解消してください。`pyproject.toml` とリリース文書では「HaoXiang Huang」、`SECURITY.md` では「HaoXiang Hwang」と記載されています。

## 未実装

OCR、PDF 翻訳、DOCX 一括翻訳、翻訳メモリ、複数モデルプロバイダー、複雑なテーマシステム、プラグインシステムは未実装です。

## 連絡先

[Rays688888@Gmail.com](mailto:Rays688888@Gmail.com)

## ライセンス

[LICENSE](LICENSE) を参照してください。これは権利および由来に関する通知であり、オープンソースライセンスではありません。プロジェクト独自の資料を使用、複製、変更、配備、再配布する許可は付与されません。第三者資料にはそれぞれの権利と条件が適用されます。

ただし依存コンポーネントの配布条件は適用されます。PySide6 の配布ライセンスは個別確認が必要です。Playwright は Apache-2.0、PyInstaller は bootloader exception 付き GPL-2.0-or-later、WiX 3.14 は Microsoft Reciprocal License です。
