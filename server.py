# -*- coding: utf-8 -*-
"""
pytest-moyu 本地桥接后端（纯 Python 标准库，无需 pip 安装任何包）

链路：
  NapCatQQ (HTTP 客户端上报) --POST--> http://127.0.0.1:8765/onebot
  网页前端 --POST /api/send--> server.py --HTTP POST--> NapCatQQ (HTTP 服务端)

设计要点：
  - 真实群号 / QQ 号 / 昵称只留在后端，返回给网页的只有 session_index 和伪模块名。
  - 图片默认绝不传给网页渲染，只显示 [图片] 文本；原图 URL 存内存，按需 /last-img 复制。
"""

import argparse
import copy
import hashlib
import json
import os
import random
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import socket
import subprocess
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from scenarios import ScenarioEngine, SCENARIOS, SCENARIO_LABELS
from emojis import qq_face_emoji, resolve_face_token, merge_surrogates
from history_store import HistoryStore

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
LOCAL_CONFIG_PATH = os.path.join(BASE_DIR, "config.local.json")
NAPCAT_START_LOCK = threading.Lock()
_HTTP_SERVER = None


def compute_build_id():
    """按核心源码内容计算版本指纹，TUI 据此识别并自动重启旧版后端。"""
    h = hashlib.sha256()
    for fn in ("server.py", "scenarios.py", "emojis.py", "history_store.py"):
        try:
            with open(os.path.join(BASE_DIR, fn), "rb") as f:
                h.update(f.read())
        except Exception:
            pass
    return h.hexdigest()[:12]


BUILD_ID = compute_build_id()
APP_VERSION = "0.6.2"


# ---------------- 跨机器 NapCat 路径自动识别与 OneBot 配置自适配 ----------------
def _is_napshell_dir(path):
    return bool(path) and os.path.isfile(os.path.join(path, "index.js"))


def _probe_napcat_candidate(cand):
    """识别 NapCat 安装目录（既接受 NodeShell 根目录，也接受其中的 napcat 配置目录）。
    返回 (node_dir, napcat_home) 或 None。"""
    if not cand:
        return None
    c = os.path.normpath(os.path.abspath(cand))
    if _is_napshell_dir(c):
        home = os.path.join(c, "napcat")
        if not os.path.isdir(home) and os.path.isdir(os.path.join(c, "config")):
            home = c
        return c, home
    parent = os.path.dirname(c)
    if _is_napshell_dir(parent) and (os.path.isdir(os.path.join(c, "config")) or os.path.basename(c).lower() == "napcat"):
        return parent, c
    return None


def resolve_napcat_dirs(cfg=None, base_dir=BASE_DIR):
    """按优先级自动寻找 NapCat 目录，返回 (node_dir, napcat_home)。
    优先顺序：环境变量 FISH_MAN_NAPCAT_DIR / NAPCAT_DIR > config.local.json/napcat_dir > 项目内便携 NapCat > 常见安装位置。
    任何候选在本机不存在时会自动跳过，避免把 A 机器的绝对路径强塞给 B 机器。"""
    cfg = cfg or {}
    explicit = (
        os.environ.get("FISH_MAN_NAPCAT_DIR")
        or os.environ.get("NAPCAT_DIR")
        or cfg.get("napcat_dir")
        or ""
    )
    explicit = os.path.expanduser(os.path.expandvars(str(explicit).strip())) if explicit else ""
    raw_candidates = []
    if explicit:
        raw_candidates.append(explicit if os.path.isabs(explicit) else os.path.join(base_dir, explicit))
    raw_candidates.extend([
        os.path.join(base_dir, "NapCat", "NodeShell"),
        os.path.join(base_dir, "NapCat"),
        os.path.join(base_dir, "NapCatNodeShell"),
        r"C:\NapCat\NodeShell",
        r"C:\NapCat",
        r"D:\NapCat\NodeShell",
        r"D:\NapCat",
        r"C:\NapCatQQ\NodeShell",
    ])
    seen = set()
    for cand in raw_candidates:
        nc = os.path.normpath(os.path.abspath(cand))
        if nc in seen:
            continue
        seen.add(nc)
        hit = _probe_napcat_candidate(nc)
        if hit:
            return hit
    # 都没找到时返回项目内便携默认位置（供 setup_napcat.py 安装或给出清晰提示）
    node_dir = os.path.normpath(os.path.join(base_dir, "NapCat", "NodeShell"))
    return node_dir, os.path.join(node_dir, "napcat")


def merge_onebot_network(full_cfg, http_port, callback_url, token=""):
    """合并 OneBot 11 的 httpServers 与 httpClients 配置（幂等、保留原有其他配置不变）。"""
    out = copy.deepcopy(full_cfg) if isinstance(full_cfg, dict) else {}
    net = out.get("network")
    if not isinstance(net, dict):
        net = {}
        out["network"] = net

    http_port = int(http_port)
    hs = net.get("httpServers")
    hs = list(hs) if isinstance(hs, list) else []
    srv_entry = {
        "name": "fish-man-http",
        "enable": True,
        "port": http_port,
        "host": "127.0.0.1",
        "enableCors": True,
        "enableWebsocket": False,
        "messagePostFormat": "array",
        "token": token or "",
        "debug": False,
    }
    matched = False
    new_hs = []
    for e in hs:
        if not isinstance(e, dict):
            continue
        e_port = e.get("port")
        is_ours = (e.get("name") in ("fish-man-http", "fishman-http-server")) or (
            str(e_port).isdigit() and int(e_port) == http_port
        )
        if is_ours and not matched:
            merged_e = dict(e)
            merged_e.update(srv_entry)
            new_hs.append(merged_e)
            matched = True
        elif e.get("name") in ("fish-man-http", "fishman-http-server"):
            continue  # 去重旧的同名条目
        else:
            new_hs.append(e)
    if not matched:
        new_hs.append(srv_entry)
    net["httpServers"] = new_hs

    hc = net.get("httpClients")
    hc = list(hc) if isinstance(hc, list) else []
    cli_entry = {
        "name": "fish-man-report",
        "enable": True,
        "url": callback_url,
        "messagePostFormat": "array",
        "reportSelfMessage": False,
        "token": token or "",
        "debug": False,
    }
    matched_c = False
    new_hc = []
    for e in hc:
        if not isinstance(e, dict):
            continue
        is_ours = (e.get("name") in ("fish-man-report", "fishman-report")) or (e.get("url") == callback_url)
        if is_ours and not matched_c:
            merged_e = dict(e)
            merged_e.update(cli_entry)
            new_hc.append(merged_e)
            matched_c = True
        elif e.get("name") in ("fish-man-report", "fishman-report"):
            continue
        else:
            new_hc.append(e)
    if not matched_c:
        new_hc.append(cli_entry)
    net["httpClients"] = new_hc
    return out


def provision_onebot_config_files(napcat_home, http_port, callback_url, token="", extra_uins=None):
    """把 OneBot HTTP 服务端与上报地址写进 NapCat 配置文件（首次冷启动即生效），并禁用多进程弹窗。
    extra_uins 可传入目标账号 QQ 号，确保切号/首登时按账号的 onebot11_<uin>.json 也已就绪。
    只有内容真的变化时才写盘，避免频繁改 mtime。返回写入/更新的文件路径列表。"""
    cfg_dir = os.path.join(napcat_home, "config")
    os.makedirs(cfg_dir, exist_ok=True)
    changed_files = []

    # 1. .env 禁多进程（防子进程 fork 弹黑框/终端窗口）
    env_path = os.path.join(cfg_dir, ".env")
    old_env = ""
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                old_env = f.read()
        except Exception:
            pass
    new_env = old_env
    for kv in ("NAPCAT_DISABLE_MULTI_PROCESS=1", "NAPCAT_DISABLE_MULTIPROCESSING=1"):
        key = kv.split("=", 1)[0]
        if key not in new_env:
            if new_env and not new_env.endswith("\n"):
                new_env += "\n"
            new_env += kv + "\n"
    if new_env != old_env:
        with open(env_path, "w", encoding="utf-8") as f:
            f.write(new_env)
        changed_files.append(env_path)

    # 2. onebot11.json 默认模板 + 所有已存在的 onebot11_<uin>.json（登录后 NapCat 读取按账号的文件）
    targets = [os.path.join(cfg_dir, "onebot11.json")]
    try:
        for fn in sorted(os.listdir(cfg_dir)):
            if fn.startswith("onebot11_") and fn.endswith(".json"):
                p = os.path.join(cfg_dir, fn)
                if p not in targets:
                    targets.append(p)
    except Exception:
        pass
    for u in (extra_uins or []):
        u = str(u or "").strip()
        if u.isdigit():
            p = os.path.join(cfg_dir, f"onebot11_{u}.json")
            if p not in targets:
                targets.append(p)

    default_tpl = {
        "network": {
            "httpServers": [], "httpSseServers": [], "httpClients": [],
            "websocketServers": [], "websocketClients": [], "plugins": [],
        },
        "musicSignUrl": "", "enableLocalFile2Url": False, "parseMultMsg": False, "imageDownloadProxy": "",
    }
    for p in targets:
        cur = None
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    cur = json.load(f)
            except Exception:
                cur = None
        merged = merge_onebot_network(cur if isinstance(cur, dict) else default_tpl, http_port, callback_url, token)
        if merged != cur:
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(merged, f, ensure_ascii=False, indent=2)
            os.replace(tmp, p)
            changed_files.append(p)
    return changed_files

MODULE_POOL = [
    "auth_service", "order_core", "cache_redis", "pay_channel", "user_repo",
    "api_gateway", "task_worker", "db_pool", "risk_guard", "metrics_agent",
    "session_mgr", "token_signer", "mq_producer", "sql_builder", "cfg_loader",
    "rate_limiter", "es_indexer", "oss_client", "sms_gateway", "cron_sched",
    "stock_ledger", "invoice_svc", "coupon_engine", "notify_hub", "audit_log",
    "route_planner", "shard_router", "lock_guard", "id_generator", "sso_client",
]

FAKE_TEST_FILES = [
    "tests/test_auth.py", "tests/test_order_flow.py", "tests/test_pay_channel.py",
    "tests/test_cache_layer.py", "tests/test_user_repo.py", "tests/test_task_queue.py",
    "tests/test_gateway_api.py", "tests/test_risk_guard.py", "tests/test_metrics.py",
    "tests/test_inventory.py", "tests/test_settlement.py", "tests/test_sms_notify.py",
]

CQ_RE = re.compile(r"\[CQ:([a-zA-Z0-9_]+)((?:,[^\]]*)?)\]")


def clean_cq_text(raw):
    """兜底清洗 raw_message 字符串里的 CQ 码（face 转 emoji，其余转占位符），并做 HTML 实体反转义。"""
    import html
    raw = str(raw or "")
    if not raw:
        return ""

    def _repl(m):
        t = m.group(1)
        tail = m.group(2) or ""
        if t in ("face", "emoji"):
            mi = re.search(r"(?:^|,)id=([^,\]]+)", tail)
            return qq_face_emoji(mi.group(1)) if mi else "[表情]"
        if t == "reply":
            return ""
        return {
            "image": "[图片]", "record": "[语音]", "video": "[视频]",
            "file": "[文件]", "mface": "[表情包]", "at": "@user",
        }.get(t, "[msg]")

    out = CQ_RE.sub(_repl, raw)
    out = html.unescape(out)
    return re.sub(r"\s*\n+\s*", " / ", out).strip()


def load_config():
    # 只读 config.json；本机自定义覆盖项放 config.local.json（不入 git），运行期绝不回写 config.json
    cfg = {}
    for path in (CONFIG_PATH, LOCAL_CONFIG_PATH):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    cfg.update(data)
            except Exception:
                pass
    cfg.setdefault("listen_host", "127.0.0.1")
    cfg.setdefault("listen_port", 8765)
    cfg.setdefault("onebot_http_url", "http://127.0.0.1:3000")
    cfg.setdefault("onebot_access_token", "")
    cfg.setdefault("fake_cwd", "D:\\projects\\order-service")
    cfg.setdefault("page_title", "pytest - test session")
    cfg.setdefault("scenario", "log")
    cfg.setdefault("boss_unlock_code", "moyu")
    cfg.setdefault("protected_groups", [])
    cfg.setdefault("history_db", "history.db")
    cfg.setdefault("history_max_rows", 50000)
    cfg.setdefault("history_max_days", 30)
    cfg.setdefault("fake_log_enabled", False)
    cfg.setdefault("context_lines", True)
    cfg.setdefault("napcat_webui_url", "http://127.0.0.1:6099/webui")
    cfg.setdefault("napcat_dir", "")
    cfg.setdefault("napcat_bat", "")
    cfg.setdefault("auto_login_on_start", True)
    cfg.setdefault("fake_log_min_sec", 4)
    cfg.setdefault("fake_log_max_sec", 9)
    cfg.setdefault("show_self_sent", True)
    cfg.setdefault("max_messages", 400)
    cfg.setdefault("module_aliases", {})
    cfg.setdefault("sessions", [])
    node_dir, napcat_home = resolve_napcat_dirs(cfg)
    cfg["napcat_node_dir"] = node_dir
    cfg["napcat_dir"] = napcat_home
    return cfg




class BridgeState:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.messages = deque(maxlen=int(cfg["max_messages"]))
        self.seq = 0
        self.sessions = []  # [{index, type, id, fake_path}]
        self.last_image_url = ""
        self.recent_sent = deque(maxlen=50)  # [(text, ts)] 防止自发消息回显重复
        self.demo_running = False
        self.demo_thread = None
        self.ambient = deque(maxlen=1000)
        self.aseq = 0
        self.engine = ScenarioEngine(cfg.get("scenario", "log"))
        self.engine.fake_cwd = cfg.get("fake_cwd")
        self.engine.context_lines = cfg.get("context_lines", True)
        self._session_seq = 0
        self.groups = []
        self.friends = []
        self.login_info = {}
        self.account_uin = ""     # 当前内存会话/历史存档所属的 QQ 号
        self._switch_lock = threading.RLock()  # 串行化账号切换/扫码准备/自动登录，防并发互踩
        self._qr_exclusive_until = 0.0         # 扫码页独占截止时间：期间禁止后台自动登录/改写 autoLoginAccount
        self.last_uin = self._load_last_uin()
        if self.last_uin and str(self.last_uin).isdigit():
            self._upsert_account_registry(str(self.last_uin), touch=False)
        self.default_uin = str(self._read_login_state_dict().get("default_uin") or "")
        self.unread_counts = {}   # session_index -> 未读消息数
        self.mention_counts = {}  # session_index -> 被@次数（进入会话即清零）
        self.last_msgs = {}       # session_index -> 最近一条消息摘要
        self.last_self_msg = {}   # session_index -> 最近一条自发消息 message_id（用于 /recall）
        self.pinned_keys = set()  # 置顶的 "type:id" 集合
        self.last_event_ts = 0.0  # 最近一次收到 OneBot 推送的时间
        self.started_at = time.time()
        self._last_rc_sync = 0.0
        self._last_autologin_push = ""
        self.ambient_running = False
        self.ambient_thread = None

        # 本地 SQLite 历史存档（按账号隔离：history_<uin>.db；未识别账号前用默认 history.db）
        self.account_uin = str(self.last_uin or "")
        self._legacy_migrated = False
        if self.account_uin:
            self._migrate_legacy_account_files(self.account_uin)
            self._legacy_migrated = True
        self.hist_store = HistoryStore(self._account_db_path(self.account_uin),
                                      max_rows=cfg.get("history_max_rows", 50000),
                                      max_age_days=cfg.get("history_max_days", 30))

        saved_sessions = self._read_saved_sessions()
        for item in list(saved_sessions) + list(cfg.get("sessions") or []):
            try:
                t = item.get("type", "group")
                tid = int(item.get("id", 0))
                if tid and t in ("group", "private"):
                    self._ensure_session_locked(t, tid)
            except Exception:
                pass
        self._load_session_state()

    def _ensure_session_locked(self, stype, sid):
        sid = int(sid)
        for s in self.sessions:
            if s["type"] == stype and s["id"] == sid:
                return s["index"]
        idx = self._session_seq
        self._session_seq += 1
        fake_path = FAKE_TEST_FILES[idx % len(FAKE_TEST_FILES)]
        self.sessions.append({
            "index": idx, "type": stype, "id": sid, "fake_path": fake_path,
            "title": self._title_for_locked(stype, sid),
        })
        return idx

    def _title_for_locked(self, stype, sid):
        if stype == "group":
            for g in self.groups:
                if int(g.get("group_id", 0)) == sid:
                    return g.get("group_name", "")
            return f"群·{str(sid)[-4:]}"
        if stype == "private":
            for u in self.friends:
                if int(u.get("user_id", 0)) == sid:
                    return u.get("remark") or u.get("nickname") or str(sid)
            return f"友·{str(sid)[-4:]}"
        return "本地演示"

    def refresh_titles_locked(self):
        for s in self.sessions:
            s["title"] = self._title_for_locked(s["type"], s["id"])

    def ensure_session(self, stype, sid):
        with self.lock:
            return self._ensure_session_locked(stype, sid)

    def get_session(self, idx):
        with self.lock:
            for s in self.sessions:
                if s["index"] == int(idx):
                    return s
        return None

    def remove_session(self, idx):
        with self.lock:
            before = len(self.sessions)
            self.sessions = [s for s in self.sessions if s["index"] != int(idx)]
            removed = len(self.sessions) < before
        if removed:
            self.persist_sessions()
        return removed

    def persist_sessions(self):
        # 只写 gitignore 的 session_state.json，绝不回写仓库里的 config.json
        with self.lock:
            self._save_session_state_locked()

    def nick_module(self, user_id, nickname=""):
        aliases = self.cfg.get("module_aliases", {})
        if str(user_id) in aliases:
            return aliases[str(user_id)]
        if nickname and nickname in aliases:
            return aliases[nickname]
        h = int(hashlib.md5(str(user_id).encode("utf-8")).hexdigest()[:8], 16)
        return MODULE_POOL[h % len(MODULE_POOL)]

    def push_message(self, stype, sid, sender_id, nickname, text, is_self=False, image_url="", msg_id=None, ts_epoch=None, mentioned=False):
        idx = self.ensure_session(stype, sid)
        clean_nick = str(nickname or "").strip()
        sender_name = "我" if is_self else (clean_nick[:4] if clean_nick else str(sender_id)[-4:])
        mod = sender_name
        now_ts = float(time.time()) if (ts_epoch is None or abs(time.time() - float(ts_epoch)) < 5) else float(ts_epoch)
        mentioned = bool(mentioned) and not is_self
        item = {
            "seq": 0,
            "time": time.strftime("%H:%M:%S", time.localtime(now_ts)),
            "ts_epoch": now_ts,
            "level": "INFO",
            "module": mod,
            "sender_name": sender_name,
            "text": text,
            "is_self": bool(is_self),
            "session_index": idx,
            "msg_id": "" if msg_id in (None, "") else str(msg_id),
            "mentioned": mentioned,
            "recalled": False,
        }
        if image_url:
            self.last_image_url = image_url
        item["lines"] = self.engine.format_chat(item)
        pre, post = self.engine.context_pair(base_ts=now_ts)
        if mentioned:
            # 被@时用一条黄色 WARN 风格日志提醒（聊天正文本身仍保持纯白）
            lt = time.localtime(now_ts)
            ms = int((now_ts - int(now_ts)) * 1000)
            hms_ms = time.strftime("%H:%M:%S", lt) + f".{ms:03d}"
            pre = [{"kind": "yellow", "text": f"{hms_ms}  WARN  [mention.alert] user=\"{sender_name}\" mentioned @me -> check following payload"}] + list(pre or [])
        item["pre"] = pre
        item["post"] = post
        with self.lock:
            self.seq += 1
            item["seq"] = self.seq
            self.messages.append(item)
            self.last_msgs[idx] = {
                "sender": sender_name,
                "text": str(text).replace("\n", " ")[:40],
                "time": item["time"],
                "ts": now_ts,
            }
            if not is_self:
                self.unread_counts[idx] = self.unread_counts.get(idx, 0) + 1
                if mentioned:
                    self.mention_counts[idx] = self.mention_counts.get(idx, 0) + 1
            self._save_session_state_locked()
            last_seq = self.seq
        try:
            self.hist_store.add(stype, sid, item["msg_id"], int(now_ts), item["time"], sender_name, text, is_self, mentioned=mentioned)
        except Exception:
            pass
        return item, last_seq

    def _push_recall_notice(self, stype, sid, mid, fallback_sender=""):
        """群友撤回：保留原话与存档，仅标记 recalled 并向实时流推送一条「已撤回」提示。"""
        mid_s = "" if mid in (None, "") else str(mid)
        rows = []
        try:
            rows = self.hist_store.mark_recalled(mid_s) if mid_s else []
        except Exception:
            rows = []
        if rows:
            info = rows[0]
            orig_text = info.get("text", "")
            orig_sender = info.get("sender_name", "") or fallback_sender
            orig_ts = float(info.get("ts") or time.time())
        else:
            orig_text, orig_sender, orig_ts = "", fallback_sender, time.time()

        with self.lock:
            idx = self.ensure_session(stype, sid) if (stype in ("group", "private") and sid) else -1
            for m in reversed(self.messages):
                if mid_s and m.get("msg_id") == mid_s:
                    m["recalled"] = True
                    if not orig_text:
                        orig_text = m.get("text", "")
                        orig_sender = orig_sender or m.get("sender_name", "")
            # 只推提示行，不增加未读计数、不覆盖最后一条聊天预览
            self.seq += 1
            t_now = time.time()
            tstr = time.strftime("%H:%M:%S", time.localtime(t_now))
            lt = time.localtime(orig_ts)
            orig_tstr = time.strftime("%H:%M:%S", lt)
            lines = [{"kind": "yellow", "text": f"{tstr}  WARN  [recall] {orig_sender or '对方'} 撤回了一条消息（已撤回，原话保留不删）"}]
            if orig_text:
                snip = str(orig_text).replace("\n", " ")[:36]
                lines.append({"kind": "dim", "text": f"{tstr}  INFO  [recall.origin] 原话备份（{orig_tstr}）: {snip}"})
            item = {
                "seq": self.seq, "time": tstr, "ts_epoch": t_now, "level": "INFO",
                "module": "recall", "sender_name": orig_sender or "对方",
                "text": "", "is_self": False, "session_index": idx,
                "msg_id": "", "is_notice": True, "recall_of": mid_s,
                "pre": [], "lines": lines, "post": [],
            }
            self.messages.append(item)
            # 内存队列长度控制（沿用 max_messages）
            max_m = int(self.cfg.get("max_messages", 400))
            if len(self.messages) > max_m * 2:
                del self.messages[:len(self.messages) - max_m * 2]
            return {"ok": True, "marked": len(rows), "session_index": idx}

    def _session_state_path(self):
        return os.path.join(BASE_DIR, "session_state.json")

    def _session_state_path_for(self, uin):
        uin = str(uin or "").strip()
        base = self._session_state_path()
        if uin:
            return os.path.join(os.path.dirname(base), f"session_state_{uin}.json")
        return base

    def _account_db_path(self, uin):
        hdb = str(self.cfg.get("history_db", "history.db"))
        if hdb == ":memory:":
            return ":memory:"
        base_abs = hdb if os.path.isabs(hdb) else os.path.join(BASE_DIR, hdb)
        uin = str(uin or "").strip()
        if uin:
            return os.path.join(os.path.dirname(base_abs), f"history_{uin}.db")
        return base_abs

    def _migrate_legacy_account_files(self, uin):
        """首次启用按账号存储时，把旧的 session_state.json / history.db 无损迁移一份到当前账号名下（不删原文件）。"""
        uin = str(uin or "").strip()
        if not uin:
            return
        try:
            legacy_sp = self._session_state_path()
            per_sp = self._session_state_path_for(uin)
            if per_sp != legacy_sp and not os.path.exists(per_sp) and os.path.exists(legacy_sp):
                shutil.copy2(legacy_sp, per_sp)
        except Exception:
            pass
        try:
            hdb = str(self.cfg.get("history_db", "history.db"))
            if hdb == ":memory:":
                return
            legacy_db = hdb if os.path.isabs(hdb) else os.path.join(BASE_DIR, hdb)
            new_db = self._account_db_path(uin)
            if new_db != legacy_db and not os.path.exists(new_db) and os.path.isfile(legacy_db):
                import sqlite3
                src = sqlite3.connect(legacy_db, timeout=5)
                try:
                    dst = sqlite3.connect(new_db, timeout=5)
                    try:
                        src.backup(dst)
                    finally:
                        dst.close()
                finally:
                    src.close()
        except Exception:
            pass

    def _read_state_file(self):
        try:
            with open(self._session_state_path_for(getattr(self, "account_uin", "")), "r", encoding="utf-8") as f:
                saved = json.load(f)
            return saved if isinstance(saved, dict) else {}
        except Exception:
            return {}

    def _read_saved_sessions(self):
        saved = self._read_state_file()
        sess = saved.get("sessions")
        return sess if isinstance(sess, list) else []

    def _load_session_state(self):
        """启动时恢复各会话最近活跃时间/摘要与置顶列表。"""
        saved = self._read_state_file()
        lm_map = saved.get("last_msgs") if isinstance(saved.get("last_msgs"), dict) else {}
        # 兼容旧版扁平格式 {"group:123": {...}}
        for k, v in saved.items():
            if isinstance(v, dict) and v.get("ts") and k not in lm_map:
                lm_map[k] = v
        for s in self.sessions:
            lm = lm_map.get(f"{s['type']}:{s['id']}")
            if isinstance(lm, dict) and lm.get("ts"):
                self.last_msgs[s["index"]] = lm
            if isinstance(lm, dict) and lm.get("msg_id") and lm.get("self_ts"):
                self.last_self_msg[s["index"]] = lm["msg_id"]
        pins = saved.get("pinned")
        if isinstance(pins, list):
            self.pinned_keys = set(str(x) for x in pins)

    def _save_session_state_locked(self):
        try:
            by_key = {}
            sess = []
            for s in self.sessions:
                if s["type"] in ("group", "private"):
                    sess.append({"type": s["type"], "id": s["id"]})
                lm = self.last_msgs.get(s["index"])
                if lm:
                    by_key[f"{s['type']}:{s['id']}"] = lm
            payload = {
                "sessions": sess,
                "last_msgs": by_key,
                "pinned": sorted(self.pinned_keys),
            }
            sp = self._session_state_path_for(getattr(self, "account_uin", ""))
            tmp = sp + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, sp)
        except Exception:
            pass

    def sync_recent_contacts(self, timeout=4):
        """调用 NapCat /get_recent_contact 拉取 QQ 真实最近会话列表，刷新各会话 last_ts 用于活跃排序。"""
        now = time.time()
        if now - getattr(self, "_last_rc_sync", 0.0) < 2.0:
            return
        self._last_rc_sync = now
        j = self.call_onebot("/get_recent_contact", {}, timeout=timeout)
        items = (j or {}).get("data") or []
        if not isinstance(items, list):
            return
        with self.lock:
            changed = False
            for it in items:
                try:
                    if not isinstance(it, dict):
                        continue
                    lm0 = it.get("lastestMsg") or {}
                    if not isinstance(lm0, dict):
                        lm0 = {}
                    if it.get("chatType") == 2 or lm0.get("message_type") == "group":
                        stype = "group"
                        sid = int(it.get("peerUin") or lm0.get("group_id") or 0)
                    else:
                        stype = "private"
                        sid = int(it.get("peerUin") or lm0.get("user_id") or 0)
                    if not sid:
                        continue
                    ts = float(it.get("msgTime") or lm0.get("time") or 0)
                    idx = self._ensure_session_locked(stype, sid)
                    prev = self.last_msgs.get(idx)
                    if prev and prev.get("ts", 0) >= ts:
                        continue
                    text, _img = self.extract_text(lm0) if lm0 else ("", "")
                    sender = it.get("sendMemberName") or it.get("sendNickName") or (lm0.get("sender", {}) or {}).get("nickname", "")
                    sender = str(sender or "")[:6]
                    self.last_msgs[idx] = {
                        "sender": sender,
                        "text": (text or "").replace("\n", " ")[:40],
                        "time": time.strftime("%H:%M:%S", time.localtime(ts)) if ts else "",
                        "ts": ts,
                    }
                    changed = True
                except Exception:
                    continue
            if changed:
                # 新从 QQ 最近会话带进来的群/好友若还没标题，补一次已有通讯录标题
                self.refresh_titles_locked()
                self._save_session_state_locked()

    def push_ambient(self, lines):
        with self.lock:
            for ln in lines:
                self.aseq += 1
                self.ambient.append({"aseq": self.aseq, "kind": ln["kind"], "text": ln["text"]})

    def start_ambient_worker(self):
        if self.ambient_running:
            return
        self.ambient_running = True
        self.ambient_thread = threading.Thread(target=self._ambient_loop, daemon=True)
        self.ambient_thread.start()

    def _ambient_loop(self):
        while self.ambient_running:
            if not self.cfg.get("fake_log_enabled", False):
                time.sleep(1.0)
                continue
            chunk = self.engine.next_ambient_chunk()
            for ln in chunk:
                if not self.cfg.get("fake_log_enabled", False):
                    break
                self.push_ambient([ln])
                time.sleep(random.uniform(0.12, 0.32))
            time.sleep(random.uniform(2.2, 4.8))

    def poll(self, after_seq, after_amb=0):
        with self.lock:
            msgs = [m for m in self.messages if m["seq"] > after_seq]
            ambs = [a for a in self.ambient if a["aseq"] > after_amb]
            return {
                "messages": msgs,
                "ambient": ambs,
                "last_seq": self.seq,
                "last_amb": self.aseq,
                "scenario": self.engine.scenario,
                "scenario_label": SCENARIO_LABELS.get(self.engine.scenario, ""),
                "scenario_list": SCENARIOS,
                "sessions_count": len(self.sessions),
            }

    def clear(self):
        with self.lock:
            self.messages.clear()
            self.unread_counts.clear()
            self.mention_counts.clear()
            return self.seq

    def public_sessions(self):
        with self.lock:
            out = []
            for s in self.sessions:
                idx = s["index"]
                lm = self.last_msgs.get(idx)
                out.append({
                    "index": idx, "type": s["type"], "id": s["id"],
                    "fake_path": s["fake_path"], "title": s.get("title", ""),
                    "unread": self.unread_counts.get(idx, 0),
                    "mentions": self.mention_counts.get(idx, 0),
                    "pinned": f"{s['type']}:{s['id']}" in self.pinned_keys,
                    "last_msg": lm,
                    "last_ts": lm["ts"] if lm else 0,
                })
            return out

    def mark_session_read(self, session_index):
        try:
            idx = int(session_index)
        except Exception:
            return
        with self.lock:
            self.unread_counts[idx] = 0
            self.mention_counts[idx] = 0

    def _self_uin(self, ev=None):
        ev = ev or {}
        return str(self.login_info.get("user_id") or self.last_uin or ev.get("self_id") or "")

    def _is_mentioned_me(self, ev):
        """检测消息里是否有 at 段指向当前登录 QQ（排除自己发给自己的）。"""
        self_uin = self._self_uin(ev)
        if not self_uin:
            return False
        sender_id = str(ev.get("user_id") or "")
        if sender_id and sender_id == self_uin:
            return False
        msg = ev.get("message")
        if isinstance(msg, list):
            for seg in msg:
                if isinstance(seg, dict) and seg.get("type") == "at":
                    d = seg.get("data")
                    d = d if isinstance(d, dict) else {}
                    if str(d.get("id") or "") == self_uin:
                        return True
        raw = str(ev.get("raw_message") or (msg if isinstance(msg, str) else ""))
        if raw and "[CQ:at," in raw:
            for m in re.finditer(r"\[CQ:at,([^\]]*)\]", raw):
                mi = re.search(r"(?:^|,)id=([^,\]]+)", m.group(1))
                if mi and mi.group(1).strip() == self_uin:
                    return True
        return False

    def extract_text(self, ev):
        msg = ev.get("message")
        parts = []
        img_url = ""
        self_uin = self._self_uin(ev)
        if isinstance(msg, list):
            for seg in msg:
                if not isinstance(seg, dict):
                    continue
                t = seg.get("type", "")
                d = seg.get("data", {}) or {}
                if not isinstance(d, dict):
                    d = {"text": str(d)}
                if t == "text":
                    parts.append(str(d.get("text", "")))
                elif t in ("face", "emoji"):
                    fid = d.get("id", "")
                    parts.append(qq_face_emoji(fid))
                elif t == "mface":
                    summary = str(d.get("summary") or "").strip()
                    parts.append(f"[{summary[:12]}]" if summary else "[表情包]")
                elif t == "image":
                    parts.append("[图片]")
                    if d.get("url"):
                        img_url = d["url"]
                    elif d.get("file") and str(d["file"]).startswith("http"):
                        img_url = d["file"]
                elif t == "face":
                    parts.append("[表情]")
                elif t == "at":
                    target = str(d.get("id") or "").strip()
                    if target and self_uin and target == self_uin:
                        parts.append("@我 ")
                    elif target == "all":
                        parts.append("@全体成员 ")
                    elif target:
                        parts.append(f"@{target} ")
                    else:
                        parts.append("@user ")
                elif t == "record":
                    parts.append("[语音]")
                elif t == "video":
                    parts.append("[视频]")
                elif t == "json":
                    parts.append("[卡片]")
                elif t == "reply":
                    pass
                else:
                    parts.append(f"[{t or 'msg'}]")
        else:
            raw = ev.get("raw_message", "")
            raw = str(raw) if raw is not None else ""
            if not raw and isinstance(msg, str):
                raw = msg
            def repl(m):
                mm = m.group(1)
                tail = m.group(2) or ""
                if mm in ("face", "emoji"):
                    mi = re.search(r"(?:^|,)id=([^,\]]+)", tail)
                    return qq_face_emoji(mi.group(1)) if mi else "[表情]"
                if mm == "mface":
                    return "[表情包]"
                if mm == "at":
                    mi = re.search(r"(?:^|,)id=([^,\]]+)", tail)
                    target = mi.group(1).strip() if mi else ""
                    if target and self_uin and target == self_uin:
                        return "@我 "
                    if target == "all":
                        return "@全体成员 "
                    return f"@{target} " if target else "@user "
                return {
                    "image": "[图片]", "record": "[语音]",
                    "video": "[视频]", "file": "[文件]", "at": "@user",
                }.get(mm, "[msg]")
            if "image" in raw and "[CQ:" in raw:
                m = re.search(r"\[CQ:image,[^\]]*url=([^,\]]+)", raw)
                if m:
                    img_url = m.group(1)
            parts.append(re.sub(r"\[CQ:([a-zA-Z0-9_]+)((?:,[^\]]*)?)\]", repl, raw))
        text = "".join(parts)
        text = re.sub(r"\s*\n+\s*", " / ", text).strip()
        return text, img_url

    def handle_onebot_event(self, ev):
        if not isinstance(ev, dict):
            return
        self.last_event_ts = time.time()
        if ev.get("post_type") == "notice" and ev.get("notice_type") in ("group_recall", "friend_recall"):
            mid = ev.get("message_id")
            if ev.get("notice_type") == "group_recall" and ev.get("group_id"):
                self._push_recall_notice("group", ev.get("group_id"), mid, fallback_sender=str(ev.get("user_id") or ""))
            else:
                stype = "group" if ev.get("group_id") else "private"
                sid = ev.get("group_id") or ev.get("user_id")
                self._push_recall_notice(stype, sid, mid)
            return
        sid_ev = ev.get("self_id")
        if sid_ev and not self._qr_exclusive_active() and (str(sid_ev) != self.last_uin or (self.account_uin and str(sid_ev) != self.account_uin)):
            try:
                self.remember_uin(str(sid_ev))
            except Exception:
                pass
        ptype = ev.get("post_type")
        if ptype not in ("message", "message_sent"):
            return
        self_id = str(ev.get("self_id", ""))
        sender_id = str(ev.get("user_id", ""))
        is_self = (ptype == "message_sent") or (self_id and sender_id == self_id)
        text, img_url = self.extract_text(ev)
        if not text:
            return

        # 去重：如果是刚通过本工具 API 发出的消息，跳过上报回显
        now_ts = time.time()
        with self.lock:
            self.recent_sent = deque(
                [(t, ts) for (t, ts) in self.recent_sent if now_ts - ts < 15],
                maxlen=50,
            )
            if is_self:
                for (t, _ts) in self.recent_sent:
                    if t == text:
                        return

        mtype = ev.get("message_type", "group")
        if mtype == "group":
            stype = "group"
            sid = ev.get("group_id")
        elif mtype == "private":
            stype = "private"
            sid = ev.get("user_id")
        else:
            return
        if not sid:
            return
        sender = ev.get("sender", {}) or {}
        nickname = sender.get("card") or sender.get("nickname") or ""
        self.push_message(stype, sid, sender_id, nickname, text, is_self=is_self, image_url=img_url,
                          msg_id=ev.get("message_id"), ts_epoch=ev.get("time"), mentioned=self._is_mentioned_me(ev))

    # ---------- 上次账号记忆与免扫码快速登录 ----------
    def _login_state_file(self):
        return os.path.join(BASE_DIR, "login_state.json")

    def _read_login_state_dict(self):
        try:
            p = self._login_state_file()
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                return d if isinstance(d, dict) else {}
        except Exception:
            pass
        return {}

    def _write_login_state_dict(self, d):
        try:
            tmp = self._login_state_file() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self._login_state_file())
        except Exception:
            pass

    def _load_last_uin(self):
        return str(self._read_login_state_dict().get("last_uin") or "")

    def _upsert_account_registry(self, uin, nickname="", touch=True):
        uin = str(uin or "").strip()
        if not uin or not uin.isdigit():
            return
        d = self._read_login_state_dict()
        accts = d.get("accounts") if isinstance(d.get("accounts"), dict) else {}
        prev = accts.get(uin) if isinstance(accts.get(uin), dict) else {}
        nick = str(nickname or prev.get("nickname") or "")
        need_write = (
            d.get("last_uin") != uin
            or uin not in accts
            or prev.get("nickname", "") != nick
            or not os.path.exists(self._login_state_file())
        )
        last_login = float(prev.get("last_login") or 0)
        if touch:
            last_login = time.time()
            if time.time() - float(prev.get("last_login") or 0) > 5.0:
                need_write = True
        entry = {"uin": uin, "nickname": nick, "last_login": last_login}
        accts[uin] = entry
        d["accounts"] = accts
        d["last_uin"] = uin
        d["updated_at"] = time.time()
        if need_write:
            self._write_login_state_dict(d)

    def switch_account_storage(self, uin, nickname=""):
        """把内存会话列表、未读/置顶/最近消息、目录缓存和 SQLite 历史库切换到指定账号专属存储。
        不同 QQ 号之间互不串会话、互不串历史存档；每个账号重启后仍能恢复自己的会话列表。"""
        uin = str(uin or "").strip()
        if not uin or not uin.isdigit():
            return False
        with self.lock:
            if self.account_uin == uin:
                return False
            # 1) 持久化旧账号会话状态并关闭旧库
            if self.account_uin:
                try:
                    self._save_session_state_locked()
                except Exception:
                    pass
            try:
                self.hist_store.close()
            except Exception:
                pass

            # 2) 清空所有账号相关内存态，防止切号后串群、串历史
            self.sessions = []
            self._session_seq = 0
            self.groups = []
            self.friends = []
            self.login_info = {}
            self.unread_counts = {}
            self.mention_counts = {}
            self.last_msgs = {}
            self.last_self_msg = {}
            self.pinned_keys = set()
            self.messages.clear()
            self.recent_sent.clear()
            self._last_rc_sync = 0.0
            self.account_uin = uin

            # 3) 打开该账号自己的历史库（绝不重复迁移别的账号的旧 history.db）
            self.hist_store = HistoryStore(self._account_db_path(uin),
                                          max_rows=self.cfg.get("history_max_rows", 50000),
                                          max_age_days=self.cfg.get("history_max_days", 30))

            # 4) 恢复该账号上次保存的会话列表与置顶/摘要
            for item in self._read_saved_sessions():
                try:
                    t = item.get("type", "group")
                    tid = int(item.get("id", 0))
                    if tid and t in ("group", "private"):
                        self._ensure_session_locked(t, tid)
                except Exception:
                    pass
            self._load_session_state()
            return True

    def remember_uin(self, uin, nickname=""):
        uin = str(uin or "").strip()
        if not uin or not uin.isdigit():
            return
        self.last_uin = uin
        self._upsert_account_registry(uin, nickname, touch=True)
        if uin != self.account_uin:
            self.switch_account_storage(uin, nickname)
        # 同步到 NapCat 的自动登录账号设置（webui.json + 运行中的 WebUI 内存）
        self.set_napcat_auto_login(uin, force=True)

    def set_default_account(self, uin):
        """设置 fish-man 启动/无参免扫码默认恢复的账号（不传或空字符串则跟随最近登录账号）。"""
        uin = str(uin or "").strip()
        if uin and not uin.isdigit():
            return {"ok": False, "message": "QQ 号格式不正确"}
        d = self._read_login_state_dict()
        d["default_uin"] = uin
        self._write_login_state_dict(d)
        self.default_uin = uin
        if uin:
            self.set_napcat_auto_login(uin)
        return {"ok": True, "default_uin": uin}

    def _qr_exclusive_active(self):
        return time.time() < getattr(self, "_qr_exclusive_until", 0.0)

    def set_napcat_auto_login(self, uin, force=False):
        if self._qr_exclusive_active() and not force:
            return  # 扫码页期间任何后台逻辑都不得改写 NapCat 自动登录目标
        uin = str(uin or "")
        if not uin:
            return
        info = self.napcat_webui_info()
        # 1) 写磁盘 webui.json（NapCat 下次冷启动读取）
        wpath = os.path.join(self.cfg.get("napcat_dir", ""), "config", "webui.json")
        try:
            wcfg = json.load(open(wpath, "r", encoding="utf-8")) if os.path.exists(wpath) else {}
            if wcfg.get("autoLoginAccount") != uin:
                wcfg["autoLoginAccount"] = uin
                with open(wpath, "w", encoding="utf-8") as f:
                    json.dump(wcfg, f, ensure_ascii=False, indent=4)
        except Exception:
            pass
        # 2) 若 WebUI 正在运行，调官方接口更新内存并持久化（节流，避免重复调用）
        if info.get("reachable") and self._last_autologin_push != uin:
            try:
                rj = self.webui_api("/api/QQLogin/SetQuickLoginQQ", {"uin": uin})
                if rj and rj.get("code") == 0:
                    self._last_autologin_push = uin
            except Exception:
                pass

    def check_qq_login_status(self):
        j = self.webui_api("/api/QQLogin/CheckLoginStatus")
        return (j or {}).get("data") or {}

    def _get_quick_login_map(self):
        """从 NapCat WebUI 获取支持免扫码快速登录的账号映射 {uin: item}。优先用带昵称的 New 接口。"""
        quick_map = {}
        try:
            rj = self.webui_api("/api/QQLogin/GetQuickLoginListNew", {})
            if rj and rj.get("code") == 0 and isinstance(rj.get("data"), list):
                for it in rj["data"]:
                    if isinstance(it, dict) and str(it.get("uin") or "").isdigit():
                        u = str(it["uin"])
                        # NapCat 列表可能混有 isQuickLogin=False 的项，统一按字段过滤（字段缺失视为 True）
                        if it.get("isQuickLogin", True):
                            quick_map[u] = it
        except Exception:
            pass
        if not quick_map:
            try:
                rj = self.webui_api("/api/QQLogin/GetQuickLoginList", {})
                if rj and rj.get("code") == 0 and isinstance(rj.get("data"), list):
                    for u in rj["data"]:
                        u = str(u or "").strip()
                        if u.isdigit():
                            quick_map[u] = {"uin": u, "nickName": "", "isQuickLogin": True}
            except Exception:
                pass
        return quick_map

    def _current_logged_uin(self):
        """获取当前已登录的 QQ 号（优先走 WebUI 内核信息，避免 OneBot 端口尚未起来时拿不到）。"""
        try:
            rj = self.webui_api("/api/QQLogin/GetQQLoginInfo", {})
            d = (rj or {}).get("data") or {}
            u = str(d.get("uin") or d.get("user_id") or "").strip()
            if u.isdigit():
                return u
        except Exception:
            pass
        try:
            info_j = self.call_onebot("/get_login_info", {}, timeout=4)
            u = str((info_j.get("data") or {}).get("user_id") or "").strip()
            return u if u.isdigit() else ""
        except Exception:
            return ""

    def list_login_accounts(self):
        """合并本地多账号记忆库与 NapCat 实时免扫码列表，供 TUI 选号界面展示。"""
        running = self.ensure_napcat_running(15)
        quick_map = self._get_quick_login_map() if running else {}
        is_login = False
        cur_uin = ""
        if running:
            try:
                st = self.check_qq_login_status()
                is_login = bool(st.get("isLogin"))
            except Exception:
                pass
            if is_login:
                cur_uin = self._current_logged_uin()

        d = self._read_login_state_dict()
        saved_accts = d.get("accounts") if isinstance(d.get("accounts"), dict) else {}
        default_uin = str(d.get("default_uin") or self.default_uin or "")
        last_uin = str(d.get("last_uin") or self.last_uin or "")

        all_uins = set(saved_accts.keys()) | set(quick_map.keys())
        for extra in (last_uin, default_uin, cur_uin):
            if extra and extra.isdigit():
                all_uins.add(extra)

        items = []
        for u in all_uins:
            if not str(u).isdigit():
                continue
            u = str(u)
            sav = saved_accts.get(u) or {}
            q = quick_map.get(u) or {}
            nick = q.get("nickName") or sav.get("nickname") or ""
            is_online = bool(is_login and cur_uin and u == cur_uin)
            items.append({
                "uin": u,
                "nickname": nick,
                "is_quick_login": bool(u in quick_map) or is_online,
                "is_auto_login": bool(q.get("isAutoLogin")),
                "online": is_online,
                "is_default": bool(default_uin and u == default_uin),
                "is_last": bool(last_uin and u == last_uin),
                "last_login": float(sav.get("last_login") or 0),
            })
        items.sort(key=lambda a: (
            0 if a["online"] else 1,
            0 if a["is_quick_login"] else 1,
            -(a["last_login"] or 0),
        ))
        return {
            "ok": True, "running": running, "logged_in": is_login, "current_uin": cur_uin,
            "last_uin": last_uin, "default_uin": default_uin, "accounts": items,
        }

    def _kill_napcat_process(self, wait_sec=10):
        """精确杀掉监听 NapCat WebUI 端口的 node.exe 进程树（不误伤其它 node），用于跨账号切换重启。"""
        info = self.napcat_webui_info()
        host, port = info["host"], info["port"]
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        pids = set()
        try:
            cp = subprocess.run(["netstat", "-ano"], capture_output=True, creationflags=no_window, timeout=8)
            out = (cp.stdout or b"").decode("gbk", errors="ignore")
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[3].upper() == "LISTENING" and parts[1].endswith(f":{port}"):
                    pid_s = parts[-1]
                    if pid_s.isdigit() and int(pid_s) > 0:
                        pids.add(pid_s)
        except Exception:
            pass
        for pid in pids:
            try:
                tp = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                                    capture_output=True, creationflags=no_window, timeout=6)
                tname = (tp.stdout or b"").decode("gbk", errors="ignore").lower()
                if "node" not in tname:
                    continue
                subprocess.run(["taskkill", "/PID", pid, "/T", "/F"],
                               capture_output=True, creationflags=no_window, timeout=10)
            except Exception:
                pass
        deadline = time.time() + wait_sec
        while time.time() < deadline:
            if not self._tcp_open(host, port, timeout=0.6):
                break
            time.sleep(0.4)
        self._webui_cred = ""
        self._last_napcat_spawn = 0.0
        return True

    def _sync_directory_retry(self, attempts=6, timeout=10):
        last_err = None
        for _ in range(attempts):
            try:
                return self.sync_directory(timeout=timeout)
            except Exception as e:
                last_err = e
                time.sleep(0.8)
        raise last_err if last_err else RuntimeError("同步通讯录失败")

    def _submit_set_quick_login(self, target):
        """在后台守护线程中调用 NapCat SetQuickLogin，结果由外部轮询 CheckLoginStatus 判定。"""
        def _do():
            try:
                self.webui_api("/api/QQLogin/SetQuickLogin", {"uin": str(target)}, timeout=20)
            except Exception:
                pass
        threading.Thread(target=_do, daemon=True).start()

    def _finish_switch_success(self, target, method, fallback_nick=""):
        # 先切存储上下文（清掉旧账号会话/群好友缓存），再同步目标账号通讯录，彻底避免串号
        self.remember_uin(target, fallback_nick)
        try:
            self.ensure_onebot_provisioned(hot_apply=True, extra_uins=[target])
        except Exception:
            pass
        try:
            info, groups, friends = self._sync_directory_retry(attempts=6, timeout=10)
            uin_real = str(info.get("user_id") or target)
            nick = info.get("nickname", "") or fallback_nick
            if uin_real != target:
                raise RuntimeError(f"登录到 {uin_real} 与目标 {target} 不一致")
            self.remember_uin(uin_real, nick)
        except Exception as e:
            return {
                "ok": True, "logged_in": True, "method": method, "partial": True,
                "uin": target, "uin_masked": f"{target[:3]}****{target[-3:]}" if len(target) >= 7 else target,
                "nickname": fallback_nick, "group_count": 0, "friend_count": 0,
                "sessions": self.public_sessions(),
                "warning": f"已登录但同步通讯录暂时失败：{e}（稍后输 /login 重试）",
            }
        return {
            "ok": True, "logged_in": True, "method": method,
            "uin": uin_real, "uin_masked": f"{uin_real[:3]}****{uin_real[-3:]}" if len(uin_real) >= 7 else uin_real,
            "nickname": info.get("nickname", ""), "group_count": len(groups), "friend_count": len(friends),
            "sessions": self.public_sessions(),
        }

    def switch_to_account(self, uin, wait_sec=35):
        """免扫码切换/登录指定 QQ 账号（无需二维码）：
        - 已是目标账号在线：直接复用并同步；
        - 当前未登录：直接 SetQuickLogin 免扫码登录；
        - 当前已登录别的 QQ：先验证目标号有免扫码资格（没有则不碰当前在线状态），
          再无窗口重启 NapCat（携带 -q 目标号）完成免扫码切换。"""
        with self._switch_lock:
            self._qr_exclusive_until = 0.0  # 明确切换账号优先于扫码独占态
            target = str(uin or "").strip()
            if not target or not target.isdigit():
                return {"ok": False, "logged_in": False, "reason": "bad_uin",
                        "message": "请提供有效的 QQ 号（纯数字）"}
            running = self.ensure_napcat_running(20)
            if not running:
                return {"ok": False, "logged_in": False, "reason": "napcat_not_running",
                        "message": "NapCat 未能启动或未安装：可先运行 python setup_napcat.py 一键部署"}
            try:
                self.ensure_onebot_provisioned(hot_apply=True, extra_uins=[target])
            except Exception:
                pass

            try:
                st = self.check_qq_login_status()
            except Exception:
                st = {}
            is_login = bool(st.get("isLogin"))
            cur_uin = self._current_logged_uin() if is_login else ""

            quick_map = self._get_quick_login_map()
            q_nick = (quick_map.get(target) or {}).get("nickName", "")

            if is_login and cur_uin == target:
                res = self._finish_switch_success(target, "already", q_nick)
                res["already"] = True
                return res

            # 非当前在线账号，必须先有免扫码凭证，避免把当前在线号踢掉却登不上新号
            if target not in quick_map:
                return {
                    "ok": False, "logged_in": False, "need_qr": True,
                    "reason": "not_quick_loginable",
                    "message": f"账号 {target} 当前不在 QQ 免扫码列表中（可能未在本机登录过或凭证已过期），请扫码登录一次（按 S）",
                }

            restarted = False
            if is_login:
                # 已登录别的账号：NapCat SetQuickLogin 在已登录态会直接拒绝，必须重启进程切号。
                # 注意：此处不改 webui.json 的 autoLoginAccount，只有真正登录成功后才由 remember_uin 写入，
                # 避免目标号失败时把下次开机自启也污染成失败账号。
                self.persist_sessions()
                try:
                    self._kill_napcat_process(wait_sec=10)
                except Exception as e:
                    return {"ok": False, "logged_in": False, "reason": "restart_failed",
                            "message": f"切换账号时停止旧 NapCat 失败：{e}"}
                restarted = True
                running = self.ensure_napcat_running(wait_sec=25, quick_uin=target)
                if not running:
                    return {"ok": False, "logged_in": False, "reason": "restart_failed",
                            "message": "切换账号后 NapCat 重启超时，请重试或运行 python tui.py --setup-napcat 检查环境"}
            else:
                # 未登录状态：后台线程发 SetQuickLogin（QQ 内核冲突时会挂起 promise 不返回 HTTP，不能同步死等），
                # 主循环统一靠 CheckLoginStatus 的 isLogin / loginError 判断成败，2~5 秒内给出结果。
                self._submit_set_quick_login(target)

            deadline = time.time() + max(wait_sec, 20)
            fallback_sent = False
            start_poll = time.time()
            last_err = ""
            while time.time() < deadline:
                time.sleep(0.8)
                try:
                    st = self.check_qq_login_status()
                    if st.get("isLogin"):
                        return self._finish_switch_success(target, "switch_restart" if restarted else "quick_login", q_nick)
                    err_text = str(st.get("loginError") or "")
                    if "无法重复登录" in err_text or ("已登录" in err_text and "不能重复" in err_text):
                        mc = re.search(r"当前账号\((\d+)\)", err_text)
                        cu = mc.group(1) if mc else target
                        return {
                            "ok": False, "logged_in": False, "conflict": True, "need_qr": False,
                            "reason": "account_conflict", "conflict_uin": cu,
                            "detail": f"目标账号 {cu} 与本机电脑官方 QQ 重复登录冲突，关闭官方 QQ 后重试即可",
                            "message": "检测到官方QQ已登录, 请关闭",
                        }
                    if err_text and st.get("loginPhase") == "waiting_qrcode":
                        last_err = err_text
                        if time.time() - start_poll > 6.0 and ("失效" in err_text or "过期" in err_text):
                            return {"ok": False, "logged_in": False, "need_qr": True,
                                    "reason": "credential_expired",
                                    "message": f"该账号免扫码凭证已失效（{err_text}），请换一个号或按 S 扫码重新登录"}
                except Exception as e:
                    last_err = str(e)
                # 重启后 NapCat 内部 -q 快速登录若未触发（例如登录服务初始化时机较晚），用 SetQuickLogin 兜底一次
                if restarted and not fallback_sent and time.time() - start_poll > 8.0:
                    fallback_sent = True
                    self._submit_set_quick_login(target)
            return {"ok": False, "logged_in": False, "need_qr": True,
                    "reason": "quick_login_timeout",
                    "message": f"免扫码登录超时（{last_err or '凭证可能已过期'}），可按 S 扫码登录"}

    def try_quick_login(self, uin=None, wait_sec=15):
        """免扫码快速登录：指定 uin 时直接切换/登录该账号；不传时恢复默认账号或最近登录账号。
        与切号、扫码准备共用 _switch_lock，并在扫码页独占期间拒绝后台自动登录。"""
        with self._switch_lock:
            if self._qr_exclusive_active():
                return {"ok": False, "logged_in": False, "reason": "qr_exclusive_active",
                        "message": "扫码登录页进行中，已暂停后台自动免扫码恢复"}
            target = str(uin or self.default_uin or self.last_uin or "").strip()
            if uin:
                return self.switch_to_account(target, wait_sec=max(wait_sec, 30))

            running = self.ensure_napcat_running(15)
            if not running:
                return {"ok": False, "logged_in": False, "reason": "napcat_not_running",
                        "message": "NapCat 未能启动或未安装：可先运行 python setup_napcat.py 一键部署，或在 config.local.json 中设置 napcat_dir"}
            # 无参自动登录：NapCat 刚拉起时 WebUI 已可访问但 QQ 内核自登可能还要几秒，
            # 先给最多 12 秒宽限轮询看是否有任意账号正在上线；有则直接复用，绝不打断去切别的号。
            grace_deadline = time.time() + 12.0
            while time.time() < grace_deadline:
                try:
                    st = self.check_qq_login_status()
                    if st.get("isLogin"):
                        cur_uin = self._current_logged_uin() or target
                        if cur_uin:
                            self.remember_uin(cur_uin)
                        try:
                            info, groups, friends = self.sync_directory()
                            return {"ok": True, "logged_in": True, "already": True, "method": "already",
                                    "group_count": len(groups), "friend_count": len(friends),
                                    "nickname": info.get("nickname", "")}
                        except Exception:
                            return {"ok": True, "logged_in": True, "already": True, "method": "already"}
                except Exception:
                    pass
                time.sleep(1.0)
            if not target:
                return {"ok": False, "logged_in": False, "reason": "no_saved_account",
                        "message": "还没有保存过登录账号，请扫码一次（之后会记住并自动登录）"}
            return self.switch_to_account(target, wait_sec=max(wait_sec, 20))

    def _tcp_open(self, host, port, timeout=1.2):
        try:
            with socket.create_connection((host, int(port)), timeout=timeout):
                return True
        except Exception:
            return False

    def napcat_webui_info(self):
        nd = self.cfg.get("napcat_dir", "")
        wpath = os.path.join(nd, "config", "webui.json")
        wcfg = {}
        if os.path.exists(wpath):
            try:
                with open(wpath, "r", encoding="utf-8") as f:
                    wcfg = json.loads(f.read())
            except Exception:
                pass
        host = wcfg.get("host") or "127.0.0.1"
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        port = int(wcfg.get("port") or 6099)
        token = wcfg.get("token") or ""
        prefix = wcfg.get("prefix") or ""
        base = f"http://{host}:{port}{prefix}" if prefix else f"http://{host}:{port}"
        url = f"{base}/webui?token={token}" if token else f"{base}/webui"
        return {"url": url, "host": host, "port": port, "token": token, "prefix": prefix, "reachable": self._tcp_open(host, port)}

    def qr_image_path(self):
        nd = self.cfg.get("napcat_dir", "")
        p = os.path.join(nd, "cache", "qrcode.png")
        return p if os.path.exists(p) else ""

    def prepare_qr_login(self):
        """开启扫码独占期并串行执行二维码准备，杜绝后台自动登录/重启并发抢回旧号。"""
        with self._switch_lock:
            self._qr_exclusive_until = time.time() + 300.0
            return self._prepare_qr_login_impl()

    def _prepare_qr_login_impl(self):
        """为「扫码登录新账号」准备全新二维码。
        NapCat 在已有 QQ 在线时会拒绝 RefreshQRcode（QQ Is Logined）；因此若当前有号在线，
        先保存会话并临时清空 webui.json autoLoginAccount（防止重启后自动登回旧号），
        再无窗口重启 NapCat 到未登录态，主动刷新并等待新的 qrcode.png 写入完成。"""
        prev_uin = ""
        restarted = False
        running = bool(self.napcat_webui_info().get("reachable"))
        if not running:
            running = self.ensure_napcat_running(20)
            if not running:
                return {"ok": False, "running": False, "has_qrcode": False, "qrcode_url": None,
                        "message": "未找到或未能启动 NapCat：可先运行 python setup_napcat.py 自动部署"}

        is_login = False
        try:
            is_login = bool(self.check_qq_login_status().get("isLogin"))
        except Exception:
            is_login = bool(self.login_info)
        if is_login:
            prev_uin = self._current_logged_uin()
            try:
                self.persist_sessions()
            except Exception:
                pass
            # 只改磁盘 webui.json：进程马上会被停掉，重启后 WebUI 不会自动登录旧账号
            try:
                wpath = os.path.join(self.cfg.get("napcat_dir", ""), "config", "webui.json")
                wcfg = json.load(open(wpath, "r", encoding="utf-8")) if os.path.exists(wpath) else {}
                wcfg["autoLoginAccount"] = ""
                with open(wpath, "w", encoding="utf-8") as f:
                    json.dump(wcfg, f, ensure_ascii=False, indent=4)
            except Exception:
                pass
            try:
                self._kill_napcat_process(wait_sec=10)
            except Exception:
                pass
            self._last_napcat_spawn = 0.0
            running = self.ensure_napcat_running(wait_sec=25, quick_uin="")
            restarted = True
            if not running:
                return {"ok": False, "running": False, "has_qrcode": False, "qrcode_url": None,
                        "restarted": True, "restarted_from_uin": prev_uin,
                        "message": "为扫码重启 NapCat 超时，请按 R 重试（之前的账号可回账号面板免扫码恢复）"}

        raw_qp = os.path.join(self.cfg.get("napcat_dir", ""), "cache", "qrcode.png")
        before_mt = os.path.getmtime(raw_qp) if os.path.isfile(raw_qp) else 0
        refreshed = False
        if running:
            try:
                rj = self.webui_api("/api/QQLogin/RefreshQRcode", {}, timeout=15)
                refreshed = (rj or {}).get("code") == 0
            except Exception:
                refreshed = False

        qp = ""
        grace_deadline = time.time() + 5.0  # 极端情况下 mtime 未变也接受现有文件兜底，绝不无限等待
        deadline = grace_deadline + 3.0
        while running and time.time() < deadline:
            if os.path.isfile(raw_qp) and os.path.getsize(raw_qp) > 100:
                mt = os.path.getmtime(raw_qp)
                if not refreshed or mt != before_mt or time.time() >= grace_deadline:
                    qp = raw_qp
                    break
            time.sleep(0.3)

        msg = "二维码已就绪" if qp else (
            "NapCat 已启动但二维码尚未生成（可能正在初始化登录服务），请按 R 刷新" if running
            else "NapCat 未运行"
        )
        return {
            "ok": bool(qp), "running": running, "logged_in": False,
            "restarted": restarted, "restarted_from_uin": prev_uin, "refreshed": refreshed,
            "has_qrcode": bool(qp), "qrcode_url": "/api/qrcode.png" if qp else None,
            "webui_url": self.napcat_webui_info()["url"], "message": msg,
        }

    def webui_api(self, endpoint, payload=None, timeout=10):
        info = self.napcat_webui_info()
        token = info.get("token", "")
        if not token:
            raise RuntimeError("未读取到 WebUI token")
        base = f"http://{info['host']}:{info['port']}{info.get('prefix', '')}"
        cred = getattr(self, "_webui_cred", "")
        if not cred:
            h = hashlib.sha256((token + ".napcat").encode("utf-8")).hexdigest()
            body = json.dumps({"hash": h}).encode("utf-8")
            req = urllib.request.Request(base + "/api/auth/login", data=body, headers={"Content-Type": "application/json"}, method="POST")
            with LOCAL_OPENER.open(req, timeout=8) as r:
                j = json.loads(r.read().decode("utf-8"))
            if j.get("code") != 0 or not (j.get("data") or {}).get("Credential"):
                raise RuntimeError("WebUI 登录鉴权失败: " + str(j.get("message")))
            cred = j["data"]["Credential"]
            self._webui_cred = cred
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(base + endpoint, data=body, headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + cred
        }, method="POST")
        try:
            with LOCAL_OPENER.open(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            self._webui_cred = ""
            raise RuntimeError(f"WebUI API HTTP {e.code}")

    def ensure_onebot_provisioned(self, hot_apply=True, extra_uins=None):
        """跨机器自适配 OneBot 11 网络配置：
        - 自动写 onebot11.json（及已存在的 onebot11_<uin>.json）和 .env，保证冷启动/首登后 HTTP 3000 与上报回调可用；
        - 若 NapCat 已登录且 WebUI 在线，先 GetConfig 对比，有差异才 SetConfig 热生效（幂等，不重启 NapCat、不闪断连接）。"""
        node_dir, napcat_home = resolve_napcat_dirs(self.cfg)
        self.cfg["napcat_node_dir"] = node_dir
        self.cfg["napcat_dir"] = napcat_home
        reachable = self.napcat_webui_info()["reachable"]
        if not (os.path.isfile(os.path.join(node_dir, "index.js")) or reachable):
            return {"ok": False, "installed": False, "hot_applied": False,
                    "error": "未找到 NapCat（可运行 python setup_napcat.py 一键安装，或在 config.local.json 设置 napcat_dir）"}

        try:
            http_port = urllib.parse.urlparse(self.cfg.get("onebot_http_url", "http://127.0.0.1:3000")).port or 3000
        except Exception:
            http_port = 3000
        listen_port = int(self.cfg.get("listen_port", 8765))
        callback_url = f"http://127.0.0.1:{listen_port}/onebot"
        token = self.cfg.get("onebot_access_token", "") or ""

        try:
            provision_onebot_config_files(napcat_home, http_port, callback_url, token, extra_uins=extra_uins)
        except Exception as e:
            return {"ok": False, "installed": True, "hot_applied": False, "error": f"写配置文件失败: {e}"}

        hot_applied = False
        if hot_apply and reachable:
            try:
                gj = self.webui_api("/api/OB11Config/GetConfig")
                cur = (gj or {}).get("data") if isinstance(gj, dict) else None
                # NapCat 未登录时 GetConfig 返回 code != 0（"Not Login"），此时跳过，首登成功后由 login 流程再热应用
                if gj.get("code") == 0 and isinstance(cur, dict):
                    merged = merge_onebot_network(cur, http_port, callback_url, token)
                    if merged != cur:
                        sj = self.webui_api("/api/OB11Config/SetConfig", {"config": json.dumps(merged, ensure_ascii=False)})
                        hot_applied = (sj or {}).get("code") == 0
                    else:
                        hot_applied = True  # 已经是期望配置，无需重复 SetConfig
            except Exception:
                hot_applied = False
        return {"ok": True, "installed": True, "hot_applied": hot_applied,
                "http_port": http_port, "callback_url": callback_url, "napcat_dir": napcat_home}

    def ensure_napcat_running(self, wait_sec=20, quick_uin=""):
        # 全局串行化启动，防止启动期多个后台线程同时拉起多个 index.js
        with NAPCAT_START_LOCK:
            # 先自适配目录与 OneBot 网络配置（幂等；已配好时不触发热重载）
            prov = self.ensure_onebot_provisioned(hot_apply=True)
            self._last_prov = prov
            if self.napcat_webui_info()["reachable"]:
                return True
            node_dir = os.path.normpath(prov.get("napcat_node_dir") or self.cfg.get("napcat_node_dir") or resolve_napcat_dirs(self.cfg)[0])
            node_exe = os.path.join(node_dir, "node.exe")
            if not os.path.exists(node_exe):
                # 非自包含 NapCat（NapCat.Shell.zip）可用系统 PATH 里的 node 运行
                node_exe = shutil.which("node") or ""
            index_js = os.path.join(node_dir, "index.js")
            if not node_exe or not os.path.exists(index_js):
                return False
            # 若 45 秒内刚拉起过 NapCat（WebUI 还在初始化），只等不重复拉起
            now = time.time()
            recently_spawned = now - getattr(self, "_last_napcat_spawn", 0.0) < 45.0
            if not recently_spawned:
                try:
                    flags = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                    logf = open(os.path.join(node_dir, "napcat.log"), "ab")
                    env = os.environ.copy()
                    # 禁止 NapCat 多进程 fork Worker（fork 子进程在无控制台父进程下会被 Windows 弹出可见终端窗口）
                    env["NAPCAT_DISABLE_MULTI_PROCESS"] = "1"
                    env["NAPCAT_DISABLE_MULTIPROCESSING"] = "1"
                    cmd = [node_exe, index_js]
                    if quick_uin and str(quick_uin).isdigit():
                        cmd += ["-q", str(quick_uin)]
                    try:
                        # 优先尝试脱离外层 Job Object，避免终端/运行器回收时把 NapCat 一并杀掉
                        try:
                            proc = subprocess.Popen(cmd, cwd=node_dir, creationflags=flags | 0x01000000,
                                                    stdout=logf, stderr=logf, stdin=subprocess.DEVNULL, close_fds=True, env=env)
                        except Exception:
                            proc = subprocess.Popen(cmd, cwd=node_dir, creationflags=flags,
                                                    stdout=logf, stderr=logf, stdin=subprocess.DEVNULL, close_fds=True, env=env)
                    finally:
                        logf.close()
                    self._last_napcat_spawn = time.time()
                except Exception:
                    return False
            deadline = time.time() + wait_sec
            while time.time() < deadline:
                if self.napcat_webui_info()["reachable"]:
                    return True
                time.sleep(0.5)
            return False

    def sync_directory(self, timeout=10):
        info_j = self.call_onebot("/get_login_info", {}, timeout=timeout)
        info = info_j.get("data") if isinstance(info_j, dict) else {}
        if not info or not info.get("user_id"):
            raise RuntimeError("NapCat 尚未登录 QQ（请先扫码登录）")
        groups_j = self.call_onebot("/get_group_list", {}, timeout=timeout)
        friends_j = self.call_onebot("/get_friend_list", {}, timeout=timeout)
        groups = groups_j.get("data") or []
        friends = friends_j.get("data") or []
        with self.lock:
            self.login_info = info
            self.groups = groups
            self.friends = friends
            self.refresh_titles_locked()
        return info, groups, friends

    def directory_snapshot(self, q="", kind="all"):
        q = (q or "").strip().lower()
        with self.lock:
            groups = list(self.groups)
            friends = list(self.friends)
        # 如果未同步过但本地已登录，后台线程异步同步一次，GET 请求立即返回缓存不阻塞
        if not groups and not friends and not getattr(self, "_dir_syncing", False):
            self._dir_syncing = True
            def _bg_sync():
                try:
                    self.sync_directory(timeout=6)
                except Exception:
                    pass
                finally:
                    self._dir_syncing = False
            threading.Thread(target=_bg_sync, daemon=True).start()

        def match_g(g):
            txt = f"{g.get('group_name', '')} {g.get('group_id', '')}".lower()
            return (not q) or (q in txt)

        def match_f(u):
            txt = f"{u.get('nickname', '')} {u.get('remark', '')} {u.get('user_id', '')}".lower()
            return (not q) or (q in txt)

        gs = [{"id": g["group_id"], "name": g.get("group_name", ""), "count": g.get("member_count", 0)}
              for g in groups if match_g(g)][:200] if kind in ("all", "group") else []
        fs = [{"id": u["user_id"], "name": u.get("remark") or u.get("nickname") or str(u.get("user_id")),
               "nick": u.get("nickname", "")}
              for u in friends if match_f(u)][:200] if kind in ("all", "friend") else []
        return gs, fs

    def resolve_keyword_session(self, stype, keyword):
        gs, fs = self.directory_snapshot(q=keyword, kind="group" if stype == "group" else "friend")
        lst = gs if stype == "group" else fs
        if not lst:
            raise RuntimeError(f"未找到匹配「{keyword}」的{ '群' if stype == 'group' else '好友' }（可先 /login 同步通讯录）")
        exact = [x for x in lst if str(x["name"]).lower() == keyword.lower()]
        best = exact[0] if exact else sorted(lst, key=lambda x: len(str(x["name"])))[0]
        idx = self.ensure_session(stype, best["id"])
        return idx, best["name"], len(lst)

    def call_onebot(self, endpoint, payload, timeout=6):
        base = self.cfg["onebot_http_url"].rstrip("/")
        url = base + endpoint
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        token = self.cfg.get("onebot_access_token", "")
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with LOCAL_OPENER.open(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.URLError as e:
            raise RuntimeError(f"无法连接 NapCat HTTP 服务端 ({base})：{e}")
        try:
            j = json.loads(body)
        except ValueError:
            raise RuntimeError("NapCat 返回了非 JSON 内容，请检查 HTTP 服务端地址")
        if isinstance(j, dict) and (j.get("retcode") not in (0, None) or j.get("status") == "failed"):
            raise RuntimeError(f"NapCat 请求失败 retcode={j.get('retcode')} {j.get('wording') or j.get('message') or ''}".strip())
        return j

    def send_message(self, stype, sid, text, faces=None):
        sid = int(sid)
        if not sid:
            raise RuntimeError("目标号码/群号无效")
        text = merge_surrogates(text or "")
        face_ids = []
        for f in (faces or []):
            rf = f if isinstance(f, int) else resolve_face_token(f)
            if rf is not None:
                face_ids.append(int(rf))
        segs = [{"type": "face", "data": {"id": str(fid)}} for fid in face_ids]
        if text:
            segs.append({"type": "text", "data": {"text": text}})
        if not segs:
            raise RuntimeError("empty message")
        if stype == "group":
            j = self.call_onebot("/send_group_msg", {"group_id": sid, "message": segs})
        else:
            j = self.call_onebot("/send_private_msg", {"user_id": sid, "message": segs})
        mid = (j.get("data") or {}).get("message_id") if isinstance(j, dict) else None
        echo_text = ("".join(qq_face_emoji(f) for f in face_ids) + text).strip()
        with self.lock:
            self.recent_sent.append((echo_text, time.time()))
        item, _ = self.push_message(stype, sid, sid, "", echo_text, is_self=True, msg_id=mid)
        if mid is not None:
            with self.lock:
                self.last_self_msg[item["session_index"]] = str(mid)
        return mid

    def is_group_protected(self, stype, sid):
        """判断群是否属于防误发保护名单（支持群号或群名关键词）。"""
        if stype != "group":
            return False
        rules = self.cfg.get("protected_groups") or []
        if not rules:
            return False
        s = self.get_session_by_target(stype, sid)
        title = (s.get("title") or "") if s else ""
        for r in rules:
            rs = str(r).strip()
            if rs and (rs == str(sid) or (rs in title and not rs.isdigit())):
                return True
        return False

    def get_session_by_target(self, stype, sid):
        with self.lock:
            for s in self.sessions:
                if s["type"] == stype and int(s["id"]) == int(sid):
                    return s
        return None

    def recall_last(self, session_index):
        """撤回当前会话最近一条由本工具发出的消息（NapCat /delete_msg），并同步清本地存档。"""
        sess = self.get_session(session_index)
        if not sess:
            return {"ok": False, "error": "未选择会话"}
        idx = int(session_index)
        stype, sid = sess["type"], sess["id"]
        mid = self.last_self_msg.get(idx)
        if not mid:
            rows = self.hist_store.query(stype, sid, 20)
            for r in reversed(rows):
                if r.get("is_self") and r.get("msg_id"):
                    mid = r["msg_id"]
                    break
        if not mid:
            return {"ok": False, "error": "没有找到最近本工具发出的消息可撤回"}
        try:
            payload_mid = int(mid) if str(mid).lstrip("-").isdigit() else mid
            self.call_onebot("/delete_msg", {"message_id": payload_mid}, timeout=10)
        except Exception as e:
            return {"ok": False, "error": f"撤回失败：{e}"}
        try:
            self.hist_store.delete_msg(mid)
        except Exception:
            pass
        with self.lock:
            self.last_self_msg.pop(idx, None)
        return {"ok": True}

    def toggle_pin(self, session_index):
        sess = self.get_session(session_index)
        if not sess:
            return {"ok": False, "error": "session not found"}
        key = f"{sess['type']}:{sess['id']}"
        with self.lock:
            if key in self.pinned_keys:
                self.pinned_keys.discard(key)
                pinned = False
            else:
                self.pinned_keys.add(key)
                pinned = True
            self._save_session_state_locked()
        return {"ok": True, "pinned": pinned, "sessions": self.public_sessions()}

    def search_archive(self, keyword, session_index=None, limit=15):
        keyword = str(keyword or "").strip()
        if not keyword:
            return {"ok": False, "error": "empty keyword", "lines": []}
        stype = sid = None
        if session_index is not None and int(session_index) >= 0:
            sess = self.get_session(int(session_index))
            if sess:
                stype, sid = sess["type"], sess["id"]
        rows = self.hist_store.search(keyword, stype, sid, limit)
        out = [{"kind": "dim", "text": f"---- local archive search: {len(rows)} hits for keyword ----"}]
        for r in reversed(rows):
            sname = str(r["sender_name"])[:4]
            item = {"sender_name": sname, "text": r["text"], "is_self": bool(r.get("is_self")), "time": r["time"]}
            out.extend(self.engine.code_filler(1, 2))
            out.extend(self.engine.format_chat(item))
            if r.get("recalled"):
                out.append({"kind": "yellow", "text": f"[已撤回] {sname} 的这条消息已被撤回（原话保留如上）"})
        return {"ok": True, "count": len(rows), "lines": out}

    def status_info(self):
        webui_ok = bool(self.napcat_webui_info()["reachable"])
        onebot_ok = False
        nick, uin_m = "", ""
        try:
            j = self.call_onebot("/get_login_info", {}, timeout=3)
            d = (j or {}).get("data") or {}
            if d.get("user_id"):
                onebot_ok = True
                nick = d.get("nickname", "")
                uid = str(d.get("user_id"))
                uin_m = uid[:3] + "****" + uid[-3:] if len(uid) >= 6 else uid
        except Exception:
            pass
        st = self.hist_store.stats()
        with self.lock:
            now = time.time()
            return {
                "ok": True,
                "build_id": BUILD_ID,
                "version": APP_VERSION,
                "uptime_sec": int(now - self.started_at),
                "napcat_running": webui_ok or onebot_ok,
                "webui_ok": webui_ok,
                "onebot_http_ok": onebot_ok,
                "logged_in": onebot_ok,
                "nickname": nick,
                "uin_masked": uin_m,
                "group_count": len(self.groups),
                "friend_count": len(self.friends),
                "sessions_count": len(self.sessions),
                "archive_rows": st["rows"],
                "archive_db_kb": round(st["db_bytes"] / 1024.0, 1),
                "archive_wal_kb": round(st["wal_bytes"] / 1024.0, 1),
                "archive_total_kb": round(st["total_bytes"] / 1024.0, 1),
                "archive_max_rows": st["max_rows"],
                "archive_max_days": st["max_age_days"],
                "last_event_ago_sec": round(now - self.last_event_ts, 1) if self.last_event_ts else None,
                "scenario": self.engine.scenario,
                "protected_groups": self.cfg.get("protected_groups") or [],
            }

    def get_history(self, session_index, count=15):
        """合并 NapCat 远端缓存与本地 SQLite 存档拉取历史，用同时间线真实日志稀释后渲染。"""
        count = max(1, min(50, int(count)))
        sess = self.get_session(session_index)
        if not sess:
            return {"ok": False, "error": "session not found", "lines": []}
        stype, sid = sess["type"], sess["id"]
        if stype == "demo":
            return {"ok": True, "lines": [{"kind": "dim", "text": "[history] local demo session"}], "count": 0}

        endpoint = "/get_group_msg_history" if stype == "group" else "/get_friend_msg_history"
        payload = {"group_id": sid, "count": count} if stype == "group" else {"user_id": sid, "count": count}
        payload = {k: str(v) if k != "count" else v for k, v in payload.items()}

        j = None
        last_err = None
        for _ in range(2):
            try:
                j = self.call_onebot(endpoint, payload, timeout=12)
                last_err = None
                break
            except Exception as e:
                last_err = e
                time.sleep(0.3)

        self_uin = str(self.login_info.get("user_id") or self.last_uin or "")
        merged = []
        seen_mid, seen_ct = set(), set()
        remote_count = 0

        data = j.get("data") if isinstance(j, dict) else None
        remote_msgs = data.get("messages") if isinstance(data, dict) else None
        if isinstance(remote_msgs, list):
            for m in remote_msgs:
                try:
                    if not isinstance(m, dict):
                        continue
                    sender = m.get("sender") or {}
                    if not isinstance(sender, dict):
                        sender = {}
                    nick = str(sender.get("card") or sender.get("nickname") or "").strip()
                    sender_name = "我" if (self_uin and str(m.get("user_id")) == self_uin) else (nick[:4] if nick else str(m.get("user_id", ""))[-4:])
                    ts_sec = int(m.get("time") or time.time())
                    text, _img = self.extract_text(m)
                    if not text:
                        text = clean_cq_text(str(m.get("raw_message") or ""))
                    if not text:
                        continue
                    mid = "" if m.get("message_id") in (None, "") else str(m.get("message_id"))
                    is_self = bool(self_uin and str(m.get("user_id")) == self_uin)
                    if mid and mid in seen_mid:
                        continue
                    seen_mid.add(mid)
                    seen_ct.add((ts_sec, text))
                    mentioned_remote = False
                    try:
                        mentioned_remote = self._is_mentioned_me(m) and not is_self
                    except Exception:
                        pass
                    merged.append({"msg_id": mid, "ts": ts_sec, "sender_name": sender_name, "text": text, "is_self": is_self,
                                   "mentioned": mentioned_remote, "recalled": False})
                    remote_count += 1
                    try:
                        self.hist_store.add(stype, sid, mid, ts_sec, time.strftime("%H:%M:%S", time.localtime(ts_sec)), sender_name, text, is_self, mentioned=mentioned_remote)
                    except Exception:
                        pass
                except Exception:
                    continue

        try:
            local_rows = self.hist_store.query(stype, sid, max(count * 3, 60))
        except Exception:
            local_rows = []
        local_flags = {r["msg_id"]: r for r in local_rows if r.get("msg_id")}
        for row in merged:
            lr = local_flags.get(row.get("msg_id"))
            if lr:
                row["recalled"] = bool(lr.get("recalled"))
                row["mentioned"] = bool(row.get("mentioned") or lr.get("mentioned"))
        for r in local_rows:
            mid = r.get("msg_id") or ""
            if mid and mid in seen_mid:
                continue
            key = (int(r.get("ts", 0)), r.get("text", ""))
            if key in seen_ct and not r.get("recalled"):
                continue
            seen_mid.add(mid)
            seen_ct.add(key)
            merged.append({"msg_id": mid, "ts": int(r.get("ts", 0)), "sender_name": r["sender_name"], "text": r["text"],
                           "is_self": r["is_self"], "recalled": bool(r.get("recalled")), "mentioned": bool(r.get("mentioned"))})

        merged.sort(key=lambda x: (x["ts"], x["msg_id"]))
        merged = merged[-count:]

        self.mark_session_read(session_index)
        if not merged:
            note = "---- recent history: 0 records (local archive empty) ----"
            lines = [{"kind": "dim", "text": note},
                     {"kind": "dim", "text": "[cache] 远端缓存与本地存档暂无更早记录；本工具在线收发过的消息会自动永久存档"}]
            return {"ok": True, "count": 0, "lines": lines}

        out_lines = [{"kind": "dim", "text": f"---- recent history: {len(merged)} records (remote {remote_count} + local archive) ----"}]
        t_first = float(merged[0]["ts"])
        out_lines.extend(self.engine.code_filler(1, 2, base_ts=t_first - 0.1, prev_ts=t_first - 3.0))
        for i, row in enumerate(merged):
            # 聊天时间取整秒+.9，穿插日志在两条消息之间平滑推进且不超过下一条聊天时间
            t_chat = float(row["ts"]) + 0.9
            tstr = time.strftime("%H:%M:%S", time.localtime(t_chat))
            item = {
                "module": row["sender_name"], "sender_name": row["sender_name"],
                "text": row["text"], "is_self": row["is_self"], "time": tstr, "ts_epoch": t_chat,
            }
            out_lines.extend(self.engine.format_chat(item))
            if row.get("recalled"):
                # 已撤回消息：原话照常白字显示，下面紧跟一条黄色「已撤回」标记
                out_lines.append({"kind": "yellow", "text": f"{tstr}  WARN  [recall] [已撤回] {row['sender_name']} 撤回了此条（原话保留如上）"})
            if i + 1 < len(merged):
                next_t = float(merged[i + 1]["ts"])
                out_lines.extend(self.engine.code_filler(2, 4, base_ts=next_t, prev_ts=t_chat))
            else:
                out_lines.extend(self.engine.code_filler(1, 2, base_ts=t_chat + 1.0, prev_ts=t_chat + 0.1))
        return {"ok": True, "count": len(merged), "lines": out_lines}

    # ---------------- 本地演示模式（不连 QQ 也能测试界面和老板键） ----------------
    def start_demo(self):
        with self.lock:
            if self.demo_running:
                return
            self.demo_running = True
        # 建一个专门的演示会话（id 用负数段避免和真实群混淆）
        idx = self.ensure_session("demo", -1001)
        self.demo_thread = threading.Thread(target=self._demo_loop, daemon=True)
        self.demo_thread.start()
        return idx

    def stop_demo(self):
        with self.lock:
            self.demo_running = False

    def _demo_loop(self):
        demos = [
            ("10101", "老王-后端组", "这需求谁提的，周五下班前又要改"),
            ("10202", "产品经理小李", "笑死，产品自己都没想清楚逻辑"),
            ("10303", "阿强", "先别发版，我这边回滚一下配置"),
            ("10101", "老王-后端组", "刚看了下日志，回调超时率有点高"),
            ("10404", "测试张工", "晚上要不要吃个饭再弄，反正也跑不完"),
        ]
        i = 0
        while True:
            with self.lock:
                if not self.demo_running:
                    return
            uid, mod, txt = demos[i % len(demos)]
            self.push_message("demo", -1001, uid, mod, txt, is_self=False)
            i += 1
            time.sleep(random.uniform(3, 6))


STATE = None
FAKE_TICK_REPLIES = [
    "收到", "我先看下日志", "哈哈确实", "晚点同步你结果", "稍等，在改这块", "回头对齐一下",
]


def call_napcat_public(endpoint):
    cfg = STATE.cfg
    base = cfg["onebot_http_url"].rstrip("/")
    url = base + endpoint
    headers = {}
    token = cfg.get("onebot_access_token", "")
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers, method="GET")
    with LOCAL_OPENER.open(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # 控制台不输出请求日志，保持后端黑窗口干净低调
        pass

    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _read_chunked_body(self):
        data = bytearray()
        while True:
            line = self.rfile.readline(65536)
            if not line:
                break
            size_part = line.split(b";", 1)[0].strip()
            try:
                sz = int(size_part, 16)
            except ValueError:
                break
            if sz == 0:
                # 读取并丢弃 trailer 头，直到空行
                while True:
                    tl = self.rfile.readline(65536)
                    if tl in (b"\r\n", b"\n", b""):
                        break
                break
            chunk = self.rfile.read(sz)
            data.extend(chunk)
            self.rfile.read(2)  # 每个块末尾的 \r\n
        return bytes(data)

    def _read_json(self):
        try:
            te = self.headers.get("Transfer-Encoding", "").lower()
            if "chunked" in te:
                raw = self._read_chunked_body()
            else:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b""
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            html_path = os.path.join(BASE_DIR, "index.html")
            with open(html_path, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/health":
            self._send_json({"ok": True, "ts": time.time(), "build_id": BUILD_ID, "version": APP_VERSION})
            return

        if path == "/api/status":
            self._send_json(STATE.status_info())
            return

        if path == "/api/qrcode.png":
            qp = STATE.qr_image_path()
            if qp:
                with open(qp, "rb") as f:
                    body = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            else:
                self._send_json({"ok": False, "error": "qrcode not ready"}, 404)
            return

        if path == "/api/bootstrap":
            self._send_json({
                "ok": True,
                "build_id": BUILD_ID,
                "fake_cwd": STATE.cfg["fake_cwd"],
                "page_title": STATE.cfg["page_title"],
                "boss_unlock_code": STATE.cfg["boss_unlock_code"],
                "fake_log_enabled": STATE.cfg["fake_log_enabled"],
                "fake_log_min_sec": float(STATE.cfg["fake_log_min_sec"]),
                "fake_log_max_sec": float(STATE.cfg["fake_log_max_sec"]),
                "show_self_sent": STATE.cfg["show_self_sent"],
                "sessions": STATE.public_sessions(),
                "last_seq": STATE.seq,
                "last_amb": STATE.aseq,
                "scenario": STATE.engine.scenario,
            })
            return

        if path == "/api/poll":
            after = int(qs.get("after", ["0"])[0])
            after_amb = int(qs.get("after_amb", ["0"])[0])
            read_idx = int(qs.get("read_idx", ["-1"])[0])
            if read_idx >= 0:
                STATE.mark_session_read(read_idx)
            r = STATE.poll(after, after_amb)
            r["ok"] = True
            r["sessions"] = STATE.public_sessions()
            self._send_json(r)
            return

        if path == "/api/directory":
            try:
                STATE.sync_recent_contacts(timeout=4)
            except Exception:
                pass
            q = qs.get("q", [""])[0]
            kind = qs.get("kind", ["all"])[0]
            gs, fs = STATE.directory_snapshot(q, kind)
            self._send_json({
                "ok": True,
                "logged_in": bool(STATE.login_info),
                "groups": gs,
                "friends": fs,
                "sessions": STATE.public_sessions(),
            })
            return

        if path == "/api/last_image":
            self._send_json({"ok": True, "url": STATE.last_image_url})
            return

        self._send_json({"ok": False, "error": "not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(403)
        self.end_headers()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        # 防止其他网页跨站对本机桥接口发 POST（OneBot 上报来自本机服务端程序，无 Origin 头）
        if path.startswith("/api/") and self.headers.get("X-Moyu-Client") != "1":
            self._send_json({"ok": False, "error": "forbidden"}, 403)
            return

        body = self._read_json()

        if path == "/onebot" or path == "/onebot/":
            STATE.handle_onebot_event(body)
            self._send_json({"status": "ok", "retcode": 0})
            return

        if path == "/api/session":
            stype = body.get("type", "group")
            try:
                sid = int(body.get("id", 0))
            except Exception:
                sid = 0
            if not sid:
                self._send_json({"ok": False, "error": "invalid target id"}, 400)
                return
            idx = STATE.ensure_session(stype, sid)
            STATE.mark_session_read(idx)
            s = STATE.get_session(idx)
            pub = [x for x in STATE.public_sessions() if x["index"] == idx][0]
            self._send_json({
                "ok": True,
                "session_index": idx,
                "session": pub,
            })
            return

        if path == "/api/session/remove":
            removed = STATE.remove_session(int(body.get("session_index", -1)))
            self._send_json({"ok": True, "removed": removed, "sessions": STATE.public_sessions()})
            return

        if path == "/api/session/keyword":
            stype = body.get("type", "group")
            kw = str(body.get("keyword", "")).strip()
            try:
                idx, title, mcount = STATE.resolve_keyword_session(stype, kw)
                self._send_json({"ok": True, "session_index": idx, "title": title, "match_count": mcount, "sessions": STATE.public_sessions()})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 404)
            return

        if path == "/api/login":
            action = body.get("action", "login")
            if action in ("accounts", "list_accounts"):
                try:
                    self._send_json(STATE.list_login_accounts())
                except Exception as e:
                    self._send_json({"ok": False, "error": str(e), "accounts": []})
                return
            if action == "switch":
                res = STATE.switch_to_account(str(body.get("uin") or ""), wait_sec=int(body.get("wait_sec", 35)))
                self._send_json(res)
                return
            if action == "set_default":
                res = STATE.set_default_account(str(body.get("uin") or ""))
                self._send_json(res)
                return
            if action == "cancel_qr":
                STATE._qr_exclusive_until = 0.0
                self._send_json({"ok": True})
                return
            if action == "auto_login":
                res = STATE.try_quick_login(uin=body.get("uin"), wait_sec=int(body.get("wait_sec", 15)))
                if res.get("logged_in") or res.get("ok"):
                    try:
                        res["onebot"] = STATE.ensure_onebot_provisioned(hot_apply=True)
                    except Exception:
                        pass
                self._send_json(res)
                return
            if action == "open_webui":
                running = STATE.ensure_napcat_running(15)
                url = STATE.napcat_webui_info()["url"] if running else STATE.cfg.get("napcat_webui_url", "http://127.0.0.1:6099/webui")
                if running and body.get("open_browser", True):
                    try:
                        os.startfile(url)
                    except Exception:
                        try:
                            webbrowser.open(url)
                        except Exception:
                            pass
                self._send_json({"ok": True, "running": running, "webui_url": url})
                return
            if action == "start":
                running = STATE.ensure_napcat_running(15)
                self._send_json({"ok": True, "running": running, "webui_url": STATE.napcat_webui_info()["url"]})
                return
            if action == "status":
                running = STATE.napcat_webui_info()["reachable"]
                logged = False
                phase = ""
                if running:
                    try:
                        j = STATE.webui_api("/api/QQLogin/CheckLoginStatus")
                        d = (j or {}).get("data") or {}
                        logged = bool(d.get("isLogin"))
                        phase = d.get("loginPhase", "")
                    except Exception:
                        try:
                            j2 = STATE.call_onebot("/get_login_info", {})
                            logged = bool((j2 or {}).get("data", {}).get("user_id"))
                        except Exception:
                            pass
                self._send_json({"ok": True, "running": running, "logged_in": logged, "phase": phase,
                                 "has_last_account": bool(STATE.last_uin),
                                 "has_qrcode": bool(STATE.qr_image_path()), "webui_url": STATE.napcat_webui_info()["url"]})
                return
            if action == "ensure_qr":
                if body.get("force_switch"):
                    try:
                        r = STATE.prepare_qr_login()
                        if r.get("has_qrcode") and body.get("open_image", True):
                            try:
                                os.startfile(STATE.qr_image_path())
                            except Exception:
                                pass
                        self._send_json(r)
                    except Exception as e:
                        self._send_json({"ok": False, "running": False, "has_qrcode": False,
                                         "qrcode_url": None, "message": f"准备二维码异常：{e}"})
                    return
                if STATE.login_info or STATE.cfg.get("_login_confirmed"):
                    try:
                        j0 = STATE.call_onebot("/get_login_info", {})
                        if (j0 or {}).get("data", {}).get("user_id"):
                            self._send_json({"ok": True, "running": True, "logged_in": True, "has_qrcode": False, "message": "QQ 已登录"})
                            return
                    except Exception:
                        pass
                running = STATE.ensure_napcat_running(15)
                refreshed = False
                if running and body.get("refresh", True):
                    try:
                        rj = STATE.webui_api("/api/QQLogin/RefreshQRcode")
                        refreshed = (rj or {}).get("code") == 0
                    except Exception:
                        refreshed = False
                    time.sleep(0.8)
                deadline = time.time() + 5
                qp = STATE.qr_image_path()
                while running and not qp and time.time() < deadline:
                    time.sleep(1.0)
                    qp = STATE.qr_image_path()
                if qp and body.get("open_image", True):
                    try:
                        os.startfile(qp)
                    except Exception:
                        pass
                msg = "二维码已就绪" if qp else (
                "NapCat 已启动但二维码尚未生成（可能已登录或启动中）" if running
                else "未找到或未能启动 NapCat：可先运行 python setup_napcat.py 自动下载部署，或在 config.local.json 中设置 napcat_dir"
            )
                self._send_json({"ok": True, "running": running, "has_qrcode": bool(qp),
                                 "qrcode_url": "/api/qrcode.png" if qp else None,
                                 "webui_url": STATE.napcat_webui_info()["url"], "message": msg})
                return
            try:
                STATE._qr_exclusive_until = 0.0  # 扫码登录成功进入同步阶段，解除扫码独占
                prov = STATE.ensure_onebot_provisioned(hot_apply=True)
                # 先拿到当前登录 uin 并切换本地存储上下文，再同步通讯录，避免串号到上一账号的存档
                try:
                    pre = STATE.call_onebot("/get_login_info", {}, timeout=5).get("data") or {}
                    if pre.get("user_id"):
                        STATE.remember_uin(str(pre["user_id"]), pre.get("nickname", ""))
                except Exception:
                    pass
                info, groups, friends = None, None, None
                last_sync_err = None
                for _attempt in range(4):
                    try:
                        info, groups, friends = STATE.sync_directory()
                        last_sync_err = None
                        break
                    except Exception as se:
                        last_sync_err = se
                        time.sleep(0.8)
                if last_sync_err is not None:
                    raise last_sync_err
                uin = str(info.get("user_id", ""))
                if uin:
                    STATE.remember_uin(uin, info.get("nickname", ""))
                masked = uin[:3] + "****" + uin[-3:] if len(uin) >= 7 else uin
                self._send_json({
                    "ok": True, "logged_in": True,
                    "uin_masked": masked,
                    "nickname": info.get("nickname", ""),
                    "group_count": len(groups), "friend_count": len(friends),
                    "sessions": STATE.public_sessions(),
                })
            except Exception as e:
                self._send_json({"ok": False, "logged_in": False, "error": str(e)})
            return

        if path == "/api/auto":
            STATE.cfg["fake_log_enabled"] = bool(body.get("enabled", False))
            if STATE.cfg["fake_log_enabled"]:
                STATE.start_ambient_worker()
            self._send_json({"ok": True, "fake_log_enabled": STATE.cfg["fake_log_enabled"]})
            return

        if path == "/api/shutdown":
            self._send_json({"ok": True})
            srv = _HTTP_SERVER

            def _clean_shutdown():
                try:
                    if STATE is not None:
                        STATE.hist_store.close()
                except Exception:
                    pass
                if srv is not None:
                    srv.shutdown()

            threading.Thread(target=_clean_shutdown, daemon=True).start()
            return

        if path == "/api/status":
            self._send_json(STATE.status_info())
            return

        if path == "/api/recall":
            self._send_json(STATE.recall_last(body.get("session_index", -1)))
            return

        if path == "/api/pin":
            idx = body.get("session_index")
            if idx is None and body.get("id"):
                idx = STATE.ensure_session(body.get("type", "group"), int(body["id"]))
            self._send_json(STATE.toggle_pin(int(idx) if idx is not None else -1))
            return

        if path == "/api/search":
            self._send_json(STATE.search_archive(body.get("keyword", ""), body.get("session_index"), body.get("limit", 15)))
            return

        if path == "/api/history":
            try:
                idx = body.get("session_index", -1)
                cnt = body.get("count", 15)
                res = STATE.get_history(idx, cnt)
            except Exception as e:
                res = {"ok": True, "count": 0,
                       "lines": [{"kind": "dim", "text": f"[cache] 历史加载异常（{str(e)[:40]}），可直接发送"}]}
            self._send_json(res)
            return

        if path == "/api/send":
            text = merge_surrogates(str(body.get("text", ""))).strip()
            faces_in = body.get("faces") if isinstance(body.get("faces"), list) else []
            faces_resolved = []
            for f in faces_in:
                rf = f if isinstance(f, int) else resolve_face_token(f)
                if rf is not None:
                    faces_resolved.append(rf)
            if not text and not faces_resolved:
                self._send_json({"ok": False, "error": "empty text"}, 400)
                return

            stype = body.get("type", "group")
            sid = body.get("id", 0)
            session_index = body.get("session_index")
            if session_index is not None:
                s = STATE.get_session(int(session_index))
                if not s:
                    self._send_json({"ok": False, "error": "invalid session_index"}, 400)
                    return
                stype, sid = s["type"], s["id"]
            else:
                try:
                    sid = int(sid)
                except Exception:
                    self._send_json({"ok": False, "error": "invalid target id"}, 400)
                    return
                if not sid:
                    self._send_json({"ok": False, "error": "target id is required"}, 400)
                    return
                session_index = STATE.ensure_session(stype, sid)

            # 防误发保护：命中 protected_groups 的群未带 confirm=True 时不直接发，让 TUI 弹二次确认
            real_stype, real_sid = stype, sid
            s0 = STATE.get_session(int(session_index)) if session_index is not None else None
            if s0:
                real_stype, real_sid = s0["type"], s0["id"]
            if stype != "demo" and STATE.is_group_protected(real_stype, real_sid) and not body.get("confirm"):
                s_title = (STATE.get_session_by_target(real_stype, real_sid) or {}).get("title", str(real_sid))
                self._send_json({"ok": False, "need_confirm": True, "title": s_title,
                                 "error": f"群「{s_title}」在保护名单中，需确认后发送"})
                return

            # 演示会话不发 NapCat，直接本地回显并模拟一条回复
            if stype == "demo":
                demo_echo = ("".join(qq_face_emoji(f) for f in faces_resolved) + text).strip()
                STATE.push_message("demo", int(sid), int(sid), "", demo_echo, is_self=True)
                if STATE.demo_running:
                    demo_sid = int(sid)

                    def reply_later():
                        time.sleep(random.uniform(1.2, 3.0))
                        with STATE.lock:
                            alive = STATE.demo_running
                        if alive:
                            STATE.push_message("demo", demo_sid, 10101, "auth_service",
                                               random.choice(FAKE_TICK_REPLIES), is_self=False)
                    threading.Thread(target=reply_later, daemon=True).start()
                self._send_json({"ok": True, "session_index": session_index})
                return

            try:
                STATE.send_message(stype, sid, text, faces=faces_resolved)
                self._send_json({"ok": True, "session_index": session_index})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 502)
            return

        if path == "/api/clear":
            seq = STATE.clear()
            self._send_json({"ok": True, "last_seq": seq})
            return

        if path == "/api/scenario":
            if body.get("fake_cwd"):
                STATE.cfg["fake_cwd"] = str(body["fake_cwd"])
                STATE.engine.fake_cwd = str(body["fake_cwd"])
            if "action" in body and body["action"] == "next":
                cur = STATE.engine.next_scenario()
            else:
                name = body.get("name", "")
                ok = STATE.engine.set_scenario(name)
                cur = STATE.engine.scenario if ok else STATE.engine.scenario
            self._send_json({"ok": True, "scenario": cur, "label": SCENARIO_LABELS.get(cur, cur)})
            return

        if path == "/api/demo":
            action = body.get("action", "start")
            if action == "start":
                idx = STATE.start_demo()
                self._send_json({"ok": True, "session_index": idx})
            else:
                STATE.stop_demo()
                self._send_json({"ok": True})
            return

        self._send_json({"ok": False, "error": "not found"}, 404)


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    # Windows 的 SO_REUSEADDR 允许多个进程同时绑定同一端口（抢占连接），必须关闭
    allow_reuse_address = not sys.platform.startswith("win")
    daemon_threads = True

    def handle_error(self, request, client_address):
        # 不往终端打印，写入本地日志文件便于排查
        import traceback
        try:
            with open(os.path.join(BASE_DIR, "server-error.log"), "a", encoding="utf-8") as f:
                f.write("\n--- %s ---\n%s" % (time.strftime("%Y-%m-%d %H:%M:%S"), traceback.format_exc()))
        except Exception:
            pass


def main():
    global STATE
    parser = argparse.ArgumentParser(description="pytest-moyu local bridge")
    parser.add_argument("--groups", action="store_true", help="列出 QQ 群列表（用于找群号填 config.json）")
    parser.add_argument("--friends", action="store_true", help="列出好友列表（用于找 QQ 号）")
    args = parser.parse_args()

    cfg = load_config()
    STATE = BridgeState(cfg)

    if args.groups:
        j = call_napcat_public("/get_group_list")
        for g in j.get("data", []):
            print(f"{g.get('group_id')}\t{g.get('group_name')}\t({g.get('member_count')}人)")
        return
    if args.friends:
        j = call_napcat_public("/get_friend_list")
        for u in j.get("data", []):
            print(f"{u.get('user_id')}\t{u.get('nickname')}\t{u.get('remark') or ''}")
        return

    if cfg.get("fake_log_enabled", False):
        STATE.start_ambient_worker()
    if cfg.get("auto_login_on_start", True) and (STATE.default_uin or STATE.last_uin):
        def _boot_auto_login():
            try:
                time.sleep(1.5)
                r = STATE.try_quick_login(uin=None, wait_sec=15)
                if r.get("logged_in"):
                    STATE.ensure_onebot_provisioned(hot_apply=True)
                    print("[fish-man] 已免扫码自动恢复上次 QQ 登录并同步通讯录。")
            except Exception:
                pass
        threading.Thread(target=_boot_auto_login, daemon=True).start()
    server = QuietThreadingHTTPServer(
        (cfg["listen_host"], int(cfg["listen_port"])), Handler
    )
    global _HTTP_SERVER
    _HTTP_SERVER = server
    print("=" * 64)
    print("  pytest session runner (local bridge)")
    print(f"  listening: http://{cfg['listen_host']}:{cfg['listen_port']}")
    print(f"  onebot http backend: {cfg['onebot_http_url']}")
    print("  report url for NapCat HTTP client: http://{}:{}/onebot".format(
        cfg["listen_host"], cfg["listen_port"]))
    print("  (chat content is never printed in this console)")
    print("=" * 64)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            STATE.hist_store.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
