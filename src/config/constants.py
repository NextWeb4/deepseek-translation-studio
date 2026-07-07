from __future__ import annotations

APP_NAME = "DeepSeek Translation Studio"
APP_NAME_ZH = "深度翻译工作台"
CONVERSATION_APP_NAME = "DeepSeek Conversation Capture"
CONVERSATION_APP_NAME_ZH = "深度对话捕获器"
DEFAULT_DEEPSEEK_API_BASE = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODEL = "deepseek-chat"
DEFAULT_DEEPSEEK_WEB_URL = "https://chat.deepseek.com/"

ENGINE_API = "api"
ENGINE_WEB = "web"

TASK_MODE_TRANSLATION = "translation"
TASK_MODE_GENERAL_CAPTURE = "general_capture"

ERROR_MARKERS = (
    "暂时无法回答",
    "换个话题",
    "服务器繁忙",
    "请求失败",
    "网络异常",
)

DEFAULT_AUTO_CONTINUE_ENABLED = True
DEFAULT_MAX_CONTINUE_CLICKS = 5
DEFAULT_CONTINUE_CHECK_INTERVAL_MS = 800
DEFAULT_CONTINUE_CLICK_COOLDOWN_MS = 2000
DEFAULT_BUSY_RETRY_INTERVAL_SECONDS = 180.0

EXPERT_TEMPLATE_NAME = "专家模式翻译"
GENERAL_CAPTURE_TEMPLATE_NAME = "通用对话捕获"
