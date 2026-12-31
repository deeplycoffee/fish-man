# -*- coding: utf-8 -*-
"""
fish-man 终端版（直接跑在 VS Code 下方「终端」面板里）

用法：在 VS Code 新建一个终端，进入本目录后运行：
    python tui.py
（后端 server.py 未启动时会自动以无窗口方式在后台拉起）

纯标准库实现（msvcrt + ANSI 滚动区），支持中文输入法整段上屏、光标左右移动。
"""

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import qrterm
from emojis import merge_surrogates, resolve_face_token, POPULAR_EMOJI_LINES, POPULAR_FACE_TIPS

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

IS_WIN = sys.platform.startswith("win")
if IS_WIN:
    import ctypes
    import msvcrt

ANSI = {
    "dim": "\x1b[90m",
    "plain": "\x1b[0m",
    "green": "\x1b[92m",
    "red": "\x1b[91m",
    "yellow": "\x1b[93m",
    "cyan": "\x1b[96m",
    "purple": "\x1b[95m",
    "blue": "\x1b[94m",
}
RESET = "\x1b[0m"

SCAN_KEY_MAP = {
    59: "<F1>", 60: "<F2>", 61: "<F3>", 62: "<F4>", 63: "<F5>",
    64: "<F6>", 65: "<F7>", 66: "<F8>", 67: "<F9>", 68: "<F10>",
    133: "<F11>", 134: "<F12>",
    71: "<HOME>", 72: "<UP>", 73: "<PGUP>", 75: "<LEFT>",
    77: "<RIGHT>", 79: "<END>", 80: "<DOWN>", 81: "<PGDN>",
    83: "<DEL>", 15: "<SHIFT_TAB>",
}
VT_KEY_MAP = {
    "\x1b[A": "<UP>", "\x1b[B": "<DOWN>", "\x1b[C": "<RIGHT>", "\x1b[D": "<LEFT>",
    "\x1b[H": "<HOME>", "\x1b[F": "<END>", "\x1bOH": "<HOME>", "\x1bOF": "<END>",
    "\x1b[Z": "<SHIFT_TAB>", "\x1b[1~": "<HOME>", "\x1b[4~": "<END>",
    "\x1b[2~": "<INSERT>", "\x1b[3~": "<DEL>", "\x1b[5~": "<PGUP>", "\x1b[6~": "<PGDN>",
    "\x1bOP": "<F1>", "\x1bOQ": "<F2>", "\x1bOR": "<F3>", "\x1bOS": "<F4>",
    "\x1b[15~": "<F5>", "\x1b[17~": "<F6>", "\x1b[18~": "<F7>", "\x1b[19~": "<F8>",
    "\x1b[20~": "<F9>", "\x1b[21~": "<F10>", "\x1b[23~": "<F11>", "\x1b[24~": "<F12>",
}

FAKE_HELP = [
    "[help] 直接打字 + 回车 = 发消息；本地指令：",
    "  Tab 或 /ls   会话管理器（按最近活跃排序，未读行黄色高亮显示未读数/预览；↑↓移动、打字搜群、回车进入）",
    "  /qr          账号选择面板（免扫码切换/登录多账号，N/S 扫码新号）；/qr scan 直接扫码；/qr QQ号 直登",
    "  /login       检查登录并同步群列表与好友列表；/webui 打开 NapCat 扫码登录页",
    "  /g 关键词 消息  用群名关键词切群发消息（如 /g 摸鱼 今晚走吗），也支持群号；/p 关键词 消息 私聊",
    "  Esc          老板警戒态（假 CMD 伪装，敲命令只回假结果；输 exit 或暗号 moyu 或 Ctrl+\\ 返回聊天）",
    "  Ctrl+\\      备用键：警戒态强制解除；平时清屏阅后即焚",
    "  F2 / F3      下一个 / 上一个已添加会话（也可 /next /prev）；F4 清屏清缓存",
    "  F7 或 /blind 盲打（输入显示为 hex 数据块）；/tail 只读流；F9 或 /scene 切场景",
    "  /back [条数] 回看当前会话最近消息；/demo 本地试玩；/auto 开关空闲背景流（默认关，平时不自动刷屏）",
    "  /emoji       emoji 速查表（输入框直接打字/粘贴 emoji 也能发）",
    "  /face 名称 [附言]  发 QQ 原生小黄脸（如 /face 摸鱼、/face 笑哭 哈哈、/face 285）",
    "  /scene log   默认场景：聊天行用与周围日志完全一致的日志模板；/recall 撤回本工具刚发的上一条消息",
    "  /search 关键词  搜索本地 SQLite 历史存档；/pin [关键词] 置顶/取消置顶会话；/status 查看运行健康状态",
    "  /            输入斜杠弹出实时指令补全：↑↓ 选择，Tab 补全，Enter 执行/补全参数，Esc 收起菜单",
    "  保护群发送会要求再按一次空回车确认（防止误发大群），15 秒内有效。",
]


def c_is_exit(c):
    return c in ("exit", "exit /b", "quit")


# 输入 / 时的实时指令提示目录（按常用度排序）：(指令, 参数格式, 说明, 是否需要参数, 别名元组)
CMD_CATALOG = [
    ("/ls", "", "打开会话管理器（同 Tab，按活跃排序）", False, ("/list",)),
    ("/g", "<群关键词/群号> [消息]", "切到指定群聊；带消息则直接发到该群", True, ()),
    ("/p", "<QQ号/备注关键词> [消息]", "切到指定私聊；带消息则直接私发", True, ()),
    ("/history", "[条数]", "拉取当前会话最近聊天记录（默认15条，日志稀释）", False, ()),
    ("/face", "<表情名/编号> [附言]", "发 QQ 原生小黄脸（如 /face 摸鱼）", True, ("/f",)),
    ("/emoji", "", "emoji 速查表与热门 QQ 表情编号", False, ("/em",)),
    ("/status", "", "查看登录/后端/本地存档体积健康状态", False, ()),
    ("/search", "<关键词>", "搜索本地历史存档原文（含已撤回保留的）", True, ()),
    ("/recall", "", "撤回本工具刚发出的上一条消息", False, ()),
    ("/pin", "[关键词]", "置顶/取消置顶当前或指定会话", False, ()),
    ("/login", "", "登录检查并同步群列表与好友列表", False, ()),
    ("/qr", "[scan|序号|QQ号]", "选择已存账号免扫码登录（多账号切换）；scan 扫码", False, ("/account", "/acc")),
    ("/scene", "[log|sql|dl|err|ws|test]", "切换聊天行伪装载体（默认 log 同模板）", False, ()),
    ("/help", "", "查看全部指令与老板键说明", False, ("/h",)),
    ("/u", "[群号/QQ号]", "无参切下一个会话，带号码跳转到指定会话", True, ()),
    ("/rm", "", "把当前会话从列表移除（不退 QQ 群）", False, ()),
    ("/webui", "", "浏览器打开 NapCat WebUI 管理页", False, ()),
    ("/auto", "", "开关空闲自动背景流（默认关闭不刷屏）", False, ()),
    ("/demo", "", "本地模拟群友对话试玩（不连接 QQ）", False, ()),
    ("/blind", "", "盲打开关：输入框显示为 hex 数据块", False, ()),
    ("/tail", "", "进入只读滚动流模式（F8 进出）", False, ()),
    ("/clear", "", "清屏并清空后端实时队列（阅后即焚）", False, ("/cls",)),
    ("/next", "", "下一个已添加会话（同 F2）", False, ()),
    ("/prev", "", "上一个已添加会话（同 F3）", False, ()),
    ("/back", "[条数]", "回看当前会话最近消息（同 /history）", False, ()),
    ("/img", "", "复制最近收到的图片链接到剪贴板", False, ()),
]


def compute_cmd_matches(text):
    """根据当前输入的 / 前缀返回匹配指令列表（精确 > 名称前缀 > 别名匹配）。纯函数便于单测。"""
    q = str(text or "").strip().lower()
    if not q.startswith("/"):
        return []
    scored = []
    for order, (name, usage, desc, takes_arg, aliases) in enumerate(CMD_CATALOG):
        nl = name.lower()
        al = [a.lower() for a in aliases]
        if nl == q:
            sc = 0
        elif nl.startswith(q):
            sc = 1
        elif q in al:
            sc = 2
        elif any(a.startswith(q) for a in al):
            sc = 3
        else:
            continue
        scored.append((sc, order, len(nl), {
            "cmd": name, "usage": usage, "desc": desc, "takes_arg": takes_arg,
        }))
    scored.sort(key=lambda x: (x[0], x[3]["cmd"] == q, x[1], x[2]))
    return [x[3] for x in scored]


def char_w(ch):
    if ch in ("\u200d", "\ufe0f") or unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def wrap_w(s, max_w):
    """按终端显示宽度把长字符串切成多段（适配宽字符 emoji），保证每段宽度 <= max_w。"""
    s = str(s or "")
    if text_w(s) <= max_w:
        return [s]
    out, buf, w = [], [], 0
    for ch in s:
        cw = char_w(ch)
        if w + cw > max_w and buf:
            out.append("".join(buf))
            buf, w = ["    "], 4  # 续行缩进 4 格，像日志换行
            if w + cw > max_w:
                out.append(ch)
                buf, w = [], 0
                continue
        buf.append(ch)
        w += cw
    if buf:
        out.append("".join(buf))
    return out or [""]


def text_w(s):
    return sum(char_w(c) for c in s)


def clip_w(s, max_w):
    if max_w <= 0:
        return ""
    out, w = [], 0
    for ch in s:
        cw = char_w(ch)
        if w + cw > max_w:
            break
        out.append(ch)
        w += cw
    return "".join(out)


class InputBuffer:
    def __init__(self):
        self.buf = []
        self.pos = 0

    @property
    def text(self):
        return "".join(self.buf)

    def insert(self, ch):
        for c in ch:
            self.buf.insert(self.pos, c)
            self.pos += 1

    def backspace(self):
        if self.pos > 0:
            del self.buf[self.pos - 1]
            self.pos -= 1

    def delete(self):
        if self.pos < len(self.buf):
            del self.buf[self.pos]

    def clear(self):
        self.buf = []
        self.pos = 0

    def render_view(self, blind):
        if not blind:
            return self.text, self.pos
        # 盲打：把真实文本映射成 hex 数据块，绝不在屏幕出现原文
        raw = self.text.encode("utf-8")
        hexs = raw.hex(" ")
        return hexs, len(hexs)


class TerminalUI:
    def __init__(self, base_url):
        self.base_url = base_url.rstrip("/")
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.input_q = queue.Queue()
        self.inp = InputBuffer()
        self.menu_sel = 0          # / 指令补全菜单选中下标
        self.menu_closed = False   # 本次输入用 Esc 收起菜单后为 True，再次编辑输入自动恢复
        self._menu_drawn_h = 0     # 上一次绘制菜单占用的行数（用于高度变化时清理残影与调整滚动区）
        # 断线自愈与状态巡检状态
        self._bridge_down_notified = False
        self._heal_lock = threading.Lock()
        self._last_heal_ts = 0.0
        self._last_status_check = 0.0
        self._last_napcat_heal_ts = 0.0
        self._napcat_offline_notified = False

        self.mode = "normal"  # normal | locked | tail
        self.blind = False
        self.sessions = []
        self.active_session = -1
        self.last_seq = 0
        self.last_amb = 0
        self.amb_history = []
        self.hidden_count = 0
        self.unread = {}
        self.picker_filter = ""
        self.picker_msg = ""
        self.picker_sel = 0
        self.picker_items = []
        self.qr_lines = []
        self.qr_qwidth = 0
        self.qr_fetched_at = 0.0
        self.qr_status_text = "正在初始化二维码..."
        self.qr_refresh_requested = False
        self.qr_try_auto = False
        self.auto_login_tried = False
        self._qr_restore_uin = ""
        self.acct_items = []
        self.acct_sel = 0
        self.acct_msg = ""
        self.acct_loading = False
        self.acct_busy = False
        self.acct_meta = {}
        self.cwd = os.getcwd().replace("/", "\\")
        self.unlock_code = "moyu"
        self.page_title = "pytest - test session"
        self.cols, self.rows = 80, 24

    # ---------- HTTP ----------
    def http_get(self, path, timeout=3):
        with LOCAL_OPENER.open(self.base_url + path, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def http_get_bytes(self, path, timeout=8):
        with LOCAL_OPENER.open(self.base_url + path, timeout=timeout) as r:
            return r.read()

    def http_post(self, path, body, timeout=8):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + path, data=data,
            headers={"Content-Type": "application/json", "X-Moyu-Client": "1"},
            method="POST",
        )
        with LOCAL_OPENER.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    # ---------- ANSI 绘制（所有输出都持锁） ----------
    def ensure_ansi(self):
        if not IS_WIN:
            return
        k32 = ctypes.windll.kernel32
        h = k32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_ulong()
        if k32.GetConsoleMode(h, ctypes.byref(mode)):
            k32.SetConsoleMode(h, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING

    def size(self):
        sz = shutil.get_terminal_size((100, 30))
        return max(40, sz.columns), max(10, sz.lines)

    # ---------- / 指令实时补全菜单 ----------
    def _menu_active(self):
        if self.mode != "normal" or self.blind or self.menu_closed:
            return False
        if getattr(self, "pending_confirm", None):
            return False
        txt = self.inp.text
        if not txt.startswith("/") or len(txt) > 24:
            return False
        if " " in txt or "\t" in txt:
            return False
        return True

    def _menu_matches(self):
        if not self._menu_active():
            return []
        return compute_cmd_matches(self.inp.text)

    def _apply_menu_completion(self, item, add_space=True):
        txt = item["cmd"] + (" " if (add_space and item["takes_arg"]) else "")
        self.inp.buf = list(txt)
        self.inp.pos = len(txt)
        self.menu_sel = 0
        self.menu_closed = False

    def _build_menu_lines(self, max_w, max_items=6):
        """生成菜单各行 ANSI 字符串（未带尾部 RESET 之外自行闭合），纯字符串构造不输出终端。"""
        items = self._menu_matches()
        if not items:
            self.menu_sel = 0
            return []
        limit = max(1, int(max_items))
        self.menu_sel = max(0, min(self.menu_sel, len(items) - 1))
        start = max(0, min(self.menu_sel - limit // 2, max(0, len(items) - limit)))
        window = items[start:start + limit]
        lines = []
        cmd_col = 24  # 指令+参数列固定显示宽度（中文按 2 宽计算）
        for idx, it in enumerate(window):
            real_i = start + idx
            head = it["cmd"] + ((" " + it["usage"]) if it["usage"] else "")
            head_clip = clip_w(head, cmd_col)
            head_pad = head_clip + " " * max(0, cmd_col - text_w(head_clip))
            desc = it["desc"]
            if real_i == self.menu_sel:
                row_raw = clip_w("> " + head_pad + "  " + desc, max_w - 2)
                row_pad = row_raw + " " * max(0, (max_w - 2) - text_w(row_raw))
                lines.append("\x1b[7m\x1b[97m" + row_pad + RESET)
            else:
                h_col = clip_w(head_pad, cmd_col)
                line = "  " + h_col + "  " + "\x1b[90m" + desc + RESET
                lines.append(line)
        end = start + len(window)
        extra = f"（{start + 1}-{end}/{len(items)}）" if len(items) > limit else f"（共{len(items)}个）"
        foot = f"指令提示{extra}  ↑↓选择 Tab补全 Enter执行/补全 Esc收起"
        lines.append("\x1b[90m" + clip_w(foot, max_w) + RESET)
        return lines

    def region_top(self):
        if self.mode in ("tail", "qr"):
            return self.rows
        return max(3, self.rows - 2 - int(getattr(self, "_menu_drawn_h", 0)))

    def draw_bottom(self, force=False):
        if self.mode == "qr":
            self.draw_qr_screen()
            return
        cols, rows = self.size()
        prev_cols, prev_rows = self.cols, self.rows
        if force or (cols, rows) != (self.cols, self.rows):
            self.cols, self.rows = cols, rows
        out = []
        if self.mode != "tail":
            menu_max_items = max(2, min(6, (rows - 5) // 2))
            mlines = self._build_menu_lines(max(20, cols - 2), menu_max_items)
            menu_h = len(mlines)
            old_menu_h = int(getattr(self, "_menu_drawn_h", 0))
            top = max(3, rows - 2 - menu_h)
            sep_row = rows - 1
            in_row = rows
            # 同步滚动区底部边界（菜单出现时把滚动区收短，菜单收起后恢复）
            if force or top != self.region_top() or (cols, rows) != (prev_cols, prev_rows) or menu_h != old_menu_h:
                out.append(f"\x1b[r\x1b[1;{top}r")
            # 清理旧菜单与新菜单占用的所有行，防止高度收缩时留下残字
            for r in range(max(1, sep_row - max(old_menu_h, menu_h)), sep_row):
                out.append(f"\x1b[{r};1H\x1b[K")
            for i, mline in enumerate(mlines):
                r = sep_row - menu_h + i
                if r >= 1:
                    out.append(f"\x1b[{r};1H" + mline)
            self._menu_drawn_h = menu_h
            in_row = rows
            prompt = f"{self.cwd}> " if self.mode == "locked" else f"PS {self.cwd}> "
            prompt_color = "\x1b[0m" if self.mode == "locked" else "\x1b[93m"
            view, vpos = self.inp.render_view(self.blind)
            max_text_w = max(10, cols - text_w(prompt) - 2)
            # 如果文本过长，只显示光标附近窗口
            if text_w(view) > max_text_w:
                view = view[-max(5, max_text_w // 2):] if vpos >= len(view) else view[:max_text_w]
            view = clip_w(view, max_text_w)

            out.append(f"\x1b[{sep_row};1H\x1b[K\x1b[90m" + "-" * min(cols - 1, 120) + RESET)
            out.append(f"\x1b[{in_row};1H\x1b[K{prompt_color}{prompt}{RESET}{view}")
            cur_col = text_w(prompt) + text_w(view) + 1
            cur_col = min(cols - 1, max(1, cur_col))
            out.append(f"\x1b[{in_row};{cur_col}H")
        else:
            out.append(f"\x1b[{self.rows};1H")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    def write_lines(self, lines, force=False):
        if not lines:
            return
        with self.lock:
            top = self.region_top()
            cols = self.cols
            max_w = max(10, cols - 2)
            out = [f"\x1b[{top};1H"]
            for item in lines:
                if isinstance(item, str):
                    kind, txt = "plain", item
                else:
                    kind, txt = item.get("kind", "plain"), item.get("text", "")
                txt = txt.replace("\n", " ").replace("\r", "")
                color = ANSI.get(kind, ANSI["plain"])
                # 超长消息按显示宽度自动折行续写，绝不直接截断丢内容
                for chunk in wrap_w(txt, max_w):
                    out.append("\n\r" + color + chunk + RESET)
            sys.stdout.write("".join(out))
            self.draw_bottom(force=False)

    def wipe_screen(self, lines):
        with self.lock:
            self.cols, self.rows = self.size()
            top = self.region_top()
            out = [f"\x1b[r\x1b[2J\x1b[H\x1b[1;{top}r"]
            max_show = max(1, top - 1)
            for idx, item in enumerate(lines[:max_show]):
                kind, txt = (item if isinstance(item, dict) else {"kind": "plain", "text": item}).values()
                txt = clip_w(str(txt).replace("\n", " "), max(10, self.cols - 2))
                row = idx + 1
                out.append(f"\x1b[{row};1H\x1b[K" + ANSI.get(kind, "") + txt + RESET)
            out.append(f"\x1b[{top};1H")
            sys.stdout.write("".join(out))
            sys.stdout.flush()
            self.draw_bottom(force=True)

    def fake_boot_lines(self):
        return [
            {"kind": "dim", "text": "============================= test session starts ============================="},
            {"kind": "plain", "text": "platform win32 -- Python 3.12.4, pytest-8.2.2, pluggy-1.5.0"},
            {"kind": "dim", "text": "collected 48 items"},
            {"kind": "plain", "text": f"running: {self.fake_path_for(self.active_session)}"},
        ]

    def fake_path_for(self, idx):
        for s in self.sessions:
            if s["index"] == idx:
                return s["fake_path"]
        return "tests/test_smoke.py"

    # ---------- 模式切换 ----------
    # ---------- 全屏会话管理器 ----------
    # ---------- 全屏会话管理器 ----------
    def open_picker(self):
        """立即用本地缓存画出列表（零网络阻塞），再后台异步刷新群/好友目录。"""
        with self.lock:
            self._open_picker_local()
        threading.Thread(target=self._refresh_picker_async, args=(False,), daemon=True).start()

    def _open_picker_local(self):
        # 需在 self.lock 内调用
        if not hasattr(self, "picker_groups"):
            self.picker_groups = []
        if not hasattr(self, "picker_friends"):
            self.picker_friends = []
        self.mode = "picker"
        self.picker_filter = ""
        self.picker_sel = 0
        self.picker_msg = ""
        self.rebuild_picker_items(draw=False)
        self.draw_picker()

    def _refresh_picker_async(self, sync_login=False):
        try:
            if sync_login:
                self.http_post("/api/login", {"action": "login"}, timeout=10)
            d = self.http_get("/api/directory", timeout=4)
            groups = d.get("groups", [])
            friends = d.get("friends", [])
            sessions = d.get("sessions", self.sessions)
            with self.lock:
                self.picker_groups = groups
                self.picker_friends = friends
                self.sessions = sessions
                self.picker_msg = f"已同步 {len(groups)} 群 / {len(friends)} 好友" if sync_login else ""
                if self.mode == "picker":
                    self.rebuild_picker_items(draw=False)
                    self.draw_picker()
        except Exception:
            with self.lock:
                if self.mode == "picker" and sync_login:
                    self.picker_msg = "同步失败（本地后端无响应）"
                    self.draw_picker()

    def _local_read(self, idx):
        self.unread[idx] = 0
        for s in self.sessions:
            if s.get("index") == idx:
                s["unread"] = 0

    def rebuild_picker_items(self, draw=True):
        kw = self.picker_filter.lower()
        prev_sel_key = None
        if 0 <= self.picker_sel < len(self.picker_items):
            pit = self.picker_items[self.picker_sel]
            prev_sel_key = (pit.get("kind"), pit.get("id"))
        prev_filter = getattr(self, "_picker_last_filter", None)

        items = []
        seen_keys = set()
        for s in self.sessions:
            title = s.get("title") or self.fake_path_for(s["index"])
            key = (s["type"], s.get("id"))
            seen_keys.add(key)
            lm = s.get("last_msg") or {}
            preview = f"{lm.get('sender', '')}:{lm.get('text', '')}" if lm else ""
            lts = s.get("last_ts", 0) or 0
            if lts:
                lt = time.localtime(lts)
                tstr = time.strftime("%H:%M", lt) if time.strftime("%Y-%m-%d", lt) == time.strftime("%Y-%m-%d") else time.strftime("%m-%d", lt)
            else:
                tstr = ""
            items.append({
                "kind": s["type"], "label": title, "sub": "已添加",
                "index": s["index"], "unread": s.get("unread", self.unread.get(s["index"], 0)),
                "mentions": int(s.get("mentions") or 0),
                "pinned": bool(s.get("pinned")), "time_str": tstr,
                "preview": preview, "last_ts": lts,
                "id": s.get("id"), "fake": s.get("fake_path", ""),
            })
        for g in getattr(self, "picker_groups", []):
            if ("group", g["id"]) not in seen_keys:
                items.append({"kind": "group", "label": g["name"], "sub": f"{g.get('count', 0)}人", "id": g["id"], "index": None, "unread": 0, "mentions": 0, "preview": "", "last_ts": 0, "pinned": False, "time_str": ""})
        for u in getattr(self, "picker_friends", []):
            if ("private", u["id"]) not in seen_keys:
                items.append({"kind": "private", "label": u["name"], "sub": "好友", "id": u["id"], "index": None, "unread": 0, "mentions": 0, "preview": "", "last_ts": 0, "pinned": False, "time_str": ""})

        # 置顶在最前；其余按最近活跃时间（最后一条消息时间）倒序排列（被@的新消息本身会刷新活跃时间靠前）
        items.sort(key=lambda it: (0 if it.get("pinned") else 1, -(it.get("last_ts") or 0), -(it.get("unread") or 0)))
        filtered = [it for it in items if (not kw) or (kw in str(it["label"]).lower()) or (kw in str(it.get("preview", "")).lower())]
        self.picker_items = filtered[:200]
        self._picker_last_filter = self.picker_filter

        # 后台轮询刷新时尽量保持当前光标指向同一项，不随重排乱跳
        if prev_sel_key is not None and prev_filter == self.picker_filter:
            for i, it in enumerate(self.picker_items):
                if (it.get("kind"), it.get("id")) == prev_sel_key:
                    self.picker_sel = i
                    break
            else:
                self.picker_sel = max(0, min(self.picker_sel, max(0, len(self.picker_items) - 1)))
        else:
            self.picker_sel = max(0, min(self.picker_sel, max(0, len(self.picker_items) - 1)))
        if draw:
            self.draw_picker()

    def draw_picker(self):
        """绝对行定位逐行绘制，每行严格不超过 cols-1 显示宽度，永不折行、不留残字。"""
        with self.lock:
            cols, rows = self.size()
            cols = max(30, cols)
            rows = max(6, rows)
            max_w = max(20, cols - 2)
            out = ["\x1b[r\x1b[?25l\x1b[2J\x1b[H"]

            # 第 1 行：标题
            title = clip_w("[会话管理] 群聊与私聊窗口（直接打字筛选）", max_w)
            out.append("\x1b[1;1H\x1b[97m" + title + RESET + "\x1b[K")

            # 第 2 行：筛选条件与统计
            unread_total = sum(1 for it in self.picker_items if it.get("unread"))
            mention_total = sum(1 for it in self.picker_items if it.get("mentions"))
            stat = clip_w(f"筛选: {self.picker_filter or '(无)'}  匹配 {len(self.picker_items)} 项  未读会话 {unread_total} 个  有人@你 {mention_total} 个（置顶在前，其余按活跃排序）", max_w)
            out.append("\x1b[2;1H\x1b[90m" + stat + RESET + "\x1b[K")

            # 列表区：第 3 行到倒数第 2 行
            max_rows = max(1, rows - 3)
            start = max(0, min(self.picker_sel - max_rows // 2, max(0, len(self.picker_items) - max_rows)))
            window = self.picker_items[start:start + max_rows]

            for r in range(3, 3 + max_rows):
                out.append(f"\x1b[{r};1H\x1b[0m\x1b[K")

            if not window:
                empty_txt = "  （无匹配项。输入群号回车直接添加；按 Esc 返回聊天）"
                out.append(f"\x1b[3;1H\x1b[90m" + clip_w(empty_txt, max_w) + RESET)
            else:
                for i, it in enumerate(window):
                    real_i = start + i
                    r = 3 + i
                    tag = "群" if it["kind"] == "group" else ("私" if it["kind"] == "private" else "演")
                    has_unread = bool(it.get("unread"))
                    has_mention = bool(it.get("mentions"))
                    pin_tag = "[置顶]" if it.get("pinned") else ""
                    ur = f" [未读{it['unread']}]" if has_unread else ""
                    mt = f" [有人@你{it['mentions'] if it['mentions'] > 1 else ''}]" if has_mention else ""
                    cur = " <当前>" if it.get("index") == self.active_session else ""
                    tstr = f"  {it['time_str']}" if it.get("time_str") else ""
                    pv = f" {it['preview']}" if (has_unread or has_mention) and it.get("preview") else ""
                    line = f"[{tag}] {it['label']}{pin_tag}{mt}{ur}{cur}{tstr}{pv}"
                    row_color = "\x1b[93m" if (has_unread or has_mention) else "\x1b[0m"
                    if real_i == self.picker_sel:
                        bar = "> " + line
                        bar = clip_w(bar, max_w)
                        pad = " " * max(0, max_w - text_w(bar))
                        out.append(f"\x1b[{r};1H{row_color}\x1b[7m" + bar + pad + RESET)
                    else:
                        body = "  " + clip_w(line, max_w - 2)
                        out.append(f"\x1b[{r};1H{row_color}" + body + "\x1b[K")

            # 最后一行：操作提示与同步状态
            foot = "↑↓/Tab 移动  Enter 进入  Ctrl+R 同步  Esc 返回"
            if self.picker_msg:
                foot += " | " + self.picker_msg
            out.append(f"\x1b[{rows};1H\x1b[90m" + clip_w(foot, max_w) + RESET + "\x1b[K")
            sys.stdout.write("".join(out))
            sys.stdout.flush()

    def handle_picker_key(self, ch):
        """只处理本地状态并画图，返回需要锁外执行的动作名或 None。"""
        if ch == "<UP>" or ch == "<SHIFT_TAB>":
            if self.picker_items:
                self.picker_sel = (self.picker_sel - 1) % len(self.picker_items)
            self.draw_picker()
            return None
        if ch == "<DOWN>" or ch == "\t":
            if self.picker_items:
                self.picker_sel = (self.picker_sel + 1) % len(self.picker_items)
            self.draw_picker()
            return None
        if ch == "<PGUP>":
            self.picker_sel = max(0, self.picker_sel - 10)
            self.draw_picker()
            return None
        if ch == "<PGDN>":
            self.picker_sel = min(max(0, len(self.picker_items) - 1), self.picker_sel + 10)
            self.draw_picker()
            return None
        if ch == "\x1b":
            self.close_picker()
            return None
        if ch == "\x03":
            self.stop_event.set()
            return None
        if ch == "\x12":  # Ctrl+R 后台同步通讯录
            self.picker_msg = "正在同步通讯录..."
            self.draw_picker()
            return "picker_sync"
        if ch in ("\x08", "\x7f"):
            self.picker_filter = self.picker_filter[:-1]
            self.picker_sel = 0
            self.rebuild_picker_items(draw=False)
            self.draw_picker()
            return None
        if ch in ("\r", "\n"):
            return self.picker_choose()
        if ch.startswith("<") and ch.endswith(">"):
            return None  # 其他特殊键忽略
        if ch and ord(ch[0]) >= 32:
            self.picker_filter += ch
            self.picker_sel = 0
            self.rebuild_picker_items(draw=False)
            self.draw_picker()
        return None

    def picker_choose(self):
        """本地已有会话立即切换返回（零网络）；新群/好友返回动作交给外层锁外执行。"""
        if not self.picker_items:
            if self.picker_filter.isdigit():
                return f"picker_add_id:{self.picker_filter}"
            return None
        it = self.picker_items[self.picker_sel]
        if it.get("index") is not None:
            self.active_session = it["index"]
            self._local_read(self.active_session)
            self.close_picker()
            return "load_history"
        return f"picker_choose_id:{it['kind']}:{it['id']}"

    def close_picker(self):
        self.mode = "normal"
        sys.stdout.write("\x1b[r\x1b[?25h")
        self.cols, self.rows = self.size()
        sys.stdout.write(f"\x1b[r\x1b[1;{self.region_top()}r")
        self.wipe_screen(self.fake_boot_lines())
        self.draw_bottom(force=True)

    # ---------- 多账号选择与免扫码切换（/qr 默认入口） ----------
    def enter_acct_mode(self):
        """打开账号选择面板（需在 self.lock 内或外部均可，内部自行加锁绘制）。"""
        with self.lock:
            restore_uin = getattr(self, "_qr_restore_uin", "") if self.mode == "qr" else ""
            self._qr_restore_uin = ""
            self.mode = "acct"
            self.acct_msg = "正在读取本地已存账号与 QQ 免扫码快速登录列表..."
            self.acct_loading = True
            self.acct_busy = False
            sys.stdout.write("\x1b[r\x1b[2J\x1b[H\x1b[?25l")
            sys.stdout.flush()
            self.draw_acct_screen()
        if restore_uin:
            threading.Thread(target=self._restore_prev_account_worker, args=(restore_uin,), daemon=True).start()
        threading.Thread(target=self._fetch_accounts_worker, daemon=True).start()

    def exit_acct_mode(self, msg_lines=None):
        self.mode = "normal"
        self.acct_busy = False
        self.acct_loading = False
        self.inp.clear()
        sys.stdout.write("\x1b[r\x1b[?25h")
        self.cols, self.rows = self.size()
        sys.stdout.write(f"\x1b[r\x1b[1;{self.region_top()}r")
        self.wipe_screen(self.fake_boot_lines())
        if msg_lines:
            self.write_lines(msg_lines)
        self.draw_bottom(force=True)

    def draw_acct_screen(self):
        # 需在 self.lock 内调用；绝对行定位，永不折行
        cols, rows = self.size()
        cols = max(40, cols)
        rows = max(8, rows)
        max_w = max(20, cols - 2)
        out = ["\x1b[r\x1b[?25l\x1b[2J\x1b[H"]

        title = clip_w("  [选择登录账号] 免扫码切换/登录（每个账号独立会话列表与历史存档）", max_w)
        out.append("\x1b[1;1H\x1b[97m" + title + RESET + "\x1b[K")

        meta = self.acct_meta or {}
        cur_uin = meta.get("current_uin") or ""
        if meta.get("logged_in") and cur_uin:
            online_line = f"当前在线 QQ: {cur_uin}" + ("   （切换其它在线账号时 NapCat 会自动重启一次）" if any(it.get("online") for it in self.acct_items) else "")
        else:
            online_line = "当前 QQ 状态: 未登录（直接选一个有「免扫码」标记的账号回车即可登录）"
        out.append("\x1b[2;1H\x1b[90m" + clip_w(online_line, max_w) + RESET + "\x1b[K")

        max_rows = max(1, rows - 4)
        total = len(self.acct_items)
        if total > 0:
            self.acct_sel = max(0, min(self.acct_sel, total - 1))
        start = max(0, min(self.acct_sel - max_rows // 2, max(0, total - max_rows)))
        window = self.acct_items[start:start + max_rows]

        for r in range(3, 3 + max_rows):
            out.append(f"\x1b[{r};1H\x1b[0m\x1b[K")

        if not window:
            empty_txt = "  正在加载账号..." if self.acct_loading else "  （暂无账号。按 S 扫码登录第一个 QQ，登录成功后会自动记住并出现在这里。）"
            out.append("\x1b[3;1H\x1b[90m" + clip_w(empty_txt, max_w) + RESET)
        else:
            for i, it in enumerate(window):
                real_i = start + i
                r = 3 + i
                uin = str(it.get("uin", ""))
                nick = it.get("nickname") or "(昵称登录后显示)"
                tags = []
                if it.get("online"):
                    tags.append("<当前在线>")
                tags.append("[免扫码可用]" if it.get("is_quick_login") else "[需扫码]")
                if it.get("is_default"):
                    tags.append("[默认]")
                lt = it.get("last_login") or 0
                lt_s = time.strftime("%m-%d %H:%M", time.localtime(lt)) if lt else ""
                line = f"{nick}  QQ:{uin}  " + " ".join(tags) + (f"  最近:{lt_s}" if lt_s else "")
                prefix = f"[{real_i + 1}] "
                if real_i == self.acct_sel:
                    bar = clip_w("> " + prefix + line, max_w)
                    pad = " " * max(0, max_w - text_w(bar))
                    color = "\x1b[92m" if it.get("is_quick_login") else "\x1b[93m"
                    out.append(f"\x1b[{r};1H{color}\x1b[7m" + bar + pad + RESET)
                else:
                    body = "  " + clip_w(prefix + line, max_w - 2)
                    color = "\x1b[92m" if it.get("online") else ("\x1b[0m" if it.get("is_quick_login") else "\x1b[90m")
                    out.append(f"\x1b[{r};1H{color}" + body + "\x1b[K")

        sep_r = rows - 2
        msg_color = "\x1b[93m"
        out.append(f"\x1b[{sep_r};1H\x1b[0m\x1b[K" + msg_color + clip_w("  " + (self.acct_msg or "就绪"), max_w - 1) + RESET)
        foot = "↑↓ 选择  Enter/数字1-9 免扫码登录  [S] 扫码新号/失效号  [D] 设默认自动登录  [R] 刷新  [Esc] 返回"
        out.append(f"\x1b[{rows};1H\x1b[90m" + clip_w(foot, max_w) + RESET + "\x1b[K")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    def handle_acct_key(self, ch):
        """只更新本地状态并画图，返回需要锁外执行的动作字符串或 None。"""
        if self.acct_busy:
            return None
        if ch == "<UP>" or ch == "<SHIFT_TAB>":
            if self.acct_items:
                self.acct_sel = (self.acct_sel - 1) % len(self.acct_items)
            self.draw_acct_screen()
            return None
        if ch in ("<DOWN>", "\t"):
            if self.acct_items:
                self.acct_sel = (self.acct_sel + 1) % len(self.acct_items)
            self.draw_acct_screen()
            return None
        if ch in ("\x1b", "\x1c"):
            self.exit_acct_mode()
            return None
        if ch == "\x03":
            self.stop_event.set()
            return None
        if ch in ("r", "R"):
            self.acct_loading = True
            self.acct_msg = "正在刷新账号与免扫码状态..."
            self.draw_acct_screen()
            return "acct_refresh"
        if ch in ("s", "S", "n", "N"):
            self.enter_qr_mode(try_auto=False)
            return None
        if ch in ("d", "D"):
            if self.acct_items:
                it = self.acct_items[min(self.acct_sel, len(self.acct_items) - 1)]
                return f"acct_default:{it['uin']}"
            return None
        if ch in ("\r", "\n"):
            if self.acct_items:
                it = self.acct_items[min(self.acct_sel, len(self.acct_items) - 1)]
                return f"acct_switch:{it['uin']}"
            return "acct_scan"
        if ch in "123456789" and len(ch) == 1:
            idx = int(ch) - 1
            if idx < len(self.acct_items):
                self.acct_sel = idx
                it = self.acct_items[idx]
                return f"acct_switch:{it['uin']}"
            return None
        return None

    def _fetch_accounts_worker(self):
        try:
            r = self.http_post("/api/login", {"action": "accounts"}, timeout=30)
            with self.lock:
                self.acct_items = r.get("accounts") or []
                self.acct_meta = r
                self.acct_loading = False
                if 0 <= self.acct_sel < len(self.acct_items):
                    pass
                else:
                    # 默认优先定位最近/默认的非当前在线账号，方便直接一键切换
                    pick = 0
                    for i, it in enumerate(self.acct_items):
                        if not it.get("online") and it.get("is_quick_login"):
                            pick = i
                            break
                    self.acct_sel = pick
                qn = sum(1 for x in self.acct_items if x.get("is_quick_login"))
                self.acct_msg = f"共 {len(self.acct_items)} 个账号，其中 {qn} 个可直接免扫码登录。选中后按 Enter。"
                if self.mode == "acct":
                    self.draw_acct_screen()
        except Exception as e:
            with self.lock:
                self.acct_loading = False
                self.acct_msg = f"获取账号列表失败：{str(e)[:50]}（按 R 重试，Esc 返回）"
                if self.mode == "acct":
                    self.draw_acct_screen()

    def _set_default_account_action(self, uin):
        try:
            r = self.http_post("/api/login", {"action": "set_default", "uin": uin}, timeout=10)
            with self.lock:
                for it in self.acct_items:
                    it["is_default"] = (str(it.get("uin")) == str(uin))
                self.acct_msg = f"已把 {uin} 设为默认自动登录账号（下次启动/无参恢复优先登录它）" if r.get("ok") else f"设置失败：{r.get('message', '')}"
                if self.mode == "acct":
                    self.draw_acct_screen()
        except Exception as e:
            with self.lock:
                self.acct_msg = f"设置默认账号失败：{str(e)[:40]}"
                if self.mode == "acct":
                    self.draw_acct_screen()

    def _start_acct_switch(self, uin):
        with self.lock:
            if self.acct_busy:
                return
            self.acct_busy = True
            it = next((x for x in self.acct_items if str(x.get("uin")) == str(uin)), None)
            label = f"{it.get('nickname') or ''} ({uin})" if it else str(uin)
            self.acct_msg = f"正在免扫码登录 {label}（若当前有其它号在线会自动无窗口重启 NapCat，请稍候约 10~25 秒）..."
            self.draw_acct_screen()
        threading.Thread(target=self._switch_account_worker, args=(str(uin), True), daemon=True).start()

    def _switch_account_worker(self, uin, from_acct_ui):
        try:
            r = self.http_post("/api/login", {"action": "switch", "uin": uin, "wait_sec": 35}, timeout=70)
        except Exception as e:
            r = {"ok": False, "logged_in": False, "message": f"请求本地后端超时或失败：{e}"}
        if r.get("logged_in"):
            try:
                b = self.http_get("/api/bootstrap", timeout=8)
            except Exception:
                b = {}
            with self.lock:
                self.sessions = b.get("sessions", r.get("sessions") or self.sessions)
                self.last_seq = b.get("last_seq", self.last_seq)
                self.last_amb = b.get("last_amb", self.last_amb)
                self.unread = {}
                self.picker_sel = 0
                self.picker_filter = ""
                self.active_session = self.sessions[0]["index"] if self.sessions else -1
                nick = r.get("nickname", "")
                um = r.get("uin_masked", uin)
                if r.get("already"):
                    msg = f"当前已是该账号在线：{nick} ({um})，已同步 {r.get('group_count', 0)} 个群、{r.get('friend_count', 0)} 个好友。"
                else:
                    msg = f"免扫码登录成功：{nick} ({um})！已同步 {r.get('group_count', 0)} 个群、{r.get('friend_count', 0)} 个好友，会话与历史已切到该账号独立存档。"
                if r.get("warning"):
                    msg += "（提示：" + r["warning"] + "）"
                msg += " 按 Tab 选会话即可聊天。"
                lines = [{"kind": "green", "text": "[login] " + msg}]
                if from_acct_ui and self.mode == "acct":
                    self.exit_acct_mode(lines)
                else:
                    self.wipe_screen(self.fake_boot_lines())
                    self.write_lines(lines, force=True)
                    self.draw_bottom(force=True)
        else:
            msg = r.get("message") or r.get("error") or "免扫码登录失败"
            if r.get("need_qr") and not r.get("conflict"):
                msg += "（可在账号面板按 S 扫码，或输 /qr scan 扫码）"
            with self.lock:
                self.acct_busy = False
                self.acct_msg = msg
                if from_acct_ui and self.mode == "acct":
                    self.draw_acct_screen()
                else:
                    self.write_lines([{"kind": "yellow", "text": f"[login] {msg}"}], force=True)
                    self.draw_bottom(force=True)

    def _direct_switch_worker(self, uin):
        self._switch_account_worker(str(uin), False)

    def _resolve_acct_index(self, idx_s):
        """把 /qr 2 中的 1-based 序号解析成 QQ 号（拉一次账号列表）。"""
        try:
            r = self.http_post("/api/login", {"action": "accounts"}, timeout=20)
            items = r.get("accounts") or []
            i = int(idx_s) - 1
            if 0 <= i < len(items):
                return str(items[i].get("uin") or "")
        except Exception:
            pass
        return ""

    def _print_accounts_inline(self):
        try:
            r = self.http_post("/api/login", {"action": "accounts"}, timeout=25)
            items = r.get("accounts") or []
            lines = [{"kind": "dim", "text": f"[login] 已存账号 {len(items)} 个（/qr 打开可交互选号面板，/qr 序号 或 /qr QQ号 直接免扫码登录）："}]
            for i, it in enumerate(items):
                tags = []
                if it.get("online"):
                    tags.append("<当前在线>")
                tags.append("[免扫码]" if it.get("is_quick_login") else "[需扫码]")
                if it.get("is_default"):
                    tags.append("[默认]")
                lines.append({"kind": "plain", "text": f"  {i + 1}. {it.get('nickname') or '未命名'} ({it.get('uin')}) {' '.join(tags)}"})
            if not items:
                lines.append({"kind": "yellow", "text": "  暂无保存账号，输 /qr 后按 S 扫码添加第一个账号。"})
            self.write_lines(lines, force=True)
        except Exception as e:
            self.write_lines([{"kind": "red", "text": f"[login] 获取账号列表失败：{e}"}], force=True)

    # ---------- 终端内嵌二维码登录 ----------
    def enter_qr_mode(self, try_auto=False):
        self.mode = "qr"
        self.qr_try_auto = try_auto
        self.qr_refresh_requested = True
        self.qr_fetched_at = 0.0
        self.qr_lines = []
        self._qr_restore_uin = ""
        self.qr_status_text = "正在准备全新二维码（若当前已有 QQ 在线，将自动重启 NapCat 到未登录态再出码，约 8~15 秒）..."
        sys.stdout.write("\x1b[r\x1b[2J\x1b[H\x1b[?25l")
        sys.stdout.flush()
        self.draw_qr_screen()

    def draw_qr_screen(self):
        # 需在 self.lock 内调用；严格按行裁剪，防止终端行数不足时把底部提示行顶掉
        cols, rows = self.size()
        cols = max(40, cols)
        rows = max(10, rows)
        max_w = max(20, cols - 2)
        out = ["\x1b[r\x1b[2J\x1b[H"]
        header = clip_w("  [扫码登录新账号] 手机 QQ 扫码登录（Esc 取消并恢复原账号）", max_w)
        out.append("\x1b[1;1H\x1b[97m" + header + RESET + "\x1b[K")
        # 二维码可用行区间：第 2 行到 rows-4 行（留出状态行 rows-2、提示行 rows-1、底栏 rows）
        avail = max(1, rows - 5)
        overflow_warn = ""
        if self.qr_lines:
            qh = len(self.qr_lines)
            qw = self.qr_qwidth
            top_row = 2 if qh > avail else max(2, (rows - 3 - qh) // 2 + 1)
            left_col = max(1, (cols - qw) // 2 + 1)
            for i, ln in enumerate(self.qr_lines[:avail]):
                r = top_row + i
                if r >= rows - 2:
                    break
                out.append(f"\x1b[{r};{left_col}H" + ln)
            if qh > avail:
                overflow_warn = f"二维码共需 {qh} 行，当前窗口仅 {rows} 行显示不全：请拉高 VS Code 终端面板后按 R 重绘！"
        else:
            msg_row = max(3, min(rows - 4, rows // 2))
            out.append(f"\x1b[{msg_row};2H\x1b[K\x1b[93m" + clip_w("  " + (self.qr_status_text or "正在生成二维码..."), max_w - 1) + RESET)
        sep_row = max(2, rows - 2)
        status = clip_w(self.qr_status_text, max_w - 4)
        out.append(f"\x1b[{sep_row};1H\x1b[0m\x1b[K\x1b[93m  状态: {status}" + RESET)
        hint_row = rows - 1
        hint = overflow_warn or "  [R] 换新二维码   [A] 账号列表/免扫码选号   [Esc] 取消并返回聊天"
        out.append(f"\x1b[{hint_row};1H\x1b[0m\x1b[K" + ("\x1b[91m" if overflow_warn else "\x1b[90m") + clip_w(hint, max_w) + RESET)
        out.append(f"\x1b[{rows};1H\x1b[0m\x1b[K")
        sys.stdout.write("".join(out))
        sys.stdout.flush()

    def exit_qr_mode(self, msg_lines=None):
        restore_uin = getattr(self, "_qr_restore_uin", "")
        self._qr_restore_uin = ""
        self.mode = "normal"
        self.qr_lines = []
        self.qr_fetched_at = 0.0
        self.qr_refresh_requested = False
        try:
            self.http_post("/api/login", {"action": "cancel_qr"}, timeout=2)  # 解除后端扫码独占态
        except Exception:
            pass
        sys.stdout.write("\x1b[r\x1b[?25h")
        self.cols, self.rows = self.size()
        sys.stdout.write(f"\x1b[r\x1b[1;{self.region_top()}r")
        self.wipe_screen(self.fake_boot_lines())
        if msg_lines:
            self.write_lines(msg_lines)
        if restore_uin:
            self.write_lines([{"kind": "dim", "text": f"[login] 已取消扫码，正在后台免扫码恢复之前在线的账号 {restore_uin}..."}], force=True)
            threading.Thread(target=self._restore_prev_account_worker, args=(restore_uin,), daemon=True).start()
        self.draw_bottom(force=True)

    def _restore_prev_account_worker(self, uin):
        try:
            r = self.http_post("/api/login", {"action": "switch", "uin": str(uin), "wait_sec": 30}, timeout=50)
            b = self.http_get("/api/bootstrap", timeout=8)
            with self.lock:
                self.sessions = b.get("sessions", self.sessions)
                self.last_seq = b.get("last_seq", self.last_seq)
                self.unread = {}
                self.active_session = self.sessions[0]["index"] if self.sessions else -1
            if r.get("logged_in"):
                line = {"kind": "green", "text": f"[login] 已恢复之前在线的账号：{r.get('nickname', '')}（{r.get('uin_masked', uin)}）。"}
            else:
                line = {"kind": "yellow", "text": f"[login] 恢复原账号未完成：{r.get('message', '')}（可按 /qr 在账号面板手动选号）"}
        except Exception as e:
            line = {"kind": "yellow", "text": f"[login] 恢复原账号请求异常：{str(e)[:50]}（可按 /qr 手动选号）"}
        with self.lock:
            if self.mode == "normal":
                self.write_lines([line], force=True)
                self.draw_bottom(force=True)
            elif self.mode == "acct":
                self.acct_msg = line["text"].replace("[login] ", "")[:90]
                self.draw_acct_screen()
        if self.mode == "acct":
            self._fetch_accounts_worker()

    def _load_qr_matrix(self):
        with self.lock:
            self.qr_status_text = "正在准备 NapCat（如需切换扫码会先重启到未登录态，约 8~20 秒）..."
            self.draw_qr_screen()
        r = self.http_post("/api/login", {"action": "ensure_qr", "open_image": False, "refresh": True, "force_switch": True}, timeout=60)
        with self.lock:
            if r.get("restarted_from_uin"):
                self._qr_restore_uin = str(r["restarted_from_uin"])
            self.qr_status_text = "已拿到响应，正在解码二维码矩阵..."
            self.draw_qr_screen()
        if r.get("logged_in"):
            return ("logged_in", r)
        if not r.get("qrcode_url"):
            raise RuntimeError(r.get("message") or "未获取到二维码图片")
        data = self.http_get_bytes("/api/qrcode.png", timeout=10)
        w, h, gray = qrterm.decode_png_gray(data)
        m = qrterm.extract_matrix(w, h, gray)
        lines = qrterm.render_terminal_lines(m, quiet=3, max_width=120)
        qw = len(m) + 6
        return ("matrix", (lines, qw))

    def _finish_qr_login(self):
        try:
            r = self.http_post("/api/login", {"action": "login"}, timeout=20)
            b = self.http_get("/api/bootstrap", timeout=8)
            with self.lock:
                self.sessions = b.get("sessions", r.get("sessions") or self.sessions)
                self.last_seq = b.get("last_seq", self.last_seq)
                self.last_amb = b.get("last_amb", self.last_amb)
                self.unread = {}
                self.active_session = self.sessions[0]["index"] if self.sessions else -1
            if r.get("ok"):
                msg = f"扫码登录成功！已登录 {r.get('nickname', '')} ({r.get('uin_masked', '')})，已同步 {r.get('group_count', 0)} 个群、{r.get('friend_count', 0)} 个好友。该账号已记入免扫码列表，下次 /qr 可直接选号登录。按 Tab 选择会话。"
                lines = [{"kind": "green", "text": "[login] " + msg}]
            else:
                lines = [{"kind": "yellow", "text": f"[login] 已登录成功，但同步通讯录失败：{r.get('error', '')}（稍后输 /login 重试）"}]
        except Exception as e:
            lines = [{"kind": "yellow", "text": f"[login] 已登录，自动同步异常：{e}（稍后手动输 /login）"}]
        with self.lock:
            self._qr_restore_uin = ""  # 扫码已成功，退出时不触发恢复原账号
            self.exit_qr_mode(lines)

    def startup_auto_login_worker(self):
        """TUI 启动后自动静默尝试恢复上次登录（若后端已自动恢复则秒过）。"""
        if self.auto_login_tried:
            return
        self.auto_login_tried = True
        try:
            ar = self.http_post("/api/login", {"action": "auto_login", "wait_sec": 12}, timeout=30)
            if ar.get("logged_in"):
                b = self.http_get("/api/bootstrap", timeout=8)
                with self.lock:
                    self.sessions = b.get("sessions", self.sessions)
                    self.last_seq = b.get("last_seq", self.last_seq)
                    if self.active_session < 0 and self.sessions:
                        self.active_session = self.sessions[0]["index"]
                    if self.mode == "normal":
                        tag = "已恢复在线状态" if ar.get("method") == "already" else "已免扫码自动登录上次账号"
                        self.write_lines([{"kind": "green", "text": f"[login] {tag}（{ar.get('nickname', '')}），已同步 {ar.get('group_count', len(self.sessions))} 个会话。按 Tab 选群聊/私聊直接发消息。"}])
        except Exception:
            pass

    def qr_worker(self):
        last_status_check = 0.0
        last_draw = 0.0
        while not self.stop_event.is_set():
            if self.mode != "qr":
                self.stop_event.wait(0.5)
                continue
            try:
                # 1. 请求/刷新二维码
                do_refresh = False
                with self.lock:
                    if self.qr_refresh_requested:
                        do_refresh = True
                        self.qr_refresh_requested = False
                if do_refresh:
                    auto_fail_msg = ""
                    try_auto_now = False
                    with self.lock:
                        if self.qr_try_auto:
                            try_auto_now = True
                            self.qr_try_auto = False
                    if try_auto_now:
                        with self.lock:
                            self.qr_status_text = "正在尝试免扫码恢复上次登录过的账号（若凭证有效将直接进入，无需扫码）..."
                            self.draw_qr_screen()
                        try:
                            ar = self.http_post("/api/login", {"action": "auto_login", "wait_sec": 14}, timeout=40)
                            if ar.get("logged_in") or ar.get("ok"):
                                self._finish_qr_login()
                                continue
                            auto_fail_msg = ar.get("message", "")
                        except Exception as e:
                            auto_fail_msg = str(e)
                        with self.lock:
                            if self.mode != "qr":
                                continue
                    with self.lock:
                        self.qr_status_text = "正在刷新全新二维码..."
                    kind, payload = self._load_qr_matrix()
                    if kind == "logged_in":
                        self._finish_qr_login()
                        continue
                    with self.lock:
                        if self.mode == "qr":
                            self.qr_lines, self.qr_qwidth = payload
                            self.qr_fetched_at = time.time()
                            hint = (f"免扫码未成功，已切换扫码（{auto_fail_msg[:26]}...） " if auto_fail_msg else "")
                            self.qr_status_text = f"{hint}二维码已就绪，请用手机 QQ 扫码并在手机上确认"
                            self.draw_qr_screen()
                    last_status_check = time.time()
                    continue

                # 2. 定时检测登录状态
                now = time.time()
                if self.qr_fetched_at and now - last_status_check >= 3.0:
                    last_status_check = now
                    st = self.http_post("/api/login", {"action": "status"}, timeout=8)
                    if st.get("ok") and st.get("logged_in"):
                        with self.lock:
                            if self.mode == "qr":
                                self.qr_status_text = "检测到已登录，正在同步群聊与好友列表..."
                                self.draw_qr_screen()
                        self._finish_qr_login()
                        continue
                    if not st.get("running"):
                        with self.lock:
                            if self.mode == "qr":
                                self.qr_status_text = "NapCat 未运行或已退出，按 R 重新拉起并生成二维码"
                                self.draw_qr_screen()
                    elif self.qr_fetched_at and now - self.qr_fetched_at > 85:
                        # 二维码临期前自动换新，避免用户扫到过期码
                        with self.lock:
                            if self.mode == "qr":
                                self.qr_refresh_requested = True

                # 3. 每秒刷新一次底部倒计时提示
                if now - last_draw >= 1.0:
                    last_draw = now
                    with self.lock:
                        if self.mode == "qr" and self.qr_fetched_at:
                            left = max(0, int(85 - (time.time() - self.qr_fetched_at)))
                            base = self.qr_status_text.split("（")[0]
                            self.qr_status_text = f"{base}（{left}s 后自动换码）"
                            self.draw_qr_screen()
            except Exception as e:
                with self.lock:
                    if self.mode == "qr":
                        self.qr_status_text = f"获取二维码失败：{str(e)[:60]}（按 R 重试）"
                        self.draw_qr_screen()
            self.stop_event.wait(0.4)

    def select_target(self, stype, sid):
        try:
            r = self.http_post("/api/session", {"type": stype, "id": sid})
            self.active_session = r["session_index"]
            self._local_read(self.active_session)
            b = self.http_get("/api/bootstrap")
            self.sessions = b.get("sessions", self.sessions)
            self.last_seq = b.get("last_seq", self.last_seq)
        except Exception:
            pass

    def enter_locked(self):
        self.mode = "locked"
        self.inp.clear()
        lines = [
            f"{self.cwd}> pytest tests/ -x --tb=short",
            "============================= test session starts =============================",
            "platform win32 -- Python 3.12.4, pytest-8.2.2, pluggy-1.5.0",
            "",
            "_____________________________ test_refund_callback ____________________________",
            "    def test_refund_callback():",
            ">       resp = client.post('/api/refund/callback', json=payload)",
            "E       AssertionError: expected status 200, got 502",
            "E       assert 502 == 200",
            "",
            "tests\\test_pay_channel.py:142: AssertionError",
            "=========================== short test summary info ===========================",
            "FAILED tests/test_pay_channel.py::test_refund_callback - AssertionError: 502",
            "=================== 1 failed, 29 passed, 1 warning in 5.43s ===================",
        ]
        self.wipe_screen([
            {"kind": "red" if x.startswith(("E ", "FAILED")) else ("dim" if "=" in x else "plain"), "text": x}
            for x in lines
        ])

    def exit_locked(self):
        self.mode = "normal"
        self.inp.clear()
        self.hidden_count = 0
        self.unread = {}
        self.picker_filter = ""
        self.picker_sel = 0
        self.picker_items = []
        self.qr_lines = []
        self.qr_qwidth = 0
        self.qr_fetched_at = 0.0
        self.qr_status_text = "正在初始化二维码..."
        self.qr_refresh_requested = False
        self.qr_try_auto = False
        self.auto_login_tried = False
        self.wipe_screen(self.fake_boot_lines())

    def enter_tail(self):
        self.mode = "tail"
        self.wipe_screen([{"kind": "dim", "text": "$ tail -f /var/log/server/access.log"}])
        sys.stdout.write(f"\x1b[1;{self.rows}r\x1b[{self.rows};1H")
        sys.stdout.flush()

    def exit_tail(self):
        self.mode = "normal"
        self.wipe_screen(self.fake_boot_lines())

    def clear_shred(self):
        try:
            r = self.http_post("/api/clear", {})
            self.last_seq = r.get("last_seq", self.last_seq)
        except Exception:
            pass
        self.wipe_screen(self.fake_boot_lines())

    # ---------- 假 PowerShell ----------
    def fake_shell(self, raw):
        cmd = raw.strip()
        if not cmd:
            return
        if cmd == self.unlock_code or c_is_exit(raw.strip().lower()):
            self.exit_locked()
            return
        cwd_line = f"{self.cwd}> {cmd}"
        c = cmd.lower()
        out = [{"kind": "plain", "text": cwd_line}]
        if c in ("cls", "clear"):
            self.wipe_screen([])
            return
        elif c in ("help", "/help", "/?", "help /?"):
            out += [{"kind": "plain", "text": x} for x in [
                "有关某个命令的详细信息，请键入 HELP 命令名",
                "ASSOC          显示或修改文件扩展名关联。",
                "CD             显示当前目录的名称或将其更改。",
                "CHDIR          显示当前目录的名称或将其更改。",
                "CLS            清除屏幕。",
                "DIR            显示一个目录中的文件和子目录。",
                "ECHO           显示消息，或将命令回显打开或关上。",
                "EXIT           退出 CMD.EXE 程序(命令解释程序)。",
                "FIND           在文件中搜索文字字符串。",
                "MKDIR          创建一个目录。",
                "MORE           一次显示一个结果屏幕。",
                "PATH           显示或设置可执行文件的搜索路径。",
                "SET            显示、设置或删除 Windows 环境变量。",
                "TASKLIST       显示包括服务在内的所有当前运行的任务。",
                "TYPE           显示文本文件的内容。",
                "VER            显示 Windows 版本。",
            ]]
        elif c == "ver":
            out.append({"kind": "plain", "text": "Microsoft Windows [版本 10.0.26100.2605]"})
        elif c in ("dir", "ls"):
            out += [{"kind": "plain", "text": x} for x in [
                " Mode                 LastWriteTime         Length Name",
                "----                 -------------         ------ ----",
                "d-----  2026/12/28     16:40                src",
                "d-----  2026/12/28     17:22                node_modules",
                "d-----  2026/12/28     17:22                tests",
                "-a----  2026/12/29     11:31           3124 package.json",
                "-a----  2026/12/28     18:20            482 vite.config.ts",
            ]]
        elif c.startswith("git status"):
            out += [{"kind": "plain", "text": x} for x in [
                "On branch dev", "Your branch is up to date with 'origin/dev'.", "",
                "Changes not staged for commit:",
                "\tmodified:   src/views/ParametersView.vue", "\tmodified:   src/api/parameters.ts",
            ]]
        elif c.startswith("pytest"):
            for i in range(8):
                out.append({"kind": "green", "text": f"tests/test_parameters.py::test_case_{i+1} PASSED [{(i+1)*12}%]"})
            out.append({"kind": "green", "text": "8 passed in 0.92s"})
        elif c == "whoami":
            out.append({"kind": "plain", "text": "desktop-work\\developer"})
        elif c.startswith("git log"):
            out.append({"kind": "yellow", "text": "commit 9f3c1a2b8e4d (HEAD -> dev)"})
            out.append({"kind": "plain", "text": "Date:   Tue Dec 30 10:12:40 2026 +0800"})
            out.append({"kind": "plain", "text": "    fix: param save validation"})
        else:
            out.append({"kind": "plain", "text": f"'{cmd}' 不是内部或外部命令，也不是可运行的程序"})
            out.append({"kind": "plain", "text": "或批处理文件。"})
        self.write_lines(out, force=True)

    # ---------- 指令与消息发送 ----------
    def load_history_lines(self, count=15):
        """打开/切换会话后自动拉取最近聊天记录并输出（锁外请求）。"""
        if self.active_session < 0:
            return
        try:
            r = self.http_post("/api/history", {"session_index": self.active_session, "count": count}, timeout=20)
            lines = r.get("lines") or []
        except Exception:
            lines = []
            with self.lock:
                if self.mode == "normal":
                    self.write_lines([{"kind": "dim", "text": "[bridge] 本地后端暂未连接，历史拉取暂缓；后台正在自动恢复连接..."}], force=True)
            self._start_bridge_heal()
        with self.lock:
            if self.mode == "normal" and lines:
                self.write_lines(lines, force=True)
                self.draw_bottom()

    def handle_normal_input(self, raw):
        s = merge_surrogates(raw or "").strip()
        pc = getattr(self, "pending_confirm", None)
        if pc:
            self.pending_confirm = None
            if (not s or s.lower() == "/yes") and time.time() - pc.get("ts", 0) < 15:
                self._post_send(pc["payload"], confirm=True)
            else:
                self.write_lines([{"kind": "dim", "text": "[runner] 已取消保护群发送"}], force=True)
            return
        if not s:
            return
        if not s.startswith("/"):
            self.send_text(s)
            return

        parts = s.split()
        cmd = parts[0].lower()
        if cmd in ("/emoji", "/em"):
            lines = [{"kind": "dim", "text": "[emoji] 直接在输入框打字或粘贴下面的 emoji 回车即可发送；发 QQ 原生小黄脸用 /face 名称："}]
            lines.extend({"kind": "plain", "text": "  " + row} for row in POPULAR_EMOJI_LINES)
            lines.append({"kind": "dim", "text": "[QQ 原生表情] /face 名称或编号 发送（对方 QQ 显示为小黃脸图标）："})
            lines.extend({"kind": "plain", "text": "  " + row} for row in POPULAR_FACE_TIPS)
            self.write_lines(lines, force=True)
            return
        if cmd in ("/face", "/f"):
            if len(parts) < 2:
                self.handle_normal_input("/emoji")
                return
            face_ids = []
            rest_start = 1
            for p in parts[1:]:
                rf = resolve_face_token(p)
                if rf is None:
                    break
                face_ids.append(rf)
                rest_start += 1
            if not face_ids:
                self.write_lines([{"kind": "yellow", "text": f"[emoji] 未识别表情 '{parts[1]}'，输 /emoji 查看可用名称或编号（如 /face 摸鱼）"}], force=True)
                return
            caption = " ".join(parts[rest_start:])
            self.send_faces(face_ids, caption)
            return
        if cmd in ("/help", "/h"):
            self.write_lines([{"kind": "yellow", "text": x} for x in FAKE_HELP], force=True)
            return
        if cmd in ("/ls", "/list"):
            self.open_picker()
            return
        if cmd == "/rm":
            if self.active_session >= 0:
                try:
                    self.http_post("/api/session/remove", {"session_index": self.active_session})
                    b = self.http_get("/api/bootstrap")
                    self.sessions = b.get("sessions", [])
                    self.active_session = self.sessions[0]["index"] if self.sessions else -1
                    self.wipe_screen(self.fake_boot_lines())
                except Exception:
                    pass
            return
        if cmd == "/login":
            try:
                r = self.http_post("/api/login", {"action": "login"}, timeout=15)
                if r.get("ok"):
                    self.sessions = r.get("sessions", self.sessions)
                    self.write_lines([{"kind": "green", "text": f"[login] 已登录 {r.get('nickname','')} ({r.get('uin_masked','')})，已同步 {r.get('group_count')} 个群、{r.get('friend_count')} 个好友。按 Tab 打开会话管理器。"}])
                else:
                    self.write_lines([{"kind": "yellow", "text": f"[login] 未登录或 NapCat 未连接：{r.get('error','')}。输入 /webui 打开扫码登录页。"}])
            except Exception as e:
                self.write_lines([{"kind": "red", "text": f"[login] 请求失败：{e}"}])
            return
        if cmd == "/webui":
            try:
                r = self.http_post("/api/login", {"action": "open_webui"}, timeout=35)
                self.write_lines([{"kind": "dim", "text": f"[login] 已打开 WebUI 登录页（running={r.get('running')}）：{r.get('webui_url')}"}])
            except Exception:
                pass
            return
        if cmd in ("/qr", "/account", "/acc"):
            arg1 = parts[1].strip() if len(parts) >= 2 else ""
            low = arg1.lower()
            if cmd == "/qr" and low in ("force", "qr", "code", "scan", "s"):
                with self.lock:
                    self.enter_qr_mode(try_auto=False)
                return
            if cmd == "/qr" and low == "list":
                self._print_accounts_inline()
                return
            if cmd == "/qr" and arg1.isdigit():
                uin_direct = arg1 if len(arg1) >= 5 else self._resolve_acct_index(arg1)
                if not uin_direct:
                    self.write_lines([{"kind": "yellow", "text": f"[login] 未找到序号 {arg1} 对应的已存账号，请先输 /qr 查看列表"}], force=True)
                    return
                self.write_lines([{"kind": "dim", "text": f"[login] 正在免扫码切换/登录账号 {uin_direct}（若需从其它账号切号会自动重启 NapCat，约 10~25 秒）..."}], force=True)
                threading.Thread(target=self._direct_switch_worker, args=(uin_direct,), daemon=True).start()
                return
            with self.lock:
                self.enter_acct_mode()
            return
        if cmd == "/auto":
            cur = getattr(self, "auto_bg", False)
            try:
                self.http_post("/api/auto", {"enabled": not cur})
                self.auto_bg = not cur
                self.write_lines([{"kind": "dim", "text": f"[runner] 空闲自动滚动流：{'开启' if self.auto_bg else '关闭'}"}])
            except Exception:
                pass
            return
        if cmd in ("/clear", "/cls"):
            self.clear_shred()
            return
        if cmd == "/blind":
            self.blind = not self.blind
            return
        if cmd == "/tail":
            self.enter_tail()
            return
        if cmd == "/next" or (cmd == "/u" and len(parts) < 2):
            self.switch_rel(1)
            self.load_history_lines()
            return
        if cmd == "/prev":
            self.switch_rel(-1)
            self.load_history_lines()
            return
        if cmd == "/u" and len(parts) >= 2:
            try:
                self.set_session(int(parts[1]))
                self.load_history_lines()
            except Exception:
                pass
            return
        if cmd == "/scene":
            try:
                arg = parts[1] if len(parts) > 1 else None
                r = self.http_post("/api/scenario", {"name": arg} if arg else {"action": "next"})
                self.write_lines([{"kind": "dim", "text": f"[scenario] -> {r.get('scenario')} ({r.get('label')})"}], force=True)
            except Exception:
                pass
            return
        if cmd == "/recall":
            if self.active_session < 0:
                self.write_lines([{"kind": "yellow", "text": "[runner] 请先选择会话再撤回"}], force=True)
                return
            try:
                r = self.http_post("/api/recall", {"session_index": self.active_session}, timeout=12)
                if r.get("ok"):
                    self.write_lines([{"kind": "dim", "text": "[runner] 已请求撤回最近一条由本工具发出的消息（本地存档已同步移除）"}], force=True)
                else:
                    self.write_lines([{"kind": "yellow", "text": f"[runner] {r.get('error', '撤回失败')}"}], force=True)
            except Exception as e:
                self.write_lines([{"kind": "red", "text": f"[runner] 撤回请求失败：{e}"}], force=True)
            return
        if cmd == "/pin":
            try:
                idx = self.active_session
                if len(parts) >= 2:
                    tok = parts[1]
                    if tok.isdigit() and len(tok) > 3:
                        r0 = self.http_post("/api/session", {"type": "group", "id": int(tok)}, timeout=5)
                        idx = r0["session_index"]
                    else:
                        r0 = self.http_post("/api/session/keyword", {"type": "group", "keyword": tok}, timeout=5)
                        idx = r0["session_index"]
                if idx is None or idx < 0:
                    self.write_lines([{"kind": "yellow", "text": "[runner] 用法：/pin 置顶当前群，或 /pin 群名关键词 置顶指定群"}], force=True)
                    return
                r = self.http_post("/api/pin", {"session_index": idx}, timeout=5)
                self.sessions = r.get("sessions", self.sessions)
                state_txt = "已置顶" if r.get("pinned") else "已取消置顶"
                self.write_lines([{"kind": "dim", "text": f"[runner] {state_txt}（下次按 Tab 时置顶项排在最前）"}], force=True)
                with self.lock:
                    if self.mode == "picker":
                        self.rebuild_picker_items(draw=True)
            except Exception as e:
                self.write_lines([{"kind": "yellow", "text": f"[runner] 置顶失败：{str(e)[:50]}"}], force=True)
            return
        if cmd == "/search":
            kw = s[len(parts[0]):].strip()
            if not kw:
                self.write_lines([{"kind": "dim", "text": "[runner] 用法：/search 关键词 （在本地历史存档中搜索）"}], force=True)
                return
            try:
                r = self.http_post("/api/search", {"keyword": kw, "limit": 15}, timeout=10)
                self.write_lines(r.get("lines") or [{"kind": "dim", "text": "[cache] 没有匹配的历史存档"}], force=True)
            except Exception as e:
                self.write_lines([{"kind": "red", "text": f"[runner] 搜索失败：{e}"}], force=True)
            return
        if cmd == "/status":
            try:
                st = self.http_get("/api/status", timeout=6)
                ago = f"{st['last_event_ago_sec']}s 前" if st.get("last_event_ago_sec") is not None else "暂无"
                prot = st.get("protected_groups") or []
                lines = [
                    {"kind": "dim", "text": f"[status] build={st.get('build_id')} uptime={st.get('uptime_sec')}s scenario={st.get('scenario')}"},
                    {"kind": "plain", "text": f"  NapCat 进程/WebUI: {'正常' if st.get('webui_ok') else '未连通'} | OneBot HTTP 3000: {'正常' if st.get('onebot_http_ok') else '未连通'} | QQ 登录: {st.get('nickname') or '未登录'} ({st.get('uin_masked') or '-'})"},
                    {"kind": "plain", "text": f"  通讯录: {st.get('group_count')} 群 / {st.get('friend_count')} 好友 | 活跃会话: {st.get('sessions_count')} | 最近事件: {ago}"},
                    {"kind": "plain", "text": f"  本地历史存档: {st.get('archive_rows')} 条（库 {st.get('archive_db_kb', 0)} KB + WAL {st.get('archive_wal_kb', 0)} KB，上限 {st.get('archive_max_rows', 0)} 条 / {st.get('archive_max_days', 0)} 天）"},
                    {"kind": "plain", "text": f"  保护群规则: {len(prot)} 条{' (' + ', '.join(str(x) for x in prot[:5]) + ')' if prot else '（config.local.json 中配置 protected_groups）'}"},
                ]
                self.write_lines(lines, force=True)
            except Exception as e:
                self.write_lines([{"kind": "red", "text": f"[status] 获取状态失败：{e}"}], force=True)
            return
        if cmd in ("/g", "/p") and len(parts) >= 2 and not parts[1].isdigit():
            stype = "group" if cmd == "/g" else "private"
            kw = parts[1]
            msg = s.split(kw, 1)[1].strip()
            try:
                r = self.http_post("/api/session/keyword", {"type": stype, "keyword": kw})
                self.active_session = r["session_index"]
                self.unread[self.active_session] = 0
                b = self.http_get("/api/bootstrap")
                self.sessions = b.get("sessions", self.sessions)
                self.last_seq = b.get("last_seq", self.last_seq)
                self.wipe_screen(self.fake_boot_lines())
                self.load_history_lines()
                if msg:
                    self.send_text(msg)
            except Exception:
                self.write_lines([{"kind": "yellow", "text": f"[runner] 没找到匹配「{kw}」的会话，先 /login 同步通讯录或用 Tab 搜索"}])
            return
        if cmd in ("/g", "/p") and len(parts) >= 2 and parts[1].isdigit():
            stype = "group" if cmd == "/g" else "private"
            sid = int(parts[1])
            msg = s.split(parts[1], 1)[1].strip() if len(parts) > 1 else ""
            try:
                r = self.http_post("/api/session", {"type": stype, "id": sid})
                self.active_session = r["session_index"]
                b = self.http_get("/api/bootstrap")
                self.sessions = b.get("sessions", self.sessions)
                self.last_seq = b.get("last_seq", self.last_seq)
                self.wipe_screen(self.fake_boot_lines())
                self.load_history_lines()
                if msg:
                    self.send_text(msg)
            except Exception:
                pass
            return
        if cmd == "/history":
            cnt = 15
            if len(parts) >= 2 and parts[1].isdigit():
                cnt = max(1, min(50, int(parts[1])))
            self.load_history_lines(cnt)
            return
        if cmd == "/back":
            try:
                n = int(parts[1]) if len(parts) > 1 else 15
                r = self.http_get("/api/poll?after=0&after_amb=999999999")
                ms = [m for m in r["messages"] if self.active_session < 0 or m["session_index"] == self.active_session][-n:]
                lines = []
                for m in ms:
                    lines.extend(m.get("pre", []))
                    lines.extend(m.get("lines", []))
                    lines.extend(m.get("post", []))
                self.write_lines(lines, force=True)
            except Exception:
                pass
            return
        if cmd == "/demo":
            on = getattr(self, "demo_on", False)
            try:
                r = self.http_post("/api/demo", {"action": "stop" if on else "start"})
                self.demo_on = not on
                if not on and r.get("session_index") is not None:
                    self.active_session = r["session_index"]
                    b = self.http_get("/api/bootstrap")
                    self.sessions = b.get("sessions", [])
                    self.last_seq = b.get("last_seq", self.last_seq)
                    self.last_amb = b.get("last_amb", self.last_amb)
                self.wipe_screen(self.fake_boot_lines())
            except Exception:
                pass
            return
        if cmd == "/img":
            try:
                r = self.http_get("/api/last_image")
                if r.get("url"):
                    self.copy_clipboard(r["url"])
                    self.write_lines([{"kind": "dim", "text": "[cache] image url copied to clipboard"}], force=True)
            except Exception:
                pass
            return
        # 未知 / 指令不发给 QQ，直接忽略或提示
        self.write_lines([{"kind": "dim", "text": f"[runner] unknown local cmd: {cmd} (输入 /help 查看本地指令)"}], force=True)

    def copy_clipboard(self, text):
        if not IS_WIN:
            return
        subprocess.run(["clip"], input=text.encode("utf-16le"), check=False)

    def send_text(self, text):
        if self.active_session < 0:
            self.write_lines([{"kind": "yellow", "text": "[runner] 请先按 Tab 选群或用 /g /p 切换目标，或先跑 /demo 本地试玩"}], force=True)
            return
        self._post_send({"session_index": self.active_session, "text": text})

    def send_faces(self, face_ids, caption=""):
        if self.active_session < 0:
            self.write_lines([{"kind": "yellow", "text": "[runner] 请先按 Tab 选群，或用 /g /p 切换目标后再发表情"}], force=True)
            return
        self._post_send({"session_index": self.active_session, "text": caption, "faces": face_ids})

    def _post_send(self, payload, confirm=False):
        """锁外异步投递：绝不卡键盘线程；断连先自动拉起后端补发一次，仍失败则把原文退回输入框。"""
        threading.Thread(target=self._post_send_worker, args=(dict(payload), confirm), daemon=True).start()

    def _post_send_worker(self, body, confirm):
        if confirm:
            body["confirm"] = True
        r = None
        conn_err = ""
        try:
            r = self.http_post("/api/send", body, timeout=12)
        except Exception as e:
            conn_err = str(e)

        if r is None:
            # 第一次连不上：可能本地后端刚被杀/重启，先尝试自动拉起并补发一次
            ok_heal = False
            try:
                ok_heal = ensure_backend(self.base_url)
            except Exception:
                ok_heal = False
            if ok_heal:
                try:
                    self._resync_after_reconnect(silent=True)
                    r = self.http_post("/api/send", body, timeout=15)
                    self._bridge_down_notified = False
                except Exception as e:
                    conn_err = str(e)

        with self.lock:
            if r is None:
                self._restore_input_text(str(body.get("text", "")))
                self.write_lines([{
                    "kind": "red",
                    "text": f"[delivery error] 发送未成功（本地桥接未连接，已尝试自动拉起）：{clip_w(conn_err, 60)}。原文已退回输入框，稍后按回车重发",
                }], force=True)
                return
            if r.get("need_confirm"):
                self.pending_confirm = {"payload": body, "ts": time.time()}
                self.write_lines([{"kind": "yellow", "text": f"[保护确认] {r.get('error', '该群在保护名单中')}。确认请直接按一次空回车（或输 /yes），输入其它内容取消。"}], force=True)
            elif r.get("ok") is False:
                self._restore_input_text(str(body.get("text", "")))
                err = str(r.get("error", "未知原因"))
                self.write_lines([{"kind": "red", "text": f"[delivery error] 发送失败：{err}（原文已退回输入框，可直接重发或 /qr 检查登录）"}], force=True)

    def _restore_input_text(self, text):
        if not text:
            return
        # 仅当输入框当前为空时退回原文，避免覆盖用户已经新打的字；否则附到末尾提示用户
        if not self.inp.text.strip():
            self.inp.insert(text)
        elif text not in self.inp.text:
            self.inp.insert(" " + text if not self.inp.text.endswith(" ") else text)
        self.draw_bottom(force=True)

    def set_session(self, idx):
        if any(s["index"] == idx for s in self.sessions):
            self.active_session = idx
            self._local_read(idx)
            self.wipe_screen(self.fake_boot_lines())

    def switch_rel(self, delta):
        if not self.sessions:
            return
        idxs = [s["index"] for s in self.sessions]
        try:
            p = idxs.index(self.active_session)
        except ValueError:
            p = 0
        self.active_session = idxs[(p + delta) % len(idxs)]
        self._local_read(self.active_session)
        self.wipe_screen(self.fake_boot_lines())

    # ---------- 后台轮询 ----------
    def _resync_after_reconnect(self, silent=False):
        """后端重启/替换后 seq 会重置：重新拉 bootstrap 序号，并补回当前会话最近历史，避免永远收不到后续消息。"""
        try:
            b = self.http_get("/api/bootstrap", timeout=5)
            with self.lock:
                self.sessions = b.get("sessions", self.sessions)
                self.last_seq = b.get("last_seq", 0)
                self.last_amb = b.get("last_amb", 0)
                if self.active_session < 0 and self.sessions:
                    self.active_session = self.sessions[0]["index"]
                cur_idx = self.active_session
            if cur_idx >= 0:
                h = self.http_post("/api/history", {"session_index": cur_idx, "count": 15}, timeout=15)
                lines = h.get("lines") or []
                with self.lock:
                    if lines and self.mode == "normal":
                        self.write_lines(lines, force=True)
            return True
        except Exception:
            return False

    def _start_bridge_heal(self):
        """后台串行拉起后端并触发 NapCat 免扫码自检（带锁与冷却，绝不并发轰炸）。"""
        with self.lock:
            if not self._heal_lock.acquire(blocking=False):
                return
        def _run():
            try:
                ensure_backend(self.base_url)
            except Exception:
                pass
            finally:
                self._last_heal_ts = time.time()
                self._heal_lock.release()
        threading.Thread(target=_run, daemon=True).start()

    def _check_napcat_alive_worker(self):
        """每 20 秒由 poll_worker 触发一次：NapCat 进程被杀或掉线时自动免扫码恢复（扫码/切号界面不打扰）。"""
        try:
            st = self.http_get("/api/status", timeout=6)
        except Exception:
            return
        if st.get("logged_in"):
            self._napcat_offline_notified = False
            return
        # 未登录：尊重扫码页/账号面板独占，不在此自动抢登
        if self.mode in ("qr", "acct") or self.stop_event.is_set():
            return
        now = time.time()
        if now - self._last_napcat_heal_ts < 120.0:
            return
        self._last_napcat_heal_ts = now
        if not self._napcat_offline_notified:
            self._napcat_offline_notified = True
            with self.lock:
                if self.mode == "normal":
                    self.write_lines([{"kind": "yellow", "text": "[bridge] 检测到 QQ/NapCat 未在线，正在后台尝试免扫码恢复（若需扫码会提示）..."}], force=True)
        try:
            r = self.http_post("/api/login", {"action": "auto_login", "wait_sec": 15}, timeout=45)
            if r.get("logged_in"):
                self._napcat_offline_notified = False
                with self.lock:
                    if self.mode == "normal":
                        self.write_lines([{"kind": "dim", "text": "[bridge] QQ 已自动恢复在线，正在同步会话..."}], force=True)
                try:
                    self.http_post("/api/login", {"action": "login"}, timeout=20)
                except Exception:
                    pass
                self._resync_after_reconnect(silent=True)
            elif r.get("need_qr") or r.get("reason") in ("quick_login_rejected", "quick_login_timeout"):
                with self.lock:
                    if self.mode == "normal":
                        self.write_lines([{"kind": "yellow", "text": f"[bridge] 免扫码恢复未成功（{r.get('message', '凭证失效')}），可输 /qr 选号或扫码"}], force=True)
        except Exception:
            pass

    def poll_worker(self):
        while not self.stop_event.is_set():
            try:
                read_idx = self.active_session if self.mode == "normal" else -1
                r = self.http_get(f"/api/poll?after={self.last_seq}&after_amb={self.last_amb}&read_idx={read_idx}", timeout=3)
                if r.get("ok"):
                    recovered = self._bridge_down_notified
                    # 后端若被重启或被另一实例替换，其内部 seq 会变小：必须重新同步游标，否则永久漏消息
                    if r.get("last_seq", 0) < self.last_seq:
                        self._resync_after_reconnect(silent=True)
                        with self.lock:
                            self._bridge_down_notified = False
                        continue
                    if recovered:
                        with self.lock:
                            self._bridge_down_notified = False
                        if self.mode == "normal":
                            self.write_lines([{"kind": "dim", "text": "[bridge] 连接已恢复，正在补载当前会话最近消息..."}], force=True)
                        self._resync_after_reconnect(silent=True)
                        continue
                    self.last_seq = r["last_seq"]
                    self.last_amb = r.get("last_amb", self.last_amb)
                    self.sessions = r.get("sessions", self.sessions)
                    self.unread = {s["index"]: s.get("unread", 0) for s in self.sessions}
                    for a in r.get("ambient", []):
                        self.amb_history.append(a)
                    if len(self.amb_history) > 120:
                        self.amb_history = self.amb_history[-120:]
                    with self.lock:
                        if self.mode == "tail":
                            pass  # tail 由本地高速刷屏驱动
                        elif self.mode == "normal":
                            out = list(r.get("ambient", []))
                            for m in r.get("messages", []):
                                is_cur = (m["session_index"] == self.active_session) or (self.active_session < 0 and m["session_index"] == 0)
                                if is_cur:
                                    if m.get("is_self") and not self.show_self_sent:
                                        continue
                                    out.extend(m.get("pre", []))
                                    out.extend(m.get("lines", []))
                                    out.extend(m.get("post", []))
                            if out:
                                self.write_lines(out)
                        elif self.mode == "picker":
                            self.rebuild_picker_items(draw=True)
                        else:
                            self.hidden_count += len(r.get("messages", []))
                    now_t = time.time()
                    if now_t - self._last_status_check > 20.0:
                        self._last_status_check = now_t
                        threading.Thread(target=self._check_napcat_alive_worker, daemon=True).start()
            except Exception:
                with self.lock:
                    first_notice = not self._bridge_down_notified
                    self._bridge_down_notified = True
                if first_notice and self.mode == "normal":
                    try:
                        self.write_lines([{"kind": "yellow", "text": "[bridge] 本地桥接进程未响应，已启动自动拉起（期间发的消息会自动补发/退回）..."}], force=True)
                    except Exception:
                        pass
                now_t = time.time()
                if now_t - self._last_heal_ts > 15.0:
                    self._start_bridge_heal()
            self.stop_event.wait(1.0)

    def tail_worker(self):
        import random
        while not self.stop_event.is_set():
            if self.mode == "tail" and self.amb_history:
                batch = []
                for _ in range(random.randint(1, 3)):
                    batch.append(random.choice(self.amb_history))
                self.write_lines(batch)
            time.sleep(0.16)

    # ---------- 键盘读取（msvcrt 批量读取，兼容中文输入法一次上屏多字） ----------
    # ---------- 键盘读取（所有 msvcrt 读取集中在 key_worker 线程且绝不持锁） ----------
    def _input_pending(self):
        """优先用 Win32 GetNumberOfConsoleInputEvents（ConPTY 下 kbhit 不可靠），失败再退回 kbhit。"""
        try:
            k32 = ctypes.windll.kernel32
            h = k32.GetStdHandle(-10)  # STD_INPUT_HANDLE
            n = ctypes.c_ulong(0)
            if k32.GetNumberOfConsoleInputEvents(h, ctypes.byref(n)):
                return int(n.value)
        except Exception:
            pass
        try:
            return 1 if msvcrt.kbhit() else 0
        except Exception:
            return 0

    def _wait_input(self, timeout_ms):
        deadline = time.time() + timeout_ms / 1000.0
        while time.time() < deadline:
            if self._input_pending() > 0:
                return True
            time.sleep(0.003)
        return False

    def _read_key_event(self):
        """读取一个完整按键并转为 token（普通字符或 <UP>/<F2> 等）。绝不依赖 msvcrt.kbhit 判断扫描码。"""
        if getattr(self, "_key_pushback", None):
            return self._key_pushback.pop(0)
        try:
            ch = msvcrt.getwch()
        except KeyboardInterrupt:
            return "\x03"
        except Exception:
            return ""
        if not ch:
            return ""

        # Windows msvcrt.getwch() 对 BMP 之外的 emoji（如 😂 U+1F602）会拆成 UTF-16 代理对分两次返回，必须合并
        cp0 = ord(ch)
        if 0xD800 <= cp0 <= 0xDBFF:
            try:
                lo = msvcrt.getwch()
            except Exception:
                return ""
            lcp = ord(lo)
            if 0xDC00 <= lcp <= 0xDFFF:
                return chr(0x10000 + ((cp0 - 0xD800) << 10) + (lcp - 0xDC00))
            if not hasattr(self, "_key_pushback"):
                self._key_pushback = []
            self._key_pushback.insert(0, lo)
            return ""

        # Win32 控制台扫描码（ConPTY 下前缀为 '\xe0' 即 'à' 或 '\x00'）：直接读第二字节，绝不查 kbhit
        if ch in ("\x00", "\xe0"):
            try:
                sc = msvcrt.getwch()
                return SCAN_KEY_MAP.get(ord(sc), "")
            except Exception:
                return ""

        # ANSI/VT 转义序列（仅当确有序列跟随时才消费，用 GetNumberOfConsoleInputEvents 判断）
        if ch == "\x1b":
            if not self._wait_input(30):
                return "\x1b"
            try:
                nxt = msvcrt.getwch()
            except Exception:
                return "\x1b"
            if nxt in ("[", "O"):
                seq = ch + nxt
                for _ in range(8):
                    if seq in VT_KEY_MAP:
                        return VT_KEY_MAP[seq]
                    if not self._wait_input(30):
                        break
                    try:
                        c = msvcrt.getwch()
                    except Exception:
                        break
                    seq += c
                    if seq in VT_KEY_MAP:
                        return VT_KEY_MAP[seq]
                    if c.isalpha() or c == "~":
                        break
                return ""
            else:
                if not hasattr(self, "_key_pushback"):
                    self._key_pushback = []
                self._key_pushback.insert(0, nxt)
                return "\x1b"
        return ch

    def key_worker(self):
        while not self.stop_event.is_set():
            token = self._read_key_event()
            if not token:
                continue
            try:
                self.handle_key(token)
            except Exception as e:
                # 单个按键异常绝不能杀死键盘线程
                try:
                    self.write_lines([{"kind": "red", "text": f"[input error] {e}"}], force=True)
                except Exception:
                    pass

    def _local_clear_shred(self):
        self.wipe_screen(self.fake_boot_lines())

    def handle_key(self, ch):
        """纯 token 状态机：函数体内绝不调用 msvcrt，绝不在 self.lock 内发网络请求。"""
        action = None
        arg = None
        with self.lock:
            # ---- QR 扫码界面 ----
            if self.mode == "qr":
                if ch.startswith("<") and ch.endswith(">"):
                    return
                if ch in ("\x1b", "q", "Q"):
                    self.exit_qr_mode()
                elif ch in ("a", "A"):
                    self.enter_acct_mode()
                elif ch in ("r", "R", "\r", " "):
                    self.qr_try_auto = False
                    self.qr_refresh_requested = True
                    self.qr_status_text = "手动刷新中..."
                    self.draw_qr_screen()
                elif ch in ("\x03", "\x1c"):
                    self.exit_qr_mode()
                return

            # ---- 多账号选择界面 ----
            if self.mode == "acct":
                action = self.handle_acct_key(ch)
                arg = action

            # ---- 会话选择器界面 ----
            elif self.mode == "picker":
                action = self.handle_picker_key(ch)
                arg = action

            else:
                # ---- 普通聊天 / 警戒 / 只读流 ----
                if ch == "\t" or ch == "<TAB>":
                    m_items = self._menu_matches() if self.mode == "normal" else []
                    if m_items:
                        # 补全菜单打开时 Tab 优先补全指令到输入框（不打开选择器）
                        it = m_items[min(self.menu_sel, len(m_items) - 1)]
                        self._apply_menu_completion(it, add_space=True)
                        self.draw_bottom()
                        action = None
                    else:
                        if self.mode != "locked":
                            self._open_picker_local()
                        action = "picker_bg_fetch"

                elif ch.startswith("<") and ch.endswith(">"):
                    if ch in ("<UP>", "<DOWN>"):
                        m_items = self._menu_matches() if self.mode == "normal" else []
                        if m_items:
                            self.menu_sel = (self.menu_sel + (1 if ch == "<DOWN>" else -1)) % len(m_items)
                            self.draw_bottom()
                    elif ch == "<F2>":
                        if self.mode == "normal":
                            self.switch_rel(1)
                            action = "load_history"
                    elif ch in ("<F3>", "<SHIFT_TAB>"):
                        if self.mode == "normal":
                            self.switch_rel(-1)
                            action = "load_history"
                    elif ch == "<F4>":
                        if self.mode != "locked":
                            self._local_clear_shred()
                            action = "clear_remote"
                    elif ch == "<F7>":
                        if self.mode != "locked":
                            self.blind = not self.blind
                            self.draw_bottom(force=True)
                    elif ch == "<F8>":
                        if self.mode == "normal":
                            self.enter_tail()
                        elif self.mode == "tail":
                            self.exit_tail()
                    elif ch == "<F9>":
                        if self.mode == "normal":
                            action = "scene"
                    elif ch == "<LEFT>":
                        if self.mode != "tail":
                            self.inp.pos = max(0, self.inp.pos - 1)
                            self.draw_bottom()
                    elif ch == "<RIGHT>":
                        if self.mode != "tail":
                            self.inp.pos = min(len(self.inp.buf), self.inp.pos + 1)
                            self.draw_bottom()
                    elif ch == "<HOME>":
                        if self.mode != "tail":
                            self.inp.pos = 0
                            self.draw_bottom()
                    elif ch == "<END>":
                        if self.mode != "tail":
                            self.inp.pos = len(self.inp.buf)
                            self.draw_bottom()
                    elif ch == "<DEL>":
                        if self.mode != "tail":
                            self.inp.delete()
                            self.menu_sel = 0
                            self.menu_closed = False
                            self.draw_bottom()

                elif ch == "\x1b":
                    # 补全菜单打开时，第一次 Esc 只收起菜单（再按一次才是老板键）
                    if self.mode == "normal" and self._menu_active():
                        self.menu_closed = True
                        self.draw_bottom()
                    elif self.mode in ("normal", "tail"):
                        self.enter_locked()

                elif ch == "\x1c":  # Ctrl+\ 万能备用键
                    if self.mode == "locked":
                        self.exit_locked()
                    elif self.mode == "tail":
                        self.exit_tail()
                    else:
                        self._local_clear_shred()
                        action = "clear_remote"

                elif ch == "\x03":
                    self.stop_event.set()

                elif self.mode != "tail":
                    if ch in ("\r", "\n"):
                        val = self.inp.text
                        m_items = self._menu_matches() if self.mode == "normal" else []
                        if m_items and self.mode != "locked":
                            it = m_items[min(self.menu_sel, len(m_items) - 1)]
                            typed = val.strip().lower()
                            if typed == it["cmd"] or not it["takes_arg"]:
                                # 精确匹配，或选中的是无参指令：直接执行
                                val = it["cmd"] if typed != it["cmd"] else val
                                self.inp.clear()
                                self.menu_sel = 0
                                self.menu_closed = False
                                action = "normal_input"
                                arg = val
                            else:
                                # 带参数指令的部分匹配：补全成「指令 」放进输入框，接着填参数（绝不误发）
                                self._apply_menu_completion(it, add_space=True)
                                self.draw_bottom()
                                action = None
                        else:
                            self.inp.clear()
                            self.menu_sel = 0
                            self.menu_closed = False
                            if self.mode == "locked":
                                if val.strip() == self.unlock_code:
                                    self.exit_locked()
                                else:
                                    self.fake_shell(val)
                            else:
                                action = "normal_input"
                                arg = val
                    elif ch in ("\x08", "\x7f"):
                        self.inp.backspace()
                        self.menu_sel = 0
                        self.menu_closed = False
                        self.draw_bottom()
                    elif ord(ch[0]) >= 32:
                        self.inp.insert(ch)
                        self.menu_sel = 0
                        self.menu_closed = False
                        self.draw_bottom()

        # ================= 锁外执行网络动作 =================
        try:
            if action == "normal_input":
                self.handle_normal_input(arg or "")
            elif action == "scene":
                self.cycle_scene()
            elif action == "clear_remote":
                try:
                    r = self.http_post("/api/clear", {}, timeout=3)
                    with self.lock:
                        self.last_seq = r.get("last_seq", self.last_seq)
                except Exception:
                    pass
            elif action == "picker_bg_fetch":
                threading.Thread(target=self._refresh_picker_async, args=(False,), daemon=True).start()
            elif action == "picker_sync":
                threading.Thread(target=self._refresh_picker_async, args=(True,), daemon=True).start()
            elif action == "load_history":
                self.load_history_lines()
            elif action == "acct_refresh":
                threading.Thread(target=self._fetch_accounts_worker, daemon=True).start()
            elif action == "acct_scan":
                with self.lock:
                    self.enter_qr_mode(try_auto=False)
            elif isinstance(action, str) and action.startswith("acct_switch:"):
                self._start_acct_switch(action.split(":", 1)[1])
            elif isinstance(action, str) and action.startswith("acct_default:"):
                self._set_default_account_action(action.split(":", 1)[1])
            elif isinstance(action, str) and action.startswith("picker_add_id:"):
                qid = int(action.split(":", 1)[1])
                self.select_target("group", qid)
                with self.lock:
                    self.close_picker()
                self.load_history_lines()
            elif isinstance(action, str) and action.startswith("picker_choose_id:"):
                _, stype, sid = action.split(":", 2)
                self.select_target(stype, int(sid))
                with self.lock:
                    self.close_picker()
                self.load_history_lines()
        except Exception:
            pass

        if self.mode == "normal":
            self.draw_bottom()

    def cycle_scene(self):
        try:
            r = self.http_post("/api/scenario", {"action": "next"})
            self.write_lines([{"kind": "dim", "text": f"[scenario] -> {r.get('scenario')}"}])
        except Exception:
            pass

    # ---------- 启动与主循环 ----------
    def bootstrap(self):
        b = self.http_get("/api/bootstrap", timeout=3)
        self.sessions = b.get("sessions", [])
        self.last_seq = b.get("last_seq", 0)
        self.last_amb = b.get("last_amb", 0)
        self.unlock_code = b.get("boss_unlock_code", "moyu")
        self.show_self_sent = b.get("show_self_sent", True)
        self.page_title = b.get("page_title", "pytest - test session")
        # 同步 fake_cwd 到后端场景引擎
        try:
            self.http_post("/api/scenario", {"name": b.get("scenario", "sql"), "fake_cwd": self.cwd})
        except Exception:
            pass

    def run(self):
        self.ensure_ansi()
        try:
            self.bootstrap()
        except Exception as e:
            print("Cannot connect to local bridge server:", e)
            return
        self.cols, self.rows = self.size()
        sys.stdout.write("\x1b[?25h\x1b[r\x1b[2J\x1b[H")
        sys.stdout.write(f"\x1b[1;{self.region_top()}r")
        sys.stdout.flush()
        self.wipe_screen(self.fake_boot_lines() + [
            {"kind": "dim", "text": "运行中。输入 /demo 本地试玩，输入 /help 查看指令，Esc 为老板键。"}
        ])

        threading.Thread(target=self.poll_worker, daemon=True).start()
        threading.Thread(target=self.tail_worker, daemon=True).start()
        threading.Thread(target=self.qr_worker, daemon=True).start()
        threading.Thread(target=self.startup_auto_login_worker, daemon=True).start()
        t = threading.Thread(target=self.key_worker, daemon=True)
        t.start()

        try:
            while not self.stop_event.is_set():
                time.sleep(0.1)
                if IS_WIN and not t.is_alive():
                    break
        except KeyboardInterrupt:
            pass
        finally:
            with self.lock:
                # 退出时恢复全屏滚动区并留一屏干净的测试摘要
                sys.stdout.write("\x1b[r\x1b[2J\x1b[H")
                sys.stdout.write("=================== 48 passed, 1 warning in 3.21s ===================\n")
                sys.stdout.write("PS " + self.cwd + "> ")
                sys.stdout.flush()


def compute_build_id():
    import hashlib
    h = hashlib.sha256()
    for fn in ("server.py", "scenarios.py", "emojis.py", "history_store.py"):
        try:
            with open(os.path.join(BASE_DIR, fn), "rb") as f:
                h.update(f.read())
        except Exception:
            pass
    return h.hexdigest()[:12]


def resolve_local_base_url(base_dir=BASE_DIR):
    """读取 config.json 与 config.local.json 的监听地址/端口（不硬编码 8765），用于跨机器自定义端口。"""
    host, port = "127.0.0.1", 8765
    for fn in ("config.json", "config.local.json"):
        p = os.path.join(base_dir, fn)
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict):
                    h = str(d.get("listen_host") or "").strip()
                    if h and h not in ("0.0.0.0", "::"):
                        host = h
                    if d.get("listen_port"):
                        port = int(d["listen_port"])
            except Exception:
                pass
    return f"http://{host}:{port}"


def main():
    base_url = resolve_local_base_url()
    force_restart = "--restart" in sys.argv[1:]
    if "--setup-napcat" in sys.argv[1:]:
        import runpy
        sys.argv = [os.path.join(BASE_DIR, "setup_napcat.py")] + [a for a in sys.argv[1:] if a != "--setup-napcat"]
        runpy.run_path(sys.argv[0], run_name="__main__")
        return
    if not ensure_backend(base_url, force_restart=force_restart):
        print("启动本地桥接服务失败，请先运行 python server.py")
        return
    TerminalUI(base_url).run()


def ensure_backend(base_url, force_restart=False):
    want_build = compute_build_id()

    def health():
        try:
            with LOCAL_OPENER.open(base_url + "/api/health", timeout=1.5) as r:
                j = json.loads(r.read().decode("utf-8"))
                return j if j.get("ok") else None
        except Exception:
            return None

    h = health()
    # 已在运行且版本指纹一致：直接复用；否则优雅停掉旧后端再拉起新代码
    if h and h.get("build_id") == want_build and not force_restart:
        return True

    if h or force_restart:
        try:
            req = urllib.request.Request(
                base_url + "/api/shutdown", data=b"{}", method="POST",
                headers={"Content-Type": "application/json", "X-Moyu-Client": "1"},
            )
            LOCAL_OPENER.open(req, timeout=3).read()
        except Exception:
            pass
        deadline = time.time() + 8
        while time.time() < deadline and health():
            time.sleep(0.3)
        # 兼容没有 /api/shutdown 的旧版后端：用 netstat 找到监听 PID 强杀（CREATE_NO_WINDOW 防黑框一闪）
        if health() and IS_WIN:
            try:
                port_str = str(urllib.parse.urlparse(base_url).port or 8765)
                raw = subprocess.run(["netstat", "-ano"], capture_output=True,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout or b""
                out = raw.decode("gbk", errors="ignore")
                pids = set()
                for line in out.splitlines():
                    if "LISTENING" in line:
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].endswith(":" + port_str) and parts[-1].isdigit():
                            pids.add(parts[-1])
                for pid in pids:
                    subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except Exception:
                pass
            time.sleep(1.0)

    if not IS_WIN:
        return bool(health())
    # 完全脱离当前终端控制台启动，避免 Ctrl+C 或父进程退出连带杀掉后端
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    log_path = os.path.join(BASE_DIR, "server.log")
    try:
        logf = open(log_path, "ab")
        try:
            cmd = [sys.executable, os.path.join(BASE_DIR, "server.py")]
            try:
                # 尝试脱离外层 Job Object，避免关闭其它终端或运行器清理时把后端一并强杀
                subprocess.Popen(cmd, cwd=BASE_DIR, creationflags=flags | 0x01000000,
                                 stdout=logf, stderr=logf, stdin=subprocess.DEVNULL, close_fds=True)
            except Exception:
                subprocess.Popen(cmd, cwd=BASE_DIR, creationflags=flags,
                                 stdout=logf, stderr=logf, stdin=subprocess.DEVNULL, close_fds=True)
        finally:
            logf.close()
    except Exception:
        return False
    for _ in range(40):
        time.sleep(0.25)
        nh = health()
        if nh and nh.get("build_id") == want_build:
            return True
    return False



if __name__ == "__main__":
    main()
