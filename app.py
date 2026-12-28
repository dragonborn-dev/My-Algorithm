"""算法记录：记录学过的算法名称与代码，数据保存在本机。"""

import os
import re
import shutil
import sqlite3
import sys
import time
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox

try:  # Pillow 负责图片解码与缩略图；缺失时题目栏降级为提示
    from PIL import Image, ImageGrab, ImageTk

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

APP_TITLE = "算法记录"

# 数据文件与主程序同目录；旧版本放在 %APPDATA% 下
# 打包成 exe（PyInstaller --onefile）时 __file__ 指向临时解压目录，
# 数据库必须放在 exe 所在目录才能随程序一起保存
if getattr(sys, "frozen", False):
    _APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    _APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_APP_DIR, "algorithms.db")
# 题目图片：文件存目录、路径存库，避免 BLOB 撑大数据库
ATTACH_DIR = os.path.join(_APP_DIR, "attachments")
LEGACY_DB_PATH = os.path.join(
    os.environ.get("APPDATA") or os.path.expanduser("~"),
    "AlgoNotebook",
    "algorithms.db",
)

UI_FONT = ("Microsoft YaHei UI", 10)
UI_FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")
TITLE_FONT = ("Microsoft YaHei UI", 15, "bold")
CODE_FONT = ("Consolas", 11)

# 代码区与思路栏的字号互相独立：Ctrl + 滚轮各自调节，范围固定，当前值随库保存
CODE_FONT_SIZE_DEFAULT = CODE_FONT[1]
CODE_FONT_SIZE_MIN = 9
CODE_FONT_SIZE_MAX = 24
CODE_FONT_KEY = "code_font_size"

IDEA_FONT_SIZE_DEFAULT = UI_FONT[1]
IDEA_FONT_SIZE_MIN = 8
IDEA_FONT_SIZE_MAX = 22
IDEA_FONT_KEY = "idea_font_size"

BG = "#f4f5f7"
CARD = "#ffffff"
BORDER = "#e2e5ea"
ACCENT = "#2b6cf6"
TEXT_MAIN = "#1f2329"
TEXT_SUB = "#8a9099"

# 焦点提示：不用 Tk 自带的 highlight 框（在 Windows 上会画成深色点状虚线），
# 改为按钮底色 / 字段描边的变化，配色与界面一致。
def strip_border(widget):
    """去掉系统默认边框与焦点黑框。"""
    widget.configure(highlightthickness=0, borderwidth=0, relief="flat")
    return widget


# 左侧列表：中性灰侧边栏
SIDEBAR_BG = "#e0e0e0"
SIDEBAR_TEXT = "#26282b"
SIDEBAR_MUTED = "#5f6368"
SIDEBAR_HOVER = "#d6d6d6"
SIDEBAR_SELECT = "#c7c7c7"
SIDEBAR_SELECT_FG = "#111111"

# 左右侧栏：展开宽度与收起后的窄条宽度
LEFT_WIDTH = 280
IDEA_WIDTH = 300
IMG_WIDTH = 300
COLLAPSED_WIDTH = 44
SIDEBAR_ANIM_MS = 220

IDEA_EMPTY_HINT = "（还没有思路，点「编辑」补充）"
IMG_EMPTY_HINT = "（还没有题目图片，点下方「＋ 添加图片」或直接 Ctrl+V 粘贴截图）"
IMG_PANEL_KEY = "img_panel_collapsed"
IMG_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
THUMB_WIDTH = 252  # 题目栏内边距扣掉后的缩略图宽度

# 代码区配色：Visual Studio 默认深色主题
CODE_BG = "#1E1E1E"
CODE_FG = "#D4D4D4"
CODE_SELECT_BG = "#264F78"
CODE_SELECT_FG = "#FFFFFF"
CODE_INACTIVE_SELECT_BG = "#3A3D41"

CODE_TAGS = {
    "keyword": {"foreground": "#569CD6"},
    "string": {"foreground": "#CE9178"},
    "comment": {"foreground": "#6A9955"},
    "number": {"foreground": "#B5CEA8"},
    "function": {"foreground": "#DCDCAA"},
    "type": {"foreground": "#4EC9B0"},
}

# 类型/内建类型名（显示为青色），其余内建名与函数调用显示为黄色
TYPE_WORDS = {
    "int", "str", "float", "bool", "bytes", "list", "dict", "set", "tuple",
    "object", "type", "complex", "String", "Number", "Boolean", "Array",
    "Object", "Promise", "Date", "RegExp", "Integer", "Double", "Long",
    "List", "ArrayList", "HashMap", "Map", "Set", "StringBuilder", "Console",
    "System", "Math", "vector", "string", "unordered_map", "pair", "size_t",
    "uint", "int64_t", "byte", "rune", "error", "int64", "float64", "uint64",
    "any", "Vec", "Option", "Result", "Box", "i8", "i16", "i32", "i64",
    "u32", "u64", "usize", "f32", "f64",
}


def _make_spec(
    keywords,
    line_comments=("//",),
    blocks=(("/*", "*/"),),
    strings=(('"', '"', False, True), ("'", "'", False, True)),
    builtins=(),
    case_insensitive=False,
):
    """strings 元素：(起始, 结束, 是否允许换行, 是否支持反斜杠转义)。"""
    return {
        "keywords": keywords,
        "line_comments": line_comments,
        "blocks": blocks,
        "strings": strings,
        "builtins": builtins,
        "case_insensitive": case_insensitive,
    }


_C_LIKE_STRINGS = (('"', '"', False, True), ("'", "'", False, True))

LANG_SPECS = {
    "python": _make_spec(
        keywords={
            "def", "class", "return", "if", "elif", "else", "for", "while", "in",
            "not", "and", "or", "is", "None", "True", "False", "import", "from",
            "as", "with", "try", "except", "finally", "raise", "lambda", "yield",
            "global", "nonlocal", "pass", "break", "continue", "assert", "del",
            "async", "await", "match", "case",
        },
        line_comments=("#",),
        blocks=(),
        strings=(
            ('"""', '"""', True, True),
            ("'''", "'''", True, True),
            ('"', '"', False, True),
            ("'", "'", False, True),
        ),
        builtins={
            "self", "cls", "print", "len", "range", "int", "str", "float", "list",
            "dict", "set", "tuple", "sum", "min", "max", "open", "enumerate", "zip",
            "sorted", "super", "map", "filter", "abs", "isinstance", "type",
        },
    ),
    "javascript": _make_spec(
        keywords={
            "var", "let", "const", "function", "return", "if", "else", "for",
            "while", "do", "switch", "case", "break", "continue", "new", "class",
            "extends", "super", "this", "try", "catch", "finally", "throw",
            "typeof", "instanceof", "in", "of", "null", "undefined", "true",
            "false", "async", "await", "import", "export", "default", "from",
            "yield", "delete", "void",
        },
        strings=(('"', '"', False, True), ("'", "'", False, True), ("`", "`", True, True)),
        builtins={
            "console", "document", "window", "Math", "JSON", "Array", "Object",
            "String", "Number", "Boolean", "Promise", "require", "module",
        },
    ),
    "java": _make_spec(
        keywords={
            "public", "private", "protected", "class", "interface", "extends",
            "implements", "static", "final", "void", "int", "long", "double",
            "float", "boolean", "char", "byte", "short", "if", "else", "for",
            "while", "do", "switch", "case", "default", "break", "continue",
            "return", "new", "this", "super", "try", "catch", "finally", "throw",
            "throws", "package", "import", "null", "true", "false", "abstract",
            "synchronized", "instanceof", "String",
        },
        builtins={"System", "Math", "List", "ArrayList", "HashMap", "Map", "Set", "StringBuilder"},
    ),
    "cpp": _make_spec(
        keywords={
            "int", "float", "double", "char", "void", "bool", "long", "short",
            "unsigned", "signed", "const", "static", "struct", "class", "public",
            "private", "protected", "virtual", "template", "typename",
            "namespace", "using", "return", "if", "else", "for", "while", "do",
            "switch", "case", "default", "break", "continue", "new", "delete",
            "nullptr", "NULL", "true", "false", "include", "define", "sizeof",
            "auto", "extern", "inline", "enum", "union", "try", "catch", "throw",
            "std",
        },
        line_comments=("//",),
        builtins={"printf", "scanf", "malloc", "free", "cout", "cin", "vector", "string", "map", "pair", "endl", "unordered_map"},
    ),
    "csharp": _make_spec(
        keywords={
            "public", "private", "protected", "internal", "class", "struct",
            "interface", "namespace", "using", "static", "void", "int", "string",
            "bool", "double", "float", "var", "new", "return", "if", "else",
            "for", "foreach", "while", "switch", "case", "default", "break",
            "continue", "try", "catch", "finally", "throw", "readonly",
            "override", "virtual", "abstract", "sealed", "this", "base", "null",
            "true", "false", "async", "await", "in", "out", "ref", "get", "set",
        },
        builtins={"Console", "List", "Dictionary", "Math", "String", "System", "IEnumerable"},
    ),
    "go": _make_spec(
        keywords={
            "package", "import", "func", "type", "struct", "interface", "var",
            "const", "map", "chan", "go", "defer", "select", "case", "default",
            "switch", "if", "else", "for", "range", "return", "break", "continue",
            "goto", "fallthrough", "nil", "true", "false", "make", "new",
        },
        strings=(('"', '"', False, True), ("`", "`", True, False)),
        builtins={"fmt", "len", "cap", "append", "string", "int", "int64", "float64", "bool", "byte", "rune", "error"},
    ),
    "rust": _make_spec(
        keywords={
            "fn", "let", "mut", "const", "static", "struct", "enum", "trait",
            "impl", "pub", "use", "mod", "crate", "match", "if", "else", "for",
            "while", "loop", "break", "continue", "return", "move", "ref",
            "self", "Self", "super", "as", "in", "where", "dyn", "unsafe",
            "async", "await", "type", "Some", "None", "Ok", "Err", "true",
            "false",
        },
        builtins={"Vec", "String", "HashMap", "println", "format", "Option", "Result", "Box", "i32", "u64"},
    ),
    "sql": _make_spec(
        keywords={
            "select", "from", "where", "insert", "into", "values", "update",
            "set", "delete", "create", "table", "drop", "alter", "join", "left",
            "right", "inner", "outer", "on", "group", "by", "order", "having",
            "limit", "offset", "distinct", "as", "and", "or", "not", "null",
            "is", "in", "between", "like", "count", "sum", "avg", "min", "max",
            "primary", "key", "foreign", "references", "index", "union", "all",
            "case", "when", "then", "else", "end", "asc", "desc",
        },
        line_comments=("--",),
        strings=(("'", "'", True, False), ('"', '"', False, False)),
        builtins=(),
        case_insensitive=True,
    ),
    "bash": _make_spec(
        keywords={
            "if", "then", "else", "elif", "fi", "for", "while", "do", "done",
            "case", "esac", "function", "return", "local", "export", "in",
            "source",
        },
        line_comments=("#",),
        blocks=(),
        strings=(('"', '"', False, True), ("'", "'", False, False)),
        builtins={"echo", "cd", "ls", "cat", "grep", "awk", "sed", "mkdir", "rm", "read", "exit"},
    ),
    "generic": _make_spec(
        keywords={
            "if", "else", "elif", "for", "while", "do", "switch", "case",
            "default", "break", "continue", "return", "function", "def", "class",
            "struct", "interface", "public", "private", "protected", "static",
            "const", "let", "var", "new", "delete", "try", "catch", "finally",
            "throw", "import", "from", "package", "using", "namespace", "void",
            "int", "float", "double", "char", "bool", "string", "long", "short",
            "true", "false", "null", "None", "nil", "and", "or", "not", "in",
            "is", "as", "async", "await", "yield", "lambda", "with", "pass",
        },
        line_comments=("//", "#"),
        builtins={"print", "printf", "println", "console", "self", "this", "len", "range", "main"},
    ),
}

LANG_NAMES = {
    "python": "Python",
    "javascript": "JavaScript",
    "java": "Java",
    "cpp": "C / C++",
    "csharp": "C#",
    "go": "Go",
    "rust": "Rust",
    "sql": "SQL",
    "bash": "Shell",
    "generic": "通用",
}

# 语言识别特征：正则 + 权重
LANG_MARKERS = {
    "python": [
        (r"(?m)^\s*def\s+\w+\s*\(", 5), (r"\belif\b", 5), (r"(?m)^\s*from\s+\w+\s+import\b", 5),
        (r"(?m)^\s*import\s+\w+", 3), (r"\bself\.", 4), (r"__init__", 5),
        (r"\bNone\b", 3), (r"\bprint\s*\(", 2), (r"(?m)^\s*@\w+", 3),
        (r"\blambda\b", 3), (r"\bTrue\b|\bFalse\b", 2), (r":\s*$", 1),
    ],
    "javascript": [
        (r"\bfunction\b", 3), (r"=>", 4), (r"\bconsole\.\w+", 5), (r"\bconst\b", 3),
        (r"\blet\b", 2), (r"===", 3), (r"\bdocument\.", 3), (r"\bundefined\b", 3),
        (r"\brequire\s*\(", 2), (r"\bexport\s+default\b", 3),
    ],
    "java": [
        (r"\bpublic\s+(static\s+)?(void|class)\b", 5), (r"\bSystem\.out\.", 6),
        (r"(?m)^\s*import\s+java\.", 6), (r"@Override", 5), (r"\bString\[\]", 3),
        (r"\bprivate\s+\w+\s+\w+\s*;", 2),
    ],
    "csharp": [
        (r"(?m)^\s*using\s+System\b", 7), (r"\bConsole\.\w+", 6),
        (r"\bnamespace\s+\w+", 3), (r"\bpublic\s+static\s+void\s+Main\b", 6),
        (r"\bvar\s+\w+\s*=\s*new\b", 3),
    ],
    "cpp": [
        (r"#include\s*[<\"]", 7), (r"\bstd::", 5), (r"\bcout\b|\bcin\b", 4),
        (r"\bvector\s*<", 4), (r"\busing\s+namespace\b", 6),
        (r"\bprintf\s*\(", 3), (r"\bint\s+main\s*\(", 4),
    ],
    "go": [
        (r"\bfunc\s+\w+\s*\(", 5), (r"(?m)^\s*package\s+\w+", 6), (r":=", 5),
        (r"\bfmt\.\w+", 5), (r"\bgo\s+func\b", 4),
    ],
    "rust": [
        (r"\bfn\s+\w+\s*\(", 5), (r"\blet\s+mut\b", 7), (r"\bprintln!", 7),
        (r"\bimpl\b", 3), (r"->\s*\w+\s*\{", 2),
    ],
    "sql": [
        (r"(?is)\bselect\b.{0,120}?\bfrom\b", 5), (r"(?i)\binsert\s+into\b", 6),
        (r"(?i)\bcreate\s+table\b", 6), (r"(?i)\bgroup\s+by\b", 5),
        (r"(?i)\border\s+by\b", 3),
    ],
    "bash": [
        (r"(?m)^#!.*\b(ba)?sh\b", 8), (r"(?m)^\s*fi\s*$", 4),
        (r"(?m)^\s*done\s*$", 4), (r"\$\{\w+\}", 2), (r"\becho\s+", 3),
    ],
}

_DETECT_ORDER = list(LANG_MARKERS)


def detect_language(code):
    """按特征打分猜测语言，无法判断时返回 generic。"""
    best_lang, best_score = "generic", 0
    for lang in _DETECT_ORDER:
        score = 0
        for pattern, weight in LANG_MARKERS[lang]:
            hits = len(re.findall(pattern, code))
            if hits:
                score += weight + min(hits - 1, 4)
        if score > best_score:
            best_lang, best_score = lang, score
    return best_lang


def iter_code_tokens(code, spec):
    """按优先级依次产出 (类型, 起始下标, 结束下标)。"""
    keywords = spec["keywords"]
    builtins = spec["builtins"]
    line_comments = spec["line_comments"]
    blocks = spec["blocks"]
    strings = spec["strings"]
    folded = spec["case_insensitive"]

    def is_keyword(word):
        return (word.lower() if folded else word) in keywords

    def is_builtin(word):
        return (word.lower() if folded else word) in builtins

    i, n = 0, len(code)
    while i < n:
        for opener, closer in blocks:
            if code.startswith(opener, i):
                end = code.find(closer, i + len(opener))
                end = n if end < 0 else end + len(closer)
                yield "comment", i, end
                i = end
                break
        else:
            for marker in line_comments:
                if code.startswith(marker, i):
                    end = code.find("\n", i)
                    end = n if end < 0 else end
                    yield "comment", i, end
                    i = end
                    break
            else:
                for opener, closer, multi_line, escapes in strings:
                    if code.startswith(opener, i):
                        j = i + len(opener)
                        while j < n:
                            if escapes and code[j] == "\\":
                                j += 2
                                continue
                            if code.startswith(closer, j):
                                j += len(closer)
                                break
                            if code[j] == "\n" and not multi_line:
                                break
                            j += 1
                        j = min(j, n)
                        yield "string", i, j
                        i = j
                        break
                else:
                    ch = code[i]
                    if ch.isdigit() or (ch == "." and i + 1 < n and code[i + 1].isdigit()):
                        j = i + 1
                        while j < n and (code[j].isalnum() or code[j] in "._"):
                            j += 1
                        yield "number", i, j
                        i = j
                    elif ch.isalpha() or ch == "_":
                        j = i + 1
                        while j < n and (code[j].isalnum() or code[j] == "_"):
                            j += 1
                        word = code[i:j]
                        if is_keyword(word):
                            yield "keyword", i, j
                        elif word in TYPE_WORDS:
                            yield "type", i, j
                        else:
                            k = j
                            while k < n and code[k] == " ":
                                k += 1
                            if is_builtin(word) or (k < n and code[k] == "("):
                                yield "function", i, j
                        i = j
                    else:
                        i += 1


def apply_highlight(widget, code, language):
    """清空并重新给只读代码框着色。"""
    for tag in CODE_TAGS:
        widget.tag_remove(tag, "1.0", "end")
    spec = LANG_SPECS.get(language) or LANG_SPECS["generic"]
    for kind, start, end in iter_code_tokens(code, spec):
        widget.tag_add(kind, f"1.0+{start}c", f"1.0+{end}c")


def configure_code_tags(widget):
    for name, options in CODE_TAGS.items():
        widget.tag_configure(name, **options)


# ---------- 轻量动效（基于 after 的逐帧过渡） ----------
# 参考 Emil Kowalski 的 animate skill：只动颜色/透明度，不动尺寸位置；
# 入场用 ease-out，悬停变色用 ease；按钮反馈 100–160ms，弹窗 200ms 以内；
# 系统关闭「显示动画」时自动退化为瞬时切换。

def _bezier(t, p1, p2):
    return 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t ** 2 * p2 + t ** 3


def make_easing(x1, y1, x2, y2):
    """按 cubic-bezier 生成缓动函数（用二分法求解 t，不近似取点）。"""

    def ease(x):
        if x <= 0:
            return 0.0
        if x >= 1:
            return 1.0
        low, high = 0.0, 1.0
        t = x
        for _ in range(18):
            current = _bezier(t, x1, x2)
            if abs(current - x) < 1e-4:
                break
            if current < x:
                low = t
            else:
                high = t
            t = (low + high) / 2
        return _bezier(t, y1, y2)

    return ease


EASE_SOFT = make_easing(0.33, 1, 0.68, 1)  # 窗口淡入淡出（easeOutCubic）
EASE_COLOR = make_easing(0.4, 0, 0.2, 1)   # 颜色过渡（标准曲线，变化更均匀）

# 实测 Tk 的 after(8) 约 9ms 一次（≈110fps），足够密；进度按真实时间推进，
# 因此即使偶有抖动也不会出现速度突变或总时长偏移。
FRAME_MS = 8

# 宽度补间会带动整窗重新布局：实测每次改宽 + 重排约 9ms（短内容）到 17ms（超长代码），
# 因此帧间隔取 16ms，实际帧率约 50~80fps；时长略放宽以补足帧数，仍控制在 300ms 内。
WIDTH_FRAME_MS = 16


def system_animations_enabled():
    """读取 Windows「在 Windows 中显示动画」设置，关闭时不播放动效。"""
    try:
        import ctypes

        enabled = ctypes.c_int(1)
        spi_get_client_area_animation = 0x1042
        ok = ctypes.windll.user32.SystemParametersInfoW(
            spi_get_client_area_animation, 0, ctypes.byref(enabled), 0
        )
        return bool(enabled.value) if ok else True
    except Exception:
        return True


class Motion:
    """颜色与窗口透明度的补间。"""

    def __init__(self):
        self.enabled = system_animations_enabled()
        self._jobs = {}
        self._widths = {}

    def _cancel(self, key):
        entry = self._jobs.pop(key, None)
        if entry is None:
            return
        widget, job = entry
        try:
            widget.after_cancel(job)
        except Exception:
            pass

    def set(self, widget, option, value):
        """立即设值并取消该属性上未完成的过渡。"""
        self._cancel((str(widget), option))
        widget.configure(**{option: value})

    @staticmethod
    def _next_delay(due, now, step_ms=FRAME_MS):
        """累积节拍排下一帧；明显迟到时重新起拍，避免紧跟着补一帧造成忽快忽慢。"""
        step_s = step_ms / 1000.0
        due += step_s
        if due < now + step_s * 0.5:
            due = now + step_s
        return due, max(1, int(round((due - now) * 1000)))

    def _schedule(self, key, widget, delay, step):
        self._jobs[key] = (widget, widget.after(delay, step))

    def color(self, widget, option, target, duration=150, easing=EASE_COLOR, key=None):
        """颜色补间。只用于重绘成本低的属性（文字色、按钮底色）。"""
        key = key or (str(widget), option)
        self._cancel(key)
        if not self.enabled or duration <= 0:
            widget.configure(**{option: target})
            return
        try:
            start = widget.winfo_rgb(widget.cget(option))
            end = widget.winfo_rgb(target)
        except tk.TclError:
            return
        if start == end:
            return
        begin = time.perf_counter()
        total = duration / 1000.0
        applied = [None]
        pacing = {"due": begin + FRAME_MS / 1000.0}

        def step():
            if not widget.winfo_exists():
                self._jobs.pop(key, None)
                return
            now = time.perf_counter()
            progress = min(1.0, (now - begin) / total)
            eased = easing(progress)
            rgb = tuple(
                min(255, max(0, int((s + (e - s) * eased) / 257 + 0.5)))
                for s, e in zip(start, end)
            )
            value = "#%02x%02x%02x" % rgb
            if value != applied[0]:  # 颜色确实变了才重绘，减少无谓刷新
                widget.configure(**{option: value})
                applied[0] = value
            if progress < 1.0:
                pacing["due"], delay = self._next_delay(pacing["due"], now)
                self._schedule(key, widget, delay, step)
            else:
                if applied[0] != target:  # 收尾精确到目标值
                    widget.configure(**{option: target})
                self._jobs.pop(key, None)

        self._schedule(key, widget, FRAME_MS, step)

    def button_states(self, button, normal_bg, hover_bg, focus_bg, duration=140):
        """按钮的悬停与键盘焦点反馈：只改底色，不画任何边框。

        悬停优先于焦点；离开后若仍持有焦点，则回落到焦点底色，
        这样 Tab 键导航时能看出当前停在哪个按钮上。
        """
        button.configure(takefocus=True)
        state = {"hover": False, "focus": False}

        def apply():
            if state["hover"]:
                shade = hover_bg
            elif state["focus"]:
                shade = focus_bg
            else:
                shade = normal_bg
            self.color(button, "bg", shade, duration, EASE_COLOR)

        def on_enter(_event):
            if str(button.cget("state")) == "disabled":
                return
            state["hover"] = True
            apply()

        def on_leave(_event):
            state["hover"] = False
            apply()

        def on_focus(_event):
            state["focus"] = True
            apply()

        def on_blur(_event):
            state["focus"] = False
            apply()

        button.bind("<Enter>", on_enter, add="+")
        button.bind("<Leave>", on_leave, add="+")
        button.bind("<FocusIn>", on_focus, add="+")
        button.bind("<FocusOut>", on_blur, add="+")

    def width(self, widget, target, duration=180, easing=EASE_SOFT, on_done=None, key=None):
        """固定宽度补间（像素），用于侧栏收起/展开。

        宽度变化会带动整窗重排，因此用 WIDTH_FRAME_MS 的较小密度；
        进度仍按真实时间推进，天然支持动画中途反向（从当前实际宽度继续）。
        """
        key = key or (str(widget), "width")
        start = self._widths.get(key)
        if start is None:
            try:
                start = widget.winfo_width()
            except tk.TclError:
                start = target
            if start <= 1:  # 还没完成首次布局时，退回配置的宽度，避免从 1px 起跳
                try:
                    start = int(widget.cget("width"))
                except (tk.TclError, ValueError):
                    start = target
        self._cancel(key)
        self._widths[key] = start

        def finish():
            widget.configure(width=target)
            self._widths[key] = target
            if on_done:
                on_done()

        if start == target:
            finish()
            return
        if not self.enabled or duration <= 0:
            finish()
            return
        begin = time.perf_counter()
        total = duration / 1000.0
        pacing = {"due": begin + WIDTH_FRAME_MS / 1000.0}
        applied = [start]

        def step():
            if not widget.winfo_exists():
                self._jobs.pop(key, None)
                return
            now = time.perf_counter()
            progress = min(1.0, (now - begin) / total)
            eased = easing(progress)
            value = int(round(start + (target - start) * eased))
            if value != applied[0]:
                widget.configure(width=value)
                self._widths[key] = applied[0] = value
            if progress < 1.0:
                pacing["due"], delay = self._next_delay(
                    pacing["due"], now, WIDTH_FRAME_MS
                )
                self._schedule(key, widget, delay, step)
            else:
                self._jobs.pop(key, None)
                finish()

        self._schedule(key, widget, WIDTH_FRAME_MS, step)

    def fade_window(self, window, start, end, duration=220, easing=EASE_SOFT, on_done=None):
        if not self.enabled or duration <= 0:
            try:
                window.attributes("-alpha", end)
            except tk.TclError:
                pass
            if on_done:
                on_done()
            return
        begin = time.perf_counter()
        total = duration / 1000.0
        pacing = {"due": begin + FRAME_MS / 1000.0}
        applied = [None]

        def apply_alpha(value):
            value = max(0.0, min(1.0, value))
            if applied[0] is not None and abs(value - applied[0]) < 0.0005:
                return True  # 变化微小则跳过，避免无谓的窗口属性写入
            try:
                window.attributes("-alpha", value)
                applied[0] = value
                return True
            except tk.TclError:
                return False

        def step():
            if not window.winfo_exists():
                return
            now = time.perf_counter()
            progress = min(1.0, (now - begin) / total)
            alpha = start + (end - start) * easing(progress)
            if not apply_alpha(alpha):
                return
            if progress < 1.0:
                pacing["due"], delay = self._next_delay(pacing["due"], now)
                window.after(delay, step)
            else:
                apply_alpha(end)
                if on_done:
                    on_done()

        if not apply_alpha(start):
            if on_done:
                on_done()
            return
        window.after(FRAME_MS, step)


motion = Motion()


def migrate_legacy_database():
    """新位置还没有库时，把旧位置（%APPDATA%）的整库复制过来。

    用 SQLite 备份接口复制，记录、思路、字号设置等所有表一并搬迁；
    复制失败会清掉半成品并返回 False，下次启动可重试，旧文件始终保留。
    """
    if os.path.exists(DB_PATH) or not os.path.exists(LEGACY_DB_PATH):
        return True
    try:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        source = sqlite3.connect(LEGACY_DB_PATH)
        try:
            target = sqlite3.connect(DB_PATH)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
        return True
    except (sqlite3.Error, OSError):
        if os.path.exists(DB_PATH):
            try:
                os.remove(DB_PATH)
            except OSError:
                pass
        return False


class Store:
    """SQLite 存储层。"""

    def __init__(self, path):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS algorithms (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                code       TEXT NOT NULL,
                created_at TEXT NOT NULL,
                language   TEXT,
                idea       TEXT
            )
            """
        )
        columns = [row[1] for row in self.conn.execute("PRAGMA table_info(algorithms)")]
        if "language" not in columns:  # 兼容旧版本数据库
            self.conn.execute("ALTER TABLE algorithms ADD COLUMN language TEXT")
        if "idea" not in columns:  # 旧记录补列，思路留空即可
            self.conn.execute("ALTER TABLE algorithms ADD COLUMN idea TEXT")
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        # 题目图片：与 algorithms 一对多；文件名指向 attachments/<算法id>/ 下的文件
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS images (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                algorithm_id INTEGER NOT NULL,
                filename     TEXT NOT NULL,
                sort_order   INTEGER NOT NULL DEFAULT 0,
                created_at   TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def all_records(self):
        """按添加时间正序返回，最早的排在最前。"""
        return self.conn.execute(
            "SELECT id, name, code, created_at, language, idea FROM algorithms "
            "ORDER BY created_at ASC, id ASC"
        ).fetchall()

    def add(self, name, code, language="generic", idea=""):
        created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur = self.conn.execute(
            "INSERT INTO algorithms (name, code, created_at, language, idea) "
            "VALUES (?, ?, ?, ?, ?)",
            (name, code, created_at, language, idea),
        )
        self.conn.commit()
        return cur.lastrowid

    def update(self, record_id, name, code, language="generic", idea=""):
        """更新名称/代码/语言/思路，添加时间保持原值，列表顺序不变。"""
        self.conn.execute(
            "UPDATE algorithms SET name = ?, code = ?, language = ?, idea = ? WHERE id = ?",
            (name, code, language, idea, record_id),
        )
        self.conn.commit()

    def delete(self, record_id):
        self.conn.execute("DELETE FROM images WHERE algorithm_id = ?", (record_id,))
        self.conn.execute("DELETE FROM algorithms WHERE id = ?", (record_id,))
        self.conn.commit()

    # ---------- 题目图片 ----------

    def list_images(self, record_id):
        """按添加顺序返回 (id, filename)。"""
        return self.conn.execute(
            "SELECT id, filename FROM images WHERE algorithm_id = ? "
            "ORDER BY sort_order ASC, id ASC",
            (record_id,),
        ).fetchall()

    def add_image(self, record_id, filename):
        row = self.conn.execute(
            "SELECT COALESCE(MAX(sort_order), 0) + 1 FROM images WHERE algorithm_id = ?",
            (record_id,),
        ).fetchone()
        self.conn.execute(
            "INSERT INTO images (algorithm_id, filename, sort_order, created_at) "
            "VALUES (?, ?, ?, ?)",
            (record_id, filename, row[0], datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        self.conn.commit()

    def delete_image(self, image_id):
        """删库记录并返回文件名，文件本身由调用方删除。"""
        row = self.conn.execute(
            "SELECT filename FROM images WHERE id = ?", (image_id,)
        ).fetchone()
        self.conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
        self.conn.commit()
        return row[0] if row else None

    def get_setting(self, key, default=None):
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else default

    def set_setting(self, key, value):
        self.conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
        self.conn.commit()

    def close(self):
        self.conn.close()


class AddDialog(tk.Toplevel):
    """新增 / 编辑算法弹窗。"""

    def __init__(
        self, master, title="新增算法", name="", code="", idea="",
        submit_text="保存", editing=False,
    ):
        super().__init__(master)
        self.result = None
        self.editing = editing
        self._closing = False

        self.title(title)
        self.configure(bg=BG)
        try:  # 先隐藏，等布局完成后淡入，避免出现一闪而过
            self.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.transient(master)
        self.grab_set()

        # 底部操作栏先占位，保证「保存」按钮不会被内容挤出窗口
        footer = tk.Frame(self, bg=CARD, padx=20, pady=12)
        footer.pack(side="bottom", fill="x")
        tk.Frame(self, bg=BORDER, height=1).pack(side="bottom", fill="x")
        self.save_button = tk.Button(
            footer, text=submit_text, font=UI_FONT_BOLD, relief="flat",
            bg=ACCENT, fg="white", activebackground="#1f5ae0",
            activeforeground="white", cursor="hand2", padx=26, pady=7,
            command=self.save,
        )
        self.save_button.pack(side="right")
        strip_border(self.save_button)
        self.cancel_button = tk.Button(
            footer, text="取消", font=UI_FONT, relief="flat",
            bg="#eceef2", fg=TEXT_MAIN, activebackground="#e2e5ea",
            cursor="hand2", padx=20, pady=7, command=self.close,
        )
        self.cancel_button.pack(side="right", padx=(0, 10))
        strip_border(self.cancel_button)
        motion.button_states(self.save_button, ACCENT, "#1f5ae0", "#1a52db")
        motion.button_states(self.cancel_button, "#eceef2", "#e2e5ea", "#dfe3e9")
        tk.Label(
            footer,
            text="保存后重新识别语言并刷新列表" if self.editing else "保存后自动加入左侧列表",
            bg=CARD, fg=TEXT_SUB, font=UI_FONT,
        ).pack(side="left")

        body = tk.Frame(self, bg=BG, padx=20, pady=16)
        body.pack(fill="both", expand=True)

        tk.Label(body, text="算法名称", bg=BG, fg=TEXT_SUB, font=UI_FONT).pack(anchor="w")
        self.name_var = tk.StringVar(value=name)
        self.name_field = tk.Frame(body, bg=BORDER, padx=1, pady=1)
        self.name_field.pack(fill="x", pady=(6, 14))
        entry = tk.Entry(
            self.name_field,
            textvariable=self.name_var,
            font=UI_FONT,
            bg=CARD,
            fg=TEXT_MAIN,
            insertbackground=TEXT_MAIN,
        )
        strip_border(entry)
        entry.pack(fill="x", ipady=6)
        entry.bind(  # 焦点提示：外框变主题色
            "<FocusIn>", lambda _e: motion.color(self.name_field, "bg", ACCENT, 140, EASE_COLOR), add="+"
        )
        entry.bind(
            "<FocusOut>", lambda _e: motion.color(self.name_field, "bg", BORDER, 140, EASE_COLOR), add="+"
        )

        tk.Label(body, text="代码", bg=BG, fg=TEXT_SUB, font=UI_FONT).pack(anchor="w")
        code_box = tk.Frame(body, bg=BORDER, padx=1, pady=1)
        code_box.pack(fill="both", expand=True, pady=(6, 14))
        self.code_text = tk.Text(
            code_box,
            font=CODE_FONT,
            bg=CARD,
            fg=TEXT_MAIN,
            insertbackground=TEXT_MAIN,
            relief="flat",
            undo=True,
            wrap="none",
            height=9,
            width=60,
            padx=10,
            pady=8,
            highlightthickness=0,  # 外框由 code_box 提供，避免叠加黑框
            borderwidth=0,
        )
        self.code_text.pack(side="left", fill="both", expand=True)
        y_scroll = tk.Scrollbar(code_box, command=self.code_text.yview)
        y_scroll.pack(side="right", fill="y")
        self.code_text.configure(yscrollcommand=y_scroll.set)
        if code:
            self.code_text.insert("1.0", code)

        tk.Label(body, text="思路", bg=BG, fg=TEXT_SUB, font=UI_FONT).pack(anchor="w")
        idea_box = tk.Frame(body, bg=BORDER, padx=1, pady=1)
        idea_box.pack(fill="x", pady=(6, 0))
        self.idea_text = tk.Text(
            idea_box,
            font=UI_FONT,
            bg=CARD,
            fg=TEXT_MAIN,
            insertbackground=TEXT_MAIN,
            relief="flat",
            undo=True,
            wrap="word",
            height=6,
            width=60,
            padx=10,
            pady=8,
            highlightthickness=0,
            borderwidth=0,
        )
        self.idea_text.pack(side="left", fill="both", expand=True)
        idea_scroll = tk.Scrollbar(idea_box, command=self.idea_text.yview)
        idea_scroll.pack(side="right", fill="y")
        self.idea_text.configure(yscrollcommand=idea_scroll.set)
        if idea:
            self.idea_text.insert("1.0", idea)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<Control-s>", lambda _e: self.save())
        entry.focus_set()
        entry.select_range(0, "end")
        self._fit(master)
        self.update_idletasks()
        motion.fade_window(self, 0.0, 1.0, 220)

    def _fit(self, master):
        """按内容与系统 DPI 计算窗口尺寸，保证底部按钮始终可见，并居中于主窗口。"""
        self.update_idletasks()
        scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        self.minsize(int(480 * scale), int(400 * scale))
        width = min(max(self.winfo_reqwidth(), int(700 * scale)), screen_w - 80)
        height = min(max(self.winfo_reqheight(), int(520 * scale)), screen_h - 100)
        x = master.winfo_rootx() + (master.winfo_width() - width) // 2
        y = master.winfo_rooty() + (master.winfo_height() - height) // 2
        x = max(0, min(x, screen_w - width))
        y = max(0, min(y, screen_h - height))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def save(self):
        name = self.name_var.get().strip()
        code = self.code_text.get("1.0", "end-1c")
        idea = self.idea_text.get("1.0", "end-1c").strip()
        if not name:
            messagebox.showwarning("提示", "请填写算法名称。", parent=self)
            return
        if not code.strip():
            messagebox.showwarning("提示", "请粘贴代码。", parent=self)
            return
        self.result = (name, code, idea)
        self.close()

    def close(self):
        """淡出后关闭（重复触发只执行一次）。"""
        if self._closing:
            return
        self._closing = True
        motion.fade_window(self, 1.0, 0.0, 150, on_done=self.destroy)


class ImageViewer(tk.Toplevel):
    """题目图片查看器：滚轮缩放、拖拽平移、左右键在多图间切换。"""

    MIN_SCALE = 0.05
    MAX_SCALE = 10.0
    VIEWER_BG = "#202124"
    VIEWER_SUB = "#9aa0a6"

    def __init__(self, master, paths, index=0):
        super().__init__(master)
        self.paths = paths
        self.index = index
        self.scale = 1.0
        self._image = None
        self._photo = None

        self.title("题目图片")
        self.configure(bg=self.VIEWER_BG)
        width = min(960, self.winfo_screenwidth() - 80)
        height = min(720, self.winfo_screenheight() - 100)
        self.geometry(f"{width}x{height}")
        self.transient(master)

        head = tk.Frame(self, bg=self.VIEWER_BG, padx=12, pady=8)
        head.pack(fill="x")
        self.counter = tk.Label(
            head, text="", bg=self.VIEWER_BG, fg=self.VIEWER_SUB, font=UI_FONT,
        )
        self.counter.pack(side="left")
        tk.Label(
            head, text="滚轮缩放 · 拖动平移 · ← → 切换 · Esc 关闭",
            bg=self.VIEWER_BG, fg=self.VIEWER_SUB, font=("Microsoft YaHei UI", 9),
        ).pack(side="left", padx=16)
        close_button = tk.Button(
            head, text="✕ 关闭", font=UI_FONT, relief="flat",
            bg="#3c4043", fg="#e8eaed", activebackground="#4a4e52",
            activeforeground="#ffffff", cursor="hand2", padx=10, pady=2,
            command=self.destroy,
        )
        close_button.pack(side="right")
        strip_border(close_button)

        self.canvas = tk.Canvas(
            self, bg=self.VIEWER_BG, highlightthickness=0, borderwidth=0,
            cursor="fleur",
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<ButtonPress-1>", lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind("<B1-Motion>", lambda e: self.canvas.scan_dragto(e.x, e.y, gain=1))
        self.bind("<Left>", lambda _e: self._step(-1))
        self.bind("<Right>", lambda _e: self._step(1))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        self._show()
        # 首帧画布尚无真实尺寸，布局完成后再按窗口大小重新适配
        self.after(50, self._fit)

    def _show(self):
        self._image = Image.open(self.paths[self.index])
        self._fit()
        self.counter.configure(
            text=f"{self.index + 1} / {len(self.paths)}　"
            f"{os.path.basename(self.paths[self.index])}"
        )

    def _fit(self):
        """缩放到能完整放进窗口；小图保持原始尺寸不放大。"""
        if self._image is None:
            return
        iw, ih = self._image.size
        w = max(self.canvas.winfo_width(), 200)
        h = max(self.canvas.winfo_height(), 160)
        self.scale = min(1.0, max((w - 40) / iw, 0.01), max((h - 40) / ih, 0.01))
        self._render()

    def _render(self):
        iw, ih = self._image.size
        size = (max(1, int(iw * self.scale)), max(1, int(ih * self.scale)))
        resized = self._image.resize(size, Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(resized)
        self.canvas.delete("all")
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        self.canvas.create_image(w // 2, h // 2, image=self._photo, anchor="center")
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_wheel(self, event):
        factor = 1.15 if event.delta > 0 else 1 / 1.15
        new_scale = max(self.MIN_SCALE, min(self.MAX_SCALE, self.scale * factor))
        if new_scale != self.scale:
            self.scale = new_scale
            self._render()
        return "break"

    def _step(self, delta):
        if len(self.paths) < 2:
            return
        self.index = (self.index + delta) % len(self.paths)
        self._show()


class AlgoApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.store = Store(DB_PATH)
        self.records = []
        self.current_id = None
        self._hover_index = None
        self.left_collapsed = False
        self.idea_collapsed = False
        self.img_collapsed = self.store.get_setting(IMG_PANEL_KEY, "0") == "1"
        self.img_rows = []
        self.img_paths = []
        self._thumb_refs = {}  # 缩略图 PhotoImage 缓存，防 GC 回收
        self.code_font_size = self._load_font_size(
            CODE_FONT_KEY, CODE_FONT_SIZE_DEFAULT, CODE_FONT_SIZE_MIN, CODE_FONT_SIZE_MAX
        )
        self.idea_font_size = self._load_font_size(
            IDEA_FONT_KEY, IDEA_FONT_SIZE_DEFAULT, IDEA_FONT_SIZE_MIN, IDEA_FONT_SIZE_MAX
        )

        self.title(APP_TITLE)
        self.configure(bg=BG)
        scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        width = min(int(1400 * scale), self.winfo_screenwidth() - 60)
        height = min(int(660 * scale), self.winfo_screenheight() - 90)
        self.geometry(f"{width}x{height}")
        # 四列（列表+代码+思路+题目）全开时也要给代码区留出可读宽度
        self.minsize(
            min(int(1240 * scale), self.winfo_screenwidth() - 60), int(500 * scale)
        )

        self._build_ui()
        self._reload()
        # 剪贴板截图直接粘贴到当前算法的题目栏；文本编辑框里保持原生粘贴
        self.bind_all("<Control-v>", self._on_paste, add="+")
        if self.img_collapsed:  # 记忆上次的收起状态（与思路栏互相独立）
            self.img_panel.configure(width=COLLAPSED_WIDTH)
            self.img_toggle.configure(text="◀")
            self._hide_img_content()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- 界面 ----------

    def _build_ui(self):
        header = tk.Frame(self, bg=CARD, padx=20, pady=14)
        header.pack(fill="x")
        tk.Label(header, text=APP_TITLE, bg=CARD, fg=TEXT_MAIN, font=TITLE_FONT).pack(side="left")
        self.add_button = tk.Button(
            header, text="＋ 新增算法", font=UI_FONT_BOLD, relief="flat",
            bg=ACCENT, fg="white", activebackground="#1f5ae0",
            activeforeground="white", cursor="hand2", padx=14, pady=6,
            command=self.open_add_dialog,
        )
        self.add_button.pack(side="right")
        strip_border(self.add_button)
        motion.button_states(self.add_button, ACCENT, "#1f5ae0", "#1a52db")
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")

        self.status = tk.Label(
            self, text="", bg=BG, fg=TEXT_SUB, font=("Microsoft YaHei UI", 9),
            anchor="w", padx=16, pady=6,
        )
        self.status.pack(side="bottom", fill="x")

        body = tk.Frame(self, bg=BG, padx=14, pady=14)
        body.pack(fill="both", expand=True)

        # 左侧：算法列表，可收起成窄条（只留折叠按钮）
        self.left_panel = left = tk.Frame(body, bg=SIDEBAR_BG, width=LEFT_WIDTH)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        self.left_head = left_head = tk.Frame(left, bg=SIDEBAR_BG)
        left_head.pack(fill="x")
        self.left_title = tk.Label(
            left_head, text="算法列表", bg=SIDEBAR_BG, fg=SIDEBAR_MUTED, font=UI_FONT,
            anchor="w", padx=14, pady=10,
        )
        self.left_title.pack(side="left", fill="x", expand=True)
        self.left_toggle = self._make_toggle(
            left_head, "◀", SIDEBAR_BG, SIDEBAR_HOVER, SIDEBAR_SELECT,
            SIDEBAR_MUTED, SIDEBAR_TEXT, self._toggle_left_panel,
        )
        self.left_toggle.pack(side="right", padx=(0, 6))

        self.list_area = list_area = tk.Frame(left, bg=SIDEBAR_BG)
        list_area.pack(fill="both", expand=True, padx=(8, 4), pady=(0, 8))
        self.listbox = tk.Listbox(
            list_area,
            font=UI_FONT,
            bg=SIDEBAR_BG,
            fg=SIDEBAR_TEXT,
            relief="flat",
            borderwidth=0,
            activestyle="none",
            exportselection=False,
            selectbackground=SIDEBAR_SELECT,
            selectforeground=SIDEBAR_SELECT_FG,
            cursor="hand2",
        )
        self.listbox.pack(side="left", fill="both", expand=True)
        strip_border(self.listbox)
        y_scroll = tk.Scrollbar(list_area, command=self.listbox.yview)
        y_scroll.pack(side="right", fill="y")
        self.listbox.configure(yscrollcommand=y_scroll.set)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        self.listbox.bind("<Motion>", self._on_list_motion)
        self.listbox.bind("<Leave>", lambda _e: self._set_hover(None))

        tk.Frame(body, bg=SIDEBAR_BG, width=14).pack(side="left")

        # 最右侧：题目图片栏，独立收起（与思路栏互不影响）
        self.img_panel = img_panel = tk.Frame(body, bg=CARD, width=IMG_WIDTH)
        img_panel.pack(side="right", fill="y")
        img_panel.pack_propagate(False)
        self.img_head = img_head = tk.Frame(img_panel, bg=CARD)
        img_head.pack(fill="x")
        self.img_toggle = self._make_toggle(
            img_head, "▶", CARD, "#eceef2", "#dfe3e9",
            TEXT_SUB, TEXT_MAIN, self._toggle_img_panel,
        )
        self.img_toggle.pack(side="left", padx=(8, 0))
        self.img_title = tk.Label(
            img_head, text="题目", bg=CARD, fg=TEXT_MAIN, font=UI_FONT_BOLD,
            anchor="w", padx=8, pady=12,
        )
        self.img_title.pack(side="left", fill="x", expand=True)

        # 底部固定「添加」区，内容多时不会被缩略图挤出面板
        self.img_add_area = img_add_area = tk.Frame(img_panel, bg=CARD, padx=14, pady=12)
        img_add_area.pack(side="bottom", fill="x")
        self.img_add_button = tk.Button(
            img_add_area, text="＋ 添加图片", font=UI_FONT, relief="flat",
            bg="#eceef2", fg=TEXT_MAIN, activebackground="#e2e5ea",
            cursor="hand2", padx=12, pady=5, command=self.add_images_dialog,
        )
        self.img_add_button.pack(fill="x")
        strip_border(self.img_add_button)
        motion.button_states(self.img_add_button, "#eceef2", "#e2e5ea", "#dfe3e9")
        tk.Label(
            img_add_area, text="或直接 Ctrl+V 粘贴截图", bg=CARD, fg=TEXT_SUB,
            font=("Microsoft YaHei UI", 9), anchor="w",
        ).pack(anchor="w", pady=(6, 0))

        # 缩略图流：Canvas + 内嵌 Frame 实现纵向滚动
        self.img_area = img_area = tk.Frame(img_panel, bg=CARD)
        img_area.pack(fill="both", expand=True, padx=(14, 6), pady=(0, 12))
        self.img_canvas = tk.Canvas(
            img_area, bg=CARD, highlightthickness=0, borderwidth=0,
        )
        self.img_canvas.pack(side="left", fill="both", expand=True)
        img_scroll = tk.Scrollbar(img_area, command=self.img_canvas.yview)
        img_scroll.pack(side="right", fill="y")
        self.img_canvas.configure(yscrollcommand=img_scroll.set)
        self.img_list = tk.Frame(self.img_canvas, bg=CARD)
        self._img_window = self.img_canvas.create_window(
            (0, 0), window=self.img_list, anchor="nw",
        )
        self.img_list.bind(
            "<Configure>",
            lambda _e: self.img_canvas.configure(
                scrollregion=self.img_canvas.bbox("all")
            ),
        )
        self.img_canvas.bind("<Configure>", self._on_img_canvas_resize)
        self.img_canvas.bind("<MouseWheel>", self._on_img_wheel)

        tk.Frame(body, bg=BG, width=14).pack(side="right")

        # 右侧：思路，可收起成窄条
        self.idea_panel = idea_panel = tk.Frame(body, bg=CARD, width=IDEA_WIDTH)
        idea_panel.pack(side="right", fill="y")
        idea_panel.pack_propagate(False)
        self.idea_head = idea_head = tk.Frame(idea_panel, bg=CARD)
        idea_head.pack(fill="x")
        self.idea_toggle = self._make_toggle(
            idea_head, "▶", CARD, "#eceef2", "#dfe3e9",
            TEXT_SUB, TEXT_MAIN, self._toggle_idea_panel,
        )
        self.idea_toggle.pack(side="left", padx=(8, 0))
        self.idea_title = tk.Label(
            idea_head, text="思路", bg=CARD, fg=TEXT_MAIN, font=UI_FONT_BOLD,
            anchor="w", padx=8, pady=12,
        )
        self.idea_title.pack(side="left", fill="x", expand=True)
        tk.Frame(body, bg=BG, width=14).pack(side="right")

        self.idea_area = idea_area = tk.Frame(idea_panel, bg=CARD)
        idea_area.pack(fill="both", expand=True, padx=(14, 6), pady=(0, 12))
        self.idea_text = tk.Text(
            idea_area,
            font=(UI_FONT[0], self.idea_font_size),
            bg=CARD,
            fg=TEXT_MAIN,
            relief="flat",
            wrap="word",
            state="disabled",
            padx=2,
            pady=2,
            cursor="arrow",
            highlightthickness=0,
            borderwidth=0,
        )
        self.idea_text.pack(side="left", fill="both", expand=True)
        idea_scroll = tk.Scrollbar(idea_area, command=self.idea_text.yview)
        idea_scroll.pack(side="right", fill="y")
        self.idea_text.configure(yscrollcommand=idea_scroll.set)

        right = tk.Frame(body, bg=CARD)
        right.pack(side="left", fill="both", expand=True)

        info = tk.Frame(right, bg=CARD, padx=18, pady=12)
        info.pack(fill="x")
        self.delete_button = tk.Button(
            info, text="删除", font=UI_FONT, relief="flat",
            bg="#fdecec", fg="#c0392b", activebackground="#f9dcdc",
            activeforeground="#a93226", disabledforeground="#c3a5a2",
            cursor="hand2", padx=16, pady=5,
            command=self.delete_current, state="disabled",
        )
        self.delete_button.pack(side="right", padx=(8, 0))
        self.edit_button = tk.Button(
            info, text="编辑", font=UI_FONT, relief="flat",
            bg="#eceef2", fg=TEXT_MAIN, activebackground="#e2e5ea",
            disabledforeground="#a8adb4", cursor="hand2", padx=16, pady=5,
            command=self.edit_current, state="disabled",
        )
        self.edit_button.pack(side="right")
        strip_border(self.edit_button)
        strip_border(self.delete_button)
        motion.button_states(self.edit_button, "#eceef2", "#e2e5ea", "#dfe3e9")
        motion.button_states(self.delete_button, "#fdecec", "#f9dcdc", "#f8d5d5")

        self.name_label = tk.Label(
            info, text="", bg=CARD, fg=TEXT_MAIN, font=("Microsoft YaHei UI", 13, "bold"),
            anchor="w", justify="left", wraplength=520,
        )
        self.name_label.pack(anchor="w")
        self.meta_label = tk.Label(
            info, text="", bg=CARD, fg=TEXT_SUB, font=UI_FONT, anchor="w",
        )
        self.meta_label.pack(anchor="w", pady=(4, 0))
        tk.Frame(right, bg=BORDER, height=1).pack(fill="x")

        code_area = tk.Frame(right, bg=CARD, padx=10, pady=10)
        code_area.pack(fill="both", expand=True)
        self.code_text = tk.Text(
            code_area,
            font=(CODE_FONT[0], self.code_font_size),
            bg=CODE_BG,
            fg=CODE_FG,
            insertbackground=CODE_FG,
            selectbackground=CODE_SELECT_BG,
            selectforeground=CODE_SELECT_FG,
            inactiveselectbackground=CODE_INACTIVE_SELECT_BG,
            relief="flat",
            wrap="none",
            padx=12,
            pady=10,
            state="disabled",
            highlightthickness=0,
            borderwidth=0,
        )
        self.code_text.pack(side="left", fill="both", expand=True)
        code_y = tk.Scrollbar(code_area, command=self.code_text.yview)
        code_y.pack(side="right", fill="y")
        code_x = tk.Scrollbar(right, orient="horizontal", command=self.code_text.xview)
        code_x.pack(fill="x")
        self.code_text.configure(yscrollcommand=code_y.set, xscrollcommand=code_x.set)
        configure_code_tags(self.code_text)
        # Ctrl + 滚轮分别缩放代码与思路的字号；不按 Ctrl 时保持默认滚动
        self.code_text.bind("<Control-MouseWheel>", self._on_code_wheel)
        self.idea_text.bind("<Control-MouseWheel>", self._on_idea_wheel)
        self.idea_area.bind("<Control-MouseWheel>", self._on_idea_wheel)

    # ---------- 代码 / 思路字号 ----------

    def _load_font_size(self, key, default, low, high):
        saved = self.store.get_setting(key)
        try:
            size = int(saved)
        except (TypeError, ValueError):
            size = default
        return max(low, min(high, size))

    @staticmethod
    def _zoom_target(event, current, low, high):
        step = 1 if event.delta > 0 else -1
        return max(low, min(high, current + step))

    def _on_code_wheel(self, event):
        size = self._zoom_target(
            event, self.code_font_size, CODE_FONT_SIZE_MIN, CODE_FONT_SIZE_MAX
        )
        if size == self.code_font_size:
            return None  # 已到上下限：把滚轮交回默认滚动，不吞事件
        self.code_font_size = size
        self.code_text.configure(font=(CODE_FONT[0], size))
        self.store.set_setting(CODE_FONT_KEY, size)
        return "break"

    def _on_idea_wheel(self, event):
        size = self._zoom_target(
            event, self.idea_font_size, IDEA_FONT_SIZE_MIN, IDEA_FONT_SIZE_MAX
        )
        if size == self.idea_font_size:
            return None
        self.idea_font_size = size
        self.idea_text.configure(font=(UI_FONT[0], size))
        self.store.set_setting(IDEA_FONT_KEY, size)
        return "break"

    def _make_toggle(self, parent, text, bg, hover, focus, fg, active_fg, command):
        """侧栏折叠按钮：无边框，只靠底色变化提示悬停与键盘焦点。"""
        button = tk.Button(
            parent, text=text, font=("Microsoft YaHei UI", 9), relief="flat",
            bg=bg, fg=fg, activebackground=hover, activeforeground=active_fg,
            cursor="hand2", padx=6, pady=2, command=command,
        )
        strip_border(button)
        motion.button_states(button, bg, hover, focus)
        return button

    def _toggle_left_panel(self):
        self.left_collapsed = not self.left_collapsed
        if self.left_collapsed:
            self.left_toggle.configure(text="▶")
            motion.width(
                self.left_panel, COLLAPSED_WIDTH, SIDEBAR_ANIM_MS,
                on_done=self._hide_left_content,
            )
        else:
            self._show_left_content()
            self.left_toggle.configure(text="◀")
            motion.width(self.left_panel, LEFT_WIDTH, SIDEBAR_ANIM_MS)

    def _hide_left_content(self):
        if not self.left_collapsed:  # 动画途中又点开时不误隐藏
            return
        self.left_title.pack_forget()
        self.list_area.pack_forget()

    def _show_left_content(self):
        if not self.left_title.winfo_manager():
            self.left_title.pack(in_=self.left_head, side="left", fill="x", expand=True)
        if not self.list_area.winfo_manager():
            self.list_area.pack(fill="both", expand=True, padx=(8, 4), pady=(0, 8))

    def _toggle_idea_panel(self):
        self.idea_collapsed = not self.idea_collapsed
        if self.idea_collapsed:
            self.idea_toggle.configure(text="◀")
            motion.width(
                self.idea_panel, COLLAPSED_WIDTH, SIDEBAR_ANIM_MS,
                on_done=self._hide_idea_content,
            )
        else:
            self._show_idea_content()
            self.idea_toggle.configure(text="▶")
            motion.width(self.idea_panel, IDEA_WIDTH, SIDEBAR_ANIM_MS)

    def _hide_idea_content(self):
        if not self.idea_collapsed:
            return
        self.idea_title.pack_forget()
        self.idea_area.pack_forget()

    def _show_idea_content(self):
        if not self.idea_title.winfo_manager():
            self.idea_title.pack(in_=self.idea_head, side="left", fill="x", expand=True)
        if not self.idea_area.winfo_manager():
            self.idea_area.pack(fill="both", expand=True, padx=(14, 6), pady=(0, 12))

    # ---------- 题目图片栏 ----------

    def _toggle_img_panel(self):
        """与思路栏各自独立：单独按钮、单独记忆状态。"""
        self.img_collapsed = not self.img_collapsed
        self.store.set_setting(IMG_PANEL_KEY, "1" if self.img_collapsed else "0")
        if self.img_collapsed:
            self.img_toggle.configure(text="◀")
            motion.width(
                self.img_panel, COLLAPSED_WIDTH, SIDEBAR_ANIM_MS,
                on_done=self._hide_img_content,
            )
        else:
            self._show_img_content()
            self.img_toggle.configure(text="▶")
            motion.width(self.img_panel, IMG_WIDTH, SIDEBAR_ANIM_MS)

    def _hide_img_content(self):
        if not self.img_collapsed:
            return
        self.img_title.pack_forget()
        self.img_area.pack_forget()
        self.img_add_area.pack_forget()

    def _show_img_content(self):
        if not self.img_title.winfo_manager():
            self.img_title.pack(in_=self.img_head, side="left", fill="x", expand=True)
        if not self.img_add_area.winfo_manager():
            # 底部区要先于内容区 pack，才能固定在面板底部
            self.img_add_area.pack(in_=self.img_panel, side="bottom", fill="x")
        if not self.img_area.winfo_manager():
            self.img_area.pack(fill="both", expand=True, padx=(14, 6), pady=(0, 12))

    def _on_img_canvas_resize(self, event):
        self.img_canvas.itemconfigure(self._img_window, width=event.width)

    def _on_img_wheel(self, event):
        self.img_canvas.yview_scroll(int(-event.delta / 120), "units")
        return "break"

    def _attach_dir(self, record_id):
        return os.path.join(ATTACH_DIR, str(record_id))

    def _load_images(self, record_id):
        self._thumb_refs.clear()
        self.img_rows = []
        self.img_paths = []
        for child in self.img_list.winfo_children():
            child.destroy()
        if not HAS_PIL:
            tk.Label(
                self.img_list, text="需要安装 Pillow 才能使用题目图片：\npip install pillow",
                bg=CARD, fg=TEXT_SUB, font=UI_FONT, justify="left",
            ).pack(anchor="w", padx=6, pady=6)
            self.img_add_button.configure(state="disabled")
            return
        self.img_add_button.configure(state="normal")
        if record_id is None:
            return
        self.img_rows = self.store.list_images(record_id)
        self.img_paths = [
            os.path.join(self._attach_dir(record_id), filename)
            for _id, filename in self.img_rows
        ]
        if not self.img_rows:
            tk.Label(
                self.img_list, text=IMG_EMPTY_HINT, bg=CARD, fg=TEXT_SUB,
                font=UI_FONT, wraplength=THUMB_WIDTH, justify="left",
            ).pack(anchor="w", padx=6, pady=6)
            return
        for index, (image_id, filename) in enumerate(self.img_rows):
            self._build_thumb_item(image_id, index, filename)

    def _build_thumb_item(self, image_id, index, filename):
        path = os.path.join(self._attach_dir(self.current_id), filename)
        frame = tk.Frame(self.img_list, bg=CARD)
        frame.pack(fill="x", pady=(0, 10))
        try:
            image = Image.open(path)
            image.thumbnail((THUMB_WIDTH, THUMB_WIDTH * 3 // 4), Image.LANCZOS)
            photo = ImageTk.PhotoImage(image)
        except Exception:  # 文件损坏或被移动：保留条目并提示
            photo = None
        if photo is None:
            label = tk.Label(
                frame, text=f"无法加载：{filename}", bg=CARD, fg=TEXT_SUB,
                font=UI_FONT, anchor="w",
            )
        else:
            self._thumb_refs[image_id] = photo
            label = tk.Label(frame, image=photo, bg=CARD, cursor="hand2")
            label.bind("<Button-1>", lambda _e, i=index: self._open_viewer(i))
        label.pack(fill="x")
        # 悬停出现 ✕ 删除钮
        del_label = tk.Label(
            frame, text="✕", font=("Microsoft YaHei UI", 9), bg="#e0443a",
            fg="white", padx=4, pady=1, cursor="hand2",
        )
        del_label.bind(
            "<Button-1>",
            lambda _e, iid=image_id, fn=filename: self._delete_image(iid, fn),
        )
        frame.bind(
            "<Enter>",
            lambda _e, dl=del_label, lb=label: dl.place(
                in_=lb, relx=1.0, y=0, anchor="ne",
            ),
        )
        frame.bind("<Leave>", lambda _e, dl=del_label: dl.place_forget())

    def _open_viewer(self, index):
        if self.img_paths:
            ImageViewer(self, self.img_paths, index)

    def _save_image_file(self, record_id, source, ext):
        """把图片存入 attachments/<算法id>/，返回文件名；重名时追加序号。"""
        folder = self._attach_dir(record_id)
        os.makedirs(folder, exist_ok=True)
        base = f"img_{int(time.time() * 1000)}"
        filename = base + ext
        counter = 1
        while os.path.exists(os.path.join(folder, filename)):
            filename = f"{base}_{counter}{ext}"
            counter += 1
        path = os.path.join(folder, filename)
        if isinstance(source, str):
            shutil.copy2(source, path)
        else:  # PIL 图像（剪贴板截图）
            source.save(path, "PNG")
        return filename

    def _import_files(self, paths):
        if self.current_id is None or not HAS_PIL:
            return
        added = 0
        for path in paths:
            ext = os.path.splitext(path)[1].lower()
            if ext not in IMG_EXTS:
                continue
            try:
                filename = self._save_image_file(self.current_id, path, ext)
            except OSError:
                continue
            self.store.add_image(self.current_id, filename)
            added += 1
        if added:
            self._load_images(self.current_id)

    def add_images_dialog(self):
        if self.current_id is None or not HAS_PIL:
            return
        paths = filedialog.askopenfilenames(
            parent=self,
            title="选择题目图片",
            filetypes=[
                ("图片文件", "*.png *.jpg *.jpeg *.gif *.bmp *.webp"),
                ("所有文件", "*.*"),
            ],
        )
        if paths:
            self._import_files(list(paths))

    def _on_paste(self, _event=None):
        """Ctrl+V：剪贴板里的截图/图片文件直接贴进当前算法的题目栏。"""
        if self.current_id is None or not HAS_PIL:
            return None
        focus = self.focus_get()
        if isinstance(focus, (tk.Entry, tk.Text)):
            # 只放行可编辑的输入框（新增/编辑弹窗的字段）；
            # 主窗口的代码区/思路栏是禁用状态的只读 Text，原生粘贴无效，不能放行
            if str(focus.cget("state")) != "disabled":
                return None
        try:
            data = ImageGrab.grabclipboard()
        except Exception:
            return None
        if isinstance(data, list):  # 剪贴板里是文件路径
            files = [p for p in data if os.path.splitext(p)[1].lower() in IMG_EXTS]
            if files:
                self._import_files(files)
                self.status.configure(text=f"已粘贴 {len(files)} 张题目图片")
                return "break"
            return None
        if data is None:
            return None
        filename = self._save_image_file(self.current_id, data, ".png")
        self.store.add_image(self.current_id, filename)
        self._load_images(self.current_id)
        self.status.configure(text="已粘贴 1 张题目图片")
        return "break"

    def _delete_image(self, image_id, filename):
        if not messagebox.askyesno(
            "删除确认", "确定删除这张题目图片吗？", parent=self, icon="warning",
        ):
            return
        self.store.delete_image(image_id)
        try:
            os.remove(os.path.join(self._attach_dir(self.current_id), filename))
        except OSError:
            pass
        self._load_images(self.current_id)

    # ---------- 数据 ----------

    def _reload(self, select_id=None):
        self.records = self.store.all_records()
        self.listbox.delete(0, "end")
        self._hover_index = None
        for row in self.records:
            self.listbox.insert("end", f"  {row[1]}")

        self.status.configure(
            text=f"共 {len(self.records)} 条记录　·　数据文件：{DB_PATH}"
        )

        if not self.records:
            self._show_placeholder("还没有记录，点击右上角「＋ 新增算法」开始添加。")
            return

        index = len(self.records) - 1
        if select_id is not None:
            for i, row in enumerate(self.records):
                if row[0] == select_id:
                    index = i
                    break
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self.listbox.see(index)
        self._show_record(self.records[index])

    def _show_placeholder(self, message):
        self.current_id = None
        self.name_label.configure(text="暂无算法")
        self.meta_label.configure(text="")
        self._set_code(message, "generic")
        self._set_idea("")
        self._load_images(None)
        self._set_record_actions_enabled(False)
        self._fade_in_detail()

    def _set_record_actions_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        self.edit_button.configure(state=state)
        self.delete_button.configure(state=state)
        if not enabled:  # 禁用时把可能残留的悬停底色复位
            motion.set(self.edit_button, "bg", "#eceef2")
            motion.set(self.edit_button, "highlightbackground", "#eceef2")
            motion.set(self.delete_button, "bg", "#fdecec")
            motion.set(self.delete_button, "highlightbackground", "#fdecec")

    def _set_code(self, content, language="generic"):
        self.code_text.configure(state="normal")
        self.code_text.delete("1.0", "end")
        self.code_text.insert("1.0", content)
        apply_highlight(self.code_text, content, language)
        self.code_text.configure(state="disabled")

    def _fade_in_detail(self):
        """内容切换后让标题区轻微淡入。

        只对文字颜色做补间（每帧重绘约 0.1ms）；代码区的底色过渡需要整块重绘
        Text（约 6ms/帧）且必然掉一帧，故不做，避免卡顿。
        """
        motion.set(self.name_label, "fg", "#8f959d")
        motion.set(self.meta_label, "fg", "#c2c6cc")
        motion.color(self.name_label, "fg", TEXT_MAIN, 200, EASE_COLOR)
        motion.color(self.meta_label, "fg", TEXT_SUB, 200, EASE_COLOR)

    def _set_idea(self, idea):
        """思路栏只读展示；为空时给灰色占位提示。"""
        idea = (idea or "").strip()
        if idea:
            text, fg = idea, TEXT_MAIN
        else:
            text, fg = IDEA_EMPTY_HINT, TEXT_SUB
        self.idea_text.configure(state="normal", fg=fg)
        self.idea_text.delete("1.0", "end")
        self.idea_text.insert("1.0", text)
        self.idea_text.configure(state="disabled")
        self.idea_text.yview_moveto(0)

    def _show_record(self, record):
        record_id, name, code, created_at, language, idea = record
        self.current_id = record_id
        self.language = language or detect_language(code)
        self.name_label.configure(text=name)
        self.meta_label.configure(
            text=f"添加时间：{created_at}　·　语言：{LANG_NAMES.get(self.language, '通用')}"
        )
        self._set_code(code, self.language)
        self._set_idea(idea)
        self._load_images(record_id)
        self._set_record_actions_enabled(True)
        self._fade_in_detail()

    # ---------- 交互 ----------

    def _on_select(self, _event=None):
        selection = self.listbox.curselection()
        if not selection:
            return
        index = selection[0]
        if index < len(self.records):
            self._show_record(self.records[index])

    def _on_list_motion(self, event):
        self._set_hover(self._row_at(event.y))

    def _row_at(self, y):
        index = self.listbox.nearest(y)
        if index < 0 or index >= self.listbox.size():
            return None
        bbox = self.listbox.bbox(index)
        if not bbox or not bbox[1] <= y <= bbox[1] + bbox[3]:
            return None
        return index

    def _set_hover(self, index):
        if index == self._hover_index:
            return
        if self._hover_index is not None and self._hover_index < self.listbox.size():
            self.listbox.itemconfigure(self._hover_index, background=SIDEBAR_BG)
        self._hover_index = index
        if index is not None:
            self.listbox.itemconfigure(index, background=SIDEBAR_HOVER)

    def open_add_dialog(self):
        dialog = AddDialog(self)
        self.wait_window(dialog)
        if dialog.result:
            name, code, idea = dialog.result
            new_id = self.store.add(name, code, detect_language(code), idea)
            self._reload(select_id=new_id)

    def _current_record(self):
        if self.current_id is None:
            return None
        for row in self.records:
            if row[0] == self.current_id:
                return row
        return None

    def edit_current(self):
        record = self._current_record()
        if record is None:
            return
        record_id, name, code, _created, _language, idea = record
        dialog = AddDialog(
            self,
            title="编辑算法",
            name=name,
            code=code,
            idea=idea or "",
            submit_text="保存修改",
            editing=True,
        )
        self.wait_window(dialog)
        if not dialog.result:
            return
        new_name, new_code, new_idea = dialog.result
        self.store.update(
            record_id, new_name, new_code, detect_language(new_code), new_idea
        )
        self._reload(select_id=record_id)

    def delete_current(self):
        record = self._current_record()
        if record is None:
            return
        record_id, name = record[0], record[1]
        if not messagebox.askyesno(
            "删除确认",
            f"确定删除「{name}」吗？\n删除后无法恢复。",
            parent=self,
            icon="warning",
        ):
            return
        position = [row[0] for row in self.records].index(record_id)
        self.store.delete(record_id)
        # 连带删除该算法的题目图片目录
        shutil.rmtree(self._attach_dir(record_id), ignore_errors=True)
        remaining = self.store.all_records()
        if not remaining:
            self._reload()
            return
        next_id = remaining[min(position, len(remaining) - 1)][0]
        self._reload(select_id=next_id)

    def _on_close(self):
        self.store.close()
        self.destroy()


def main():
    try:  # 让高 DPI 屏幕上的文字更清晰
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    migrated = migrate_legacy_database()
    window = AlgoApp()
    if not migrated:
        messagebox.showwarning(
            "数据迁移失败",
            f"未能从旧位置复制数据：\n{LEGACY_DB_PATH}\n\n"
            f"旧文件仍保留，可手动复制到：\n{DB_PATH}",
            parent=window,
        )
    window.mainloop()


if __name__ == "__main__":
    main()
