"""全局常量与工具定义。"""

APP_NAME = "OpenPdfPad"
APP_TITLE = "OpenPdfPad — 开源 PDF 编辑器"
MAX_UNDO_STEPS = 10

# 工具模式
TOOL_EDIT = "edit"              # 编辑 PDF：直接修改任意文字、填表、填空
TOOL_SELECT = "select"          # 选择 / 填写表单字段
TOOL_TEXT = "text"              # 添加文字
TOOL_HIGHLIGHT = "highlight"    # 高亮区域
TOOL_INK = "ink"                # 自由画笔
TOOL_REPLACE = "replace"        # 覆盖并替换已有文字

ALL_TOOLS = (
    TOOL_EDIT,
    TOOL_SELECT,
    TOOL_TEXT,
    TOOL_HIGHLIGHT,
    TOOL_INK,
    TOOL_REPLACE,
)

DEFAULT_FONT_SIZE = 12
DEFAULT_TEXT_COLOR = (0.0, 0.0, 0.0)
DEFAULT_INK_COLOR = (0.85, 0.12, 0.12)
DEFAULT_HIGHLIGHT_COLOR = (1.0, 0.92, 0.35)
