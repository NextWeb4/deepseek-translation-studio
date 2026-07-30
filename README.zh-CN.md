<p align="center">
  <a href="README.md"><img src="https://img.shields.io/badge/English-0969da?style=flat-square" alt="English"></a>
  <a href="README.zh-CN.md"><img src="https://img.shields.io/badge/%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-c8102e?style=flat-square" alt="简体中文"></a>
  <a href="README.ja.md"><img src="https://img.shields.io/badge/%E6%97%A5%E6%9C%AC%E8%AA%9E-8250df?style=flat-square" alt="日本語"></a>
</p>

# DeepSeek Translation Studio

一个面向 Windows 的 PySide6 DeepSeek 翻译工作台，支持 API/Web 翻译、长 SRT 自动续译、可见回答捕获、历史记录、导出和桌面发布打包。

![最近提交](https://img.shields.io/github/last-commit/NextWeb4/deepseek-translation-studio?style=flat-square)
![仓库大小](https://img.shields.io/github/repo-size/NextWeb4/deepseek-translation-studio?style=flat-square)
![GitHub 星标](https://img.shields.io/github/stars/NextWeb4/deepseek-translation-studio?style=flat-square)
![Python 3.12 或更高版本](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)

![DeepSeek Translation Studio 主窗口](docs/images/deepseek-translation-studio.png)

仓库还会构建 **DeepSeek Conversation Capture（深度对话捕获器）**，这是面向日常 DeepSeek Web 提示词和可见回答捕获的剥离版独立软件。

![DeepSeek Conversation Capture 独立窗口](docs/images/deepseek-conversation-capture.png)

## 两个桌面应用

### DeepSeek Translation Studio

- PySide6 工作台包含原文编辑器、提示词模板、可编辑前后缀、最终提示词预览、结果区、历史、日志和深色模式。
- 默认使用 DeepSeek Web，可切换 Web 与 OpenAI 兼容 API 模式。
- 支持“翻译 / SRT 自动”和“通用对话捕获”两种任务模式。
- 使用 SQLite 保存提示词模板、历史记录和 Web 捕获版本。
- 支持 TXT、Markdown 和 SRT 导出；SRT 仅写译文并使用 UTF-8 BOM。
- API 模式可以通过 `{API Base URL}/models` 获取模型和测试凭据，不发起 chat completion 请求。

### DeepSeek Conversation Capture

- 从 `conversation_main.py` 启动，请求固定为 `engine = web` 和 `task_mode = general_capture`。
- 保留提示词发送、Web 可见回答捕获、停止整理、截断后自动继续、账号配置切换、历史和 TXT/Markdown 导出。
- 不包含 API 设置、任务模式选择、SRT 导出或字幕补译控件。
- 使用独立的 `%LOCALAPPDATA%\DeepSeekConversationCapture` 数据目录，不与完整工作台混用状态。

## 环境要求与安装

- Windows 桌面环境。
- Python 3.12 或更高版本。
- `requirements.txt` 中的 PySide6、Playwright、Loguru、pytest 和 PyInstaller。
- Web 模式需要 Playwright Chromium；安装命令会下载浏览器 Runtime。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m playwright install chromium
```

也可以使用仓库脚本：

```powershell
python scripts\install_playwright.py
```

## 运行

```powershell
python main.py
python conversation_main.py
```

第一次使用 Web 模式时，请在 DeepSeek 页面打开后手动登录。自动登录、绕过 CAPTCHA 或访问控制不属于本项目范围。

### 翻译或 SRT 任务

1. 启动完整工作台，选择翻译/SRT 任务模式，并选择 Web 或 API 引擎。
2. 选择提示词模板，确认可编辑模板保留 `{{TEXT}}`，并在发送前检查组装后的提示词。
3. Web 模式下手动登录，应用只捕获页面可见回答；API 模式下先配置密钥、基础 URL 和模型，再测试连接。
4. 处理 SRT 时观察 `已覆盖/总数`，在把结果视为完成前处理所有报告的缺口。
5. 检查保存的历史记录，再按需要导出 TXT、Markdown 或 SRT。

### 通用对话捕获

可以在完整工作台中选择通用对话捕获，也可以启动 `conversation_main.py` 使用专用版本。专用版保留 Web 捕获、续写、历史和 TXT/Markdown 导出，同时把浏览器配置与数据库和完整工作台隔离。

## Web 模式

Web 模式使用 Playwright persistent context，只捕获页面 DOM 中已经显示的文本，不依赖剪贴板，也不读取隐藏 API 响应。

- 完整工作台的浏览器配置位于 `%LOCALAPPDATA%\DeepSeekTranslationStudio\browser_profile`。
- `DEEPSEEK_WEB_URL` 可以覆盖默认 DeepSeek Web 页面。自定义 URL 仍必须具有兼容的可见 DOM 与控件；仅设置变量不能证明兼容性。
- “切换 Web 账号”会把当前配置移到 `browser_profile_backups` 并创建新配置；任务运行时禁止切换。
- 可见变化与快照写入 `web_capture_versions`；只有成功点击续写后才更新 `history.continue_click_count`。
- 引擎只会在安全的截断状态下识别可见的 `继续生成`、`继续`、`Continue` 和 `Continue generating` 控件；不会点击登录、注册、付费、删除或无关的“继续”。
- 通用对话捕获即使收到 SRT 结构输入，也按普通对话处理，不启用 SRT 清理或完成判定。

DeepSeek 显示“服务器繁忙”且出现继续控件时，引擎约每 180 秒重试一次，并且只点击“继续生成”。它不会选择快速模式，也不会关闭用户的深度思考质量设置。

## SRT 工作流

翻译/SRT 任务根据字幕身份与时间轴计算覆盖率，而不是根据文本长度判断完成。

- 捕获可见的 SRT-like DOM 块，丢弃未完成的编号/时间轴碎片，同一字幕优先采用较新的完整捕获。
- 源文复制保护会拒绝没有变化的非简单源字幕；短中文数字/名字、标点或 `♪`、`...` 等符号在翻译后确实无需变化时可以保留。
- 只有覆盖全部源字幕且没有内部缺口才算完成；UI 显示 `已覆盖/总数`。
- 尾部截断优先在当前对话续译。大块内部缺口从第一个缺失区重新续译，小缺口在尾部完成后按清单补译。
- 当前对话达到续译上限后，服务会先重新计算实际覆盖率，再打开新页面只补缺失字幕。
- 拒答、思考过程、需求分析、网页控件和 DeepSeek 页脚不会进入最终 SRT；不完整结果以警告状态保存，不能伪装成完成。
- 用户关闭浏览器会取消任务，但保留已经捕获的有效文本；点击“停止”会先请求网页停止，再整理当前不完整结果。

## API 模式

可以在 UI 中配置 API 密钥、基础 URL 和模型，也可以在启动完整工作台前设置默认值：

```powershell
$env:DEEPSEEK_API_KEY="your-key"
$env:DEEPSEEK_API_BASE="https://api.deepseek.com"
$env:DEEPSEEK_MODEL="deepseek-chat"
python main.py
```

API 密钥不会写入历史或日志。模型列表和连接测试在 PySide6 主线程之外执行，并且只访问 `/models`。

## 提示词与数据

提示词模板从 `src/resources/default_prompts.json` 初始化并保存到 SQLite。可编辑模板必须包含：

```text
{{TEXT}}
```

完整工作台默认数据目录：

```text
%LOCALAPPDATA%\DeepSeekTranslationStudio
```

其中包含 `studio.sqlite3`、`browser_profile/` 和 `logs/studio.log`。使用 `DST_APP_DATA_DIR` 覆盖主程序目录，使用 `DCC_APP_DATA_DIR` 覆盖剥离版目录。

```powershell
$env:DST_APP_DATA_DIR="D:\runtime\translation-studio"
$env:DCC_APP_DATA_DIR="D:\runtime\conversation-capture"
```

禁止提交 API 密钥、Authorization 请求头、Cookie、SQLite 数据库、日志、浏览器配置或下载的构建工具。

## 测试

```powershell
pytest
```

仓库包含 UI/服务行为、捕获过滤、浏览器配置、API 请求、导出、提示词/历史服务、取消以及大量 SRT 续译与合并边界的测试。当前未发现 lint 或 format 命令。

入口还提供以下冒烟模式：

```powershell
python main.py --smoke-test
python main.py --playwright-smoke-test
python conversation_main.py --smoke-test
```

## 构建与发布

```powershell
python scripts\build_exe.py
python scripts\build_conversation_exe.py
```

预期应用目录：

```text
dist\DeepSeek Translation Studio\DeepSeek Translation Studio.exe
dist\DeepSeek Conversation Capture\DeepSeek Conversation Capture.exe
```

必须保留完整文件夹。Web 模式依赖随包 `_internal\playwright\...\.local-browsers\chromium-*`，只复制 EXE 无法运行。

预期发布包：

```text
dist\packages\DeepSeek Translation Studio-0.1.0.msi
dist\packages\DeepSeek Translation Studio-0.1.0-portable.zip
dist\packages\DeepSeek Conversation Capture-0.1.0.msi
dist\packages\DeepSeek Conversation Capture-0.1.0-portable.zip
```

便携启动器会把 `DST_APP_DATA_DIR` 或 `DCC_APP_DATA_DIR` 指向同级 `data\`。PyInstaller 负责生成 Windows 应用；需要 MSI 时，构建脚本把 WiX Toolset 3.14 下载到 `.build_tools`。发布包包含主 `chromium-*`，不包含容易触发 Windows 长路径问题的 `chromium_headless_shell-*`。

发布四个包：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\publish_github_release.ps1
```

脚本以 `NextWeb4/deepseek-translation-studio` 和 `v0.1.0` 为目标，只在运行时读取凭据，不写入仓库、远端或日志。

## 项目结构

| 路径 | 职责 |
| --- | --- |
| `main.py`、`conversation_main.py` | 完整版与剥离版入口 |
| `src/ui/` | PySide6 窗口、Widget 和主题 |
| `src/services/` | 翻译编排、捕获、SRT 合并、配置、提示词、历史和导出 |
| `src/engines/` | DeepSeek API 与 Playwright Web 引擎 |
| `src/database/` | SQLite 架构、初始化、迁移和仓储 |
| `src/models/` | 提示词、历史和任务模型 |
| `src/config/` | 常量与运行设置 |
| `tests/` | pytest 回归测试 |
| `scripts/` | 浏览器安装、应用打包和 GitHub Release 发布 |

## 维护与贡献

- 请先阅读[开发指南](docs/DEVELOPMENT.md)和[安全策略](SECURITY.md)。界面工作放在 `src/ui/`，流程编排放在 `src/services/`，Web/API 集成放在 `src/engines/`，持久化放在 `src/database/`。
- 修改 DeepSeek 选择器、可见回答过滤、任务模式路由、SRT 覆盖率、续写、取消或配置轮换时，需要用针对性测试复现对应边界。
- 审查前运行 `pytest` 和适用的冒烟模式。打包修改必须重建两个应用，并检查完整目录、随包 Chromium、MSI、便携 ZIP 和发布元数据。
- 三份 README 必须同步。由于仓库未声明项目许可证，依赖组件的许可声明并不等于已经授权再分发本项目。
- 发布前必须解决当前作者姓名拼写冲突：`pyproject.toml` 和发布文档使用“HaoXiang Huang”，而 `SECURITY.md` 使用“HaoXiang Hwang”。

## 尚未实现

OCR、PDF 翻译、DOCX 批量翻译、翻译记忆库、多模型 Provider、复杂主题系统和插件系统尚未实现。

## 联系方式

[Rays688888@Gmail.com](mailto:Rays688888@Gmail.com)

## 许可证

请参阅 [LICENSE](LICENSE)。该文件是权利与来源声明，并非开源许可证；它不授予使用、复制、修改、部署或再分发项目自有材料的许可。第三方材料仍受其各自权利与条款约束。

审计时未发现 `LICENSE` 文件。分发时仍需遵守依赖许可：PySide6 的分发许可必须单独评估；Playwright 为 Apache-2.0；PyInstaller 为 GPL-2.0-or-later 并带 Bootloader Exception；WiX 3.14 使用 Microsoft Reciprocal License。
