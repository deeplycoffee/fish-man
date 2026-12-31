# -*- coding: utf-8 -*-
"""fish-man 离线核心单元测试（纯标准库 unittest，零外部依赖，不访问网络）。"""

import io
import json
import os
import sys
import tempfile
import time
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import server
import scenarios
import tui
from emojis import merge_surrogates, qq_face_emoji, resolve_face_token
from history_store import HistoryStore


def make_cfg(db_path, **over):
    cfg = {
        "listen_host": "127.0.0.1", "listen_port": 18765,
        "onebot_http_url": "http://127.0.0.1:13000", "onebot_access_token": "",
        "scenario": "log", "fake_cwd": "D:\\test", "page_title": "pytest",
        "boss_unlock_code": "moyu", "protected_groups": [], "history_db": db_path,
        "fake_log_enabled": False, "context_lines": True, "napcat_webui_url": "http://127.0.0.1:16099/webui",
        "napcat_dir": r"C:\NapCat\NodeShell\napcat", "auto_login_on_start": False,
        "fake_log_min_sec": 4, "fake_log_max_sec": 9, "show_self_sent": True,
        "max_messages": 400, "module_aliases": {}, "sessions": [],
    }
    cfg.update(over)
    return cfg


class IsolatedBridge(server.BridgeState):
    def __init__(self, state_dir, **over):
        self._state_dir = state_dir
        super().__init__(make_cfg(os.path.join(state_dir, "history.db"), **over))

    def _session_state_path(self):
        return os.path.join(self._state_dir, "session_state.json")

    def _login_state_file(self):
        return os.path.join(self._state_dir, "login_state.json")

    def _load_last_uin(self):
        return ""


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_clean_cq_text(self):
        self.assertEqual(
            server.clean_cq_text("[CQ:face,id=285][CQ:reply,id=123] &#91;1&#93; &amp; ok"),
            "🐟 [1] & ok",
        )
        self.assertEqual(server.clean_cq_text("[CQ:face,id=99999]"), "[表情99999]")

    def test_extract_text_robust(self):
        b = IsolatedBridge(self.tmpdir.name)
        try:
            t1, _ = b.extract_text({"message": [
                {"type": "face", "data": {"id": "182"}},
                {"type": "mface", "data": {"summary": "无语"}},
                {"type": "text", "data": {"text": "hi"}},
            ]})
            self.assertIn("😂", t1)
            self.assertIn("[无语]", t1)
            self.assertIn("hi", t1)
            # data 为字符串或 seg 非字典也不抛异常
            t2, _ = b.extract_text({"message": ["badseg", {"type": "image", "data": "rawstr"}]})
            self.assertIn("[图片]", t2)
        finally:
            b.hist_store.close()

    def test_surrogate_merge_and_key_event(self):
        raw = "a" + chr(0xD83D) + chr(0xDE02) + chr(0xD83D)
        self.assertEqual(merge_surrogates(raw), "a😂")
        ui = tui.TerminalUI("http://127.0.0.1:1")
        seq = iter([chr(0xD83D), chr(0xDE02)])
        orig = tui.msvcrt.getwch
        tui.msvcrt.getwch = lambda: next(seq)
        try:
            tok = ui._read_key_event()
        finally:
            tui.msvcrt.getwch = orig
        self.assertEqual(tok, "😂")

    def test_format_chat_all_plain(self):
        e = scenarios.ScenarioEngine("log")
        for sc in scenarios.SCENARIOS:
            e.set_scenario(sc)
            out = e.format_chat({"sender_name": "阿伟", "text": "测试🎉", "is_self": False, "time": "12:00:00", "ts_epoch": time.time()})
            self.assertTrue(all(l["kind"] == "plain" for l in out), sc)
            self.assertIn("测试🎉", "".join(l["text"] for l in out))
            self.assertIn("阿伟", "".join(l["text"] for l in out))

    def test_log_weights_and_no_code(self):
        e = scenarios.ScenarioEngine("log")
        kinds = {}
        total = 0
        allowed = {"plain", "dim", "green", "yellow", "red"}
        for _ in range(3000):
            for ln in e.log_block():
                kinds[ln["kind"]] = kinds.get(ln["kind"], 0) + 1
                total += 1
                self.assertIn(ln["kind"], allowed)
                self.assertNotRegex(ln["text"], r"\bdef\s+\w+\(|export interface|\bfunc\s+\w+\(")
        self.assertGreater((kinds.get("plain", 0) + kinds.get("dim", 0)) / total, 0.7)
        self.assertLess(kinds.get("red", 0) / total, 0.08)

    def test_log_base_ts_alignment(self):
        e = scenarios.ScenarioEngine("log")
        base = 1798615264  # 某个历史时间，远离当前时间
        base_hms = time.strftime("%H:%M:%S", time.localtime(base))
        for _ in range(120):
            for ln in e.code_filler(2, 4, base_ts=base):
                # 日志中若包含时间戳，必须与 base 同一天同一时段（允许跨秒 ±3 秒）
                for tok in ln["text"].split():
                    if len(tok) == 8 and tok[2] == ":" and tok[5] == ":":
                        h1 = time.strptime(base_hms, "%H:%M:%S")
                        h2 = time.strptime(tok, "%H:%M:%S")
                        diff = abs(h1.tm_hour * 3600 + h1.tm_min * 60 + h1.tm_sec - (h2.tm_hour * 3600 + h2.tm_min * 60 + h2.tm_sec))
                        self.assertLessEqual(diff, 5, ln["text"])

    def test_history_archive_merges_and_survives_remote_failure(self):
        b = IsolatedBridge(self.tmpdir.name)
        try:
            idx = b.ensure_session("group", 12345)
            fake_remote = {"data": {"messages": [
                {"message_id": 101, "time": 1000, "user_id": 555, "sender": {"nickname": "张三"},
                 "message": [{"type": "face", "data": {"id": "182"}}]},
                {"message_id": 102, "time": 1002, "user_id": 556, "sender": {"nickname": "李四"},
                 "raw_message": "[CQ:reply,id=9]", "message": [{"type": "reply", "data": {"id": 9}}]},
                {"message_id": 103, "time": 1004, "user_id": 555, "sender": {"nickname": "张三"},
                 "message": [{"type": "text", "data": {"text": "真实历史内容"}}]},
            ]}}
            b.call_onebot = lambda ep, p, timeout=6: fake_remote
            h1 = b.get_history(idx, 15)
            self.assertEqual(h1["count"], 2)
            joined = "".join(l["text"] for l in h1["lines"])
            self.assertIn("真实历史内容", joined)
            # 历史日志时间戳应与历史消息时间（1970-01-01 附近 ts=1004）一致，而不是当前时间
            self.assertIn(time.strftime("%H:%M:%S", time.localtime(1004)), joined)

            # 之后 NapCat 远端彻底失败，本地 SQLite 存档仍能吐出刚才的历史！
            def fail_remote(ep, p, timeout=6):
                raise RuntimeError("remote offline")
            b.call_onebot = fail_remote
            h2 = b.get_history(idx, 15)
            self.assertIn("真实历史内容", "".join(l["text"] for l in h2["lines"]))
        finally:
            b.hist_store.close()

    def test_wrap_long_message_no_loss(self):
        long_s = "测试中文与😂emoji" * 40
        chunks = tui.wrap_w(long_s, 50)
        self.assertTrue(all(tui.text_w(c) <= 50 for c in chunks))
        rebuilt = "".join(chunks).replace("    ", "")
        self.assertEqual(rebuilt, long_s)
        ui = tui.TerminalUI("http://127.0.0.1:1")
        ui.cols = 40
        captured = []
        orig_write = sys.stdout.write
        sys.stdout.write = lambda s: captured.append(s) or len(s)
        try:
            ui.write_lines([{"kind": "plain", "text": long_s}])
        finally:
            sys.stdout.write = orig_write
        all_out = "".join(captured).replace("\x1b[0m", "").replace("\x1b[0m", "")
        # 去掉 ANSI 序列、缩进和绘制指令后应包含完整原文
        import re as _re
        plain_out = _re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", all_out).replace("\r", "").replace("\n", "").replace("    ", "")
        self.assertIn(long_s, plain_out)

    def test_picker_pin_and_activity_order(self):
        ui = tui.TerminalUI("http://127.0.0.1:1")
        ui.sessions = [
            {"index": 0, "type": "group", "id": 1, "title": "老但置顶", "unread": 0, "pinned": True, "last_ts": 100, "last_msg": None},
            {"index": 1, "type": "group", "id": 2, "title": "最新活跃", "unread": 0, "pinned": False, "last_ts": 300, "last_msg": None},
            {"index": 2, "type": "group", "id": 3, "title": "次活跃", "unread": 5, "pinned": False, "last_ts": 200, "last_msg": None},
        ]
        ui.mode = "picker"
        ui.rebuild_picker_items(draw=False)
        self.assertEqual([it["label"] for it in ui.picker_items], ["老但置顶", "最新活跃", "次活跃"])

    def test_recall_and_archive_delete(self):
        b = IsolatedBridge(self.tmpdir.name)
        calls = []

        def fake_ob(ep, payload, timeout=6):
            calls.append((ep, payload))
            if ep in ("/send_group_msg", "/send_private_msg"):
                return {"retcode": 0, "data": {"message_id": 778899}}
            return {"retcode": 0, "data": {}}

        b.call_onebot = fake_ob
        try:
            idx = b.ensure_session("group", 999)
            b.send_message("group", 999, "撤回我试试")
            self.assertIn("撤回我试试", [r["text"] for r in b.hist_store.query("group", 999, 10)])
            r = b.recall_last(idx)
            self.assertTrue(r["ok"], r)
            del_calls = [c for c in calls if c[0] == "/delete_msg"]
            self.assertEqual(len(del_calls), 1)
            self.assertEqual(del_calls[0][1]["message_id"], 778899)
            self.assertNotIn("撤回我试试", [x["text"] for x in b.hist_store.query("group", 999, 10)])

            # 重启场景：内存 last_self_msg 清空后仍能从本地存档找到 message_id 撤回
            b.last_self_msg.clear()
            b.send_message("group", 999, "第二条")
            r2 = b.recall_last(idx)
            self.assertTrue(r2["ok"])
        finally:
            b.hist_store.close()

    def test_protected_group_and_tui_confirm(self):
        b = IsolatedBridge(self.tmpdir.name, protected_groups=[12345, "老板在的群"])
        try:
            self.assertTrue(b.is_group_protected("group", 12345))
            self.assertFalse(b.is_group_protected("group", 54321))
            self.assertFalse(b.is_group_protected("private", 12345))
        finally:
            b.hist_store.close()

        ui = tui.TerminalUI("http://127.0.0.1:1")
        ui.active_session = 0
        posts = []

        def fake_http_post(path, body, timeout=8):
            posts.append(body)
            if not body.get("confirm"):
                return {"ok": False, "need_confirm": True, "error": "保护群"}
            return {"ok": True}

        ui.http_post = fake_http_post
        orig_out = sys.stdout
        sys.stdout = io.StringIO()
        try:
            ui.send_text("你好群")
            self.assertIsNotNone(ui.pending_confirm)
            ui.handle_normal_input("")  # 直接空回车确认
            self.assertIsNone(ui.pending_confirm)
        finally:
            sys.stdout = orig_out
        self.assertTrue(posts[-1].get("confirm"))
        self.assertEqual(len(posts), 2)

    def test_persist_sessions_never_writes_config_json(self):
        b = IsolatedBridge(self.tmpdir.name)
        try:
            idx = b.ensure_session("group", 112233)
            b.persist_sessions()
            self.assertTrue(os.path.exists(b._session_state_path()))
            with open(b._session_state_path(), encoding="utf-8") as f:
                data = json.load(f)
            self.assertIn({"type": "group", "id": 112233}, data["sessions"])
        finally:
            b.hist_store.close()

    def test_config_local_override(self):
        d = self.tmpdir.name
        c1 = os.path.join(d, "config.json")
        c2 = os.path.join(d, "config.local.json")
        with open(c1, "w", encoding="utf-8") as f:
            json.dump({"boss_unlock_code": "old", "scenario": "sql"}, f)
        with open(c2, "w", encoding="utf-8") as f:
            json.dump({"boss_unlock_code": "newsecret", "protected_groups": ["111"]}, f)
        orig1, orig2 = server.CONFIG_PATH, server.LOCAL_CONFIG_PATH
        server.CONFIG_PATH, server.LOCAL_CONFIG_PATH = c1, c2
        try:
            cfg = server.load_config()
            self.assertEqual(cfg["boss_unlock_code"], "newsecret")
            self.assertEqual(cfg["protected_groups"], ["111"])
            self.assertEqual(cfg["scenario"], "sql")
        finally:
            server.CONFIG_PATH, server.LOCAL_CONFIG_PATH = orig1, orig2


class RecallMentionStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_recall_keeps_original_and_marks_history(self):
        b = IsolatedBridge(self.tmpdir.name)
        b.last_uin = "3171374427"
        b.login_info = {"user_id": 3171374427}
        b.call_onebot = lambda ep, payload, timeout=6: {"retcode": 0, "data": {"messages": []}}
        try:
            b.handle_onebot_event({
                "post_type": "message", "message_type": "group", "group_id": 10001,
                "user_id": 8888, "self_id": 3171374427, "message_id": 5001, "time": int(time.time()),
                "sender": {"nickname": "吃瓜群众"},
                "message": [{"type": "text", "data": {"text": "这条等下我就撤回嘿嘿"}}],
            })
            idx = b.ensure_session("group", 10001)
            self.assertEqual(b.public_sessions()[0]["unread"], 1)
            after_msg_seq = b.seq

            # 群友撤回该消息
            b.handle_onebot_event({
                "post_type": "notice", "notice_type": "group_recall",
                "group_id": 10001, "user_id": 8888, "operator_id": 8888,
                "self_id": 3171374427, "message_id": 5001,
            })
            # 原文还在数据库且被标记 recalled
            rows = b.hist_store.query("group", 10001, 10)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["text"], "这条等下我就撤回嘿嘿")
            self.assertTrue(rows[0]["recalled"])

            # 实时流里出现「已撤回」提示与「原话」备份，且撤回提示不再额外增加未读数
            r = b.poll(after_msg_seq)
            notices = [m for m in r["messages"] if m.get("is_notice")]
            self.assertEqual(len(notices), 1)
            all_txt = "".join(x["text"] for x in notices[0]["lines"])
            self.assertIn("已撤回", all_txt)
            self.assertIn("撤回嘿嘿", all_txt)
            self.assertEqual(b.public_sessions()[0]["unread"], 1)

            # 拉历史时即使远端没返回这条撤回消息，本地原话也会带着「已撤回」标签渲染出来
            h = b.get_history(idx, 15)
            htxt = "\n".join(x["text"] for x in h["lines"])
            self.assertIn("这条等下我就撤回嘿嘿", htxt)
            self.assertIn("[已撤回]", htxt)

            # 搜索存档同样保留原话并标记
            sr = b.search_archive("撤回嘿嘿")
            self.assertIn("[已撤回]", "\n".join(x["text"] for x in sr["lines"]))
        finally:
            b.hist_store.close()

    def test_recall_after_restart_uses_db_fallback(self):
        b = IsolatedBridge(self.tmpdir.name)
        try:
            b.hist_store.add("group", 10002, "6002", int(time.time()), "16:00:00", "老友", "重启前的秘密", False)
            b.handle_onebot_event({
                "post_type": "notice", "notice_type": "group_recall",
                "group_id": 10002, "user_id": 777, "self_id": 3171374427, "message_id": 6002,
            })
            row = b.hist_store.query("group", 10002, 5)[0]
            self.assertTrue(row["recalled"])
            self.assertEqual(row["text"], "重启前的秘密")
            self.assertEqual(b.hist_store.get_by_msg_id("6002")["text"], "重启前的秘密")
        finally:
            b.hist_store.close()

    def test_mention_me_detection_badge_and_reset(self):
        b = IsolatedBridge(self.tmpdir.name)
        b.last_uin = "3171374427"
        b.login_info = {"user_id": 3171374427}
        try:
            # 别人 @我（array 格式）
            b.handle_onebot_event({
                "post_type": "message", "message_type": "group", "group_id": 20001,
                "user_id": 8888, "self_id": 3171374427, "message_id": 7001, "time": int(time.time()),
                "sender": {"nickname": "产品小刘"},
                "message": [{"type": "at", "data": {"id": "3171374427"}}, {"type": "text", "data": {"text": " 看下这个"}}],
            })
            # 别人 @其他群友（不应触发）
            b.handle_onebot_event({
                "post_type": "message", "message_type": "group", "group_id": 20001,
                "user_id": 8888, "self_id": 3171374427, "message_id": 7002, "time": int(time.time()),
                "sender": {"nickname": "产品小刘"},
                "message": [{"type": "at", "data": {"id": "12345"}}, {"type": "text", "data": {"text": " 他来看"}}],
            })
            # CQ 字符串 @我
            mentioned_cq = b._is_mentioned_me({"self_id": "3171374427", "user_id": "8888", "raw_message": "[CQ:at,id=3171374427] hi"})
            self.assertTrue(mentioned_cq)
            t_at, _ = b.extract_text({"self_id": "3171374427", "message": [{"type": "at", "data": {"id": "3171374427"}}, {"type": "text", "data": {"text": "嗨"}}]})
            self.assertIn("@我", t_at)
            self.assertNotIn("@user", t_at)

            idx = b.ensure_session("group", 20001)
            sess_info = [s for s in b.public_sessions() if s["index"] == idx][0]
            self.assertEqual(sess_info["mentions"], 1)
            self.assertEqual(sess_info["unread"], 2)

            m1 = [m for m in b.messages if m.get("msg_id") == "7001"][0]
            m2 = [m for m in b.messages if m.get("msg_id") == "7002"][0]
            self.assertTrue(m1["mentioned"])
            self.assertFalse(m2["mentioned"])
            # @提醒是一条黄色 WARN 日志放在 pre 中，聊天正文本身仍全部是纯白 plain
            self.assertTrue(any(l["kind"] == "yellow" and "mention.alert" in l["text"] for l in m1["pre"]))
            self.assertTrue(all(l["kind"] == "plain" for l in m1["lines"]))

            # TUI 选择器显示「有人@你」徽标并黄色高亮
            ui = tui.TerminalUI("http://127.0.0.1:1")
            ui.sessions = b.public_sessions()
            ui.mode = "picker"
            ui.rebuild_picker_items(draw=False)
            buf, old = io.StringIO(), sys.stdout
            sys.stdout = buf
            try:
                ui.draw_picker()
            finally:
                sys.stdout = old
            out = buf.getvalue()
            self.assertIn("有人@你", out)
            self.assertIn("[有人@你]", out)

            # 进入会话后 @ 计数清零
            b.mark_session_read(idx)
            sess_info = [s for s in b.public_sessions() if s["index"] == idx][0]
            self.assertEqual(sess_info["mentions"], 0)
            self.assertEqual(sess_info["unread"], 0)
        finally:
            b.hist_store.close()

    def test_store_migration_retention_checkpoint_and_close(self):
        import sqlite3
        dbp = os.path.join(self.tmpdir.name, "legacy.db")
        conn = sqlite3.connect(dbp)
        conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, skey TEXT NOT NULL, stype TEXT NOT NULL, sid INTEGER NOT NULL, msg_id TEXT NOT NULL DEFAULT '', ts INTEGER NOT NULL, time_str TEXT NOT NULL, sender_name TEXT NOT NULL, text TEXT NOT NULL, is_self INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO messages (skey, stype, sid, msg_id, ts, time_str, sender_name, text) VALUES ('group:1','group',1,'old1',?, '00:00:00','甲','旧数据')", (int(time.time()),))
        conn.commit()
        conn.close()

        store = HistoryStore(dbp, max_rows=12, max_age_days=30)
        # 旧表自动迁移出新列，旧行默认未撤回未@
        rows = store.query("group", 1, 5)
        self.assertEqual(rows[0]["text"], "旧数据")
        self.assertFalse(rows[0]["recalled"])

        # 超过条数上限与超龄清理
        now = int(time.time())
        for i in range(20):
            store.add("group", 2, f"m{i}", now, "16:00:00", "乙", "x" * 4096, False)
        store.add("group", 2, "ancient", now - 40 * 86400, "00:00:00", "乙", "上古消息", False)
        store.maintain()
        all_now = now - 30 * 86400
        self.assertLessEqual(store.total_count(), 12 + 1)  # 旧行可能因条数上限被挤掉，超龄行一定不存在
        self.assertIsNone(store.get_by_msg_id("ancient"))
        self.assertTrue(all(r["ts"] >= all_now for r in store.query("group", 2, 100)))
        st = store.stats()
        self.assertIn("wal_bytes", st)
        self.assertLessEqual(st["wal_bytes"], 65536)  # checkpoint(TRUNCATE) 后 WAL 已收缩

        store.close()
        store.close()  # 幂等不报错
        store.add("group", 2, "after_close", now, "16:00:01", "乙", "不应写入", False)
        self.assertEqual(store.total_count(), 0)

    def test_status_info_reports_storage_stats(self):
        b = IsolatedBridge(self.tmpdir.name, history_max_rows=1234, history_max_days=7)
        b.napcat_webui_info = lambda: {"reachable": False}
        b.call_onebot = lambda ep, payload, timeout=6: (_ for _ in ()).throw(RuntimeError("offline"))
        try:
            st = b.status_info()
            self.assertEqual(st["archive_max_rows"], 1234)
            self.assertEqual(st["archive_max_days"], 7)
            self.assertIn("archive_db_kb", st)
            self.assertIn("archive_wal_kb", st)
        finally:
            b.hist_store.close()


class CommandMenuTests(unittest.TestCase):
    def make_ui(self):
        ui = tui.TerminalUI("http://127.0.0.1:1")
        ui.cols, ui.rows = 100, 30
        # 避免单测向 stdout 画菜单或触发联网
        ui.draw_bottom = lambda force=False: None
        ui.write_lines = lambda *a, **kw: None
        return ui

    def test_match_prefix_alias_and_rules(self):
        all_m = tui.compute_cmd_matches("/")
        self.assertGreaterEqual(len(all_m), 20)
        self.assertTrue(all(x["cmd"].startswith("/") for x in all_m))
        st = tui.compute_cmd_matches("/st")
        self.assertEqual(st[0]["cmd"], "/status")
        em = tui.compute_cmd_matches("/em")
        self.assertEqual(em[0]["cmd"], "/emoji")  # 别名 /em 命中
        self.assertEqual(tui.compute_cmd_matches("hello"), [])
        self.assertEqual(tui.compute_cmd_matches("/不存在xyz"), [])
        # 所有目录指令确实在 handle_normal_input 里有实现（抽查核心新指令）
        for name in ("/search", "/recall", "/pin", "/status", "/face", "/emoji"):
            self.assertTrue(any(c["cmd"] == name for c in tui.compute_cmd_matches(name)))

    def test_menu_active_conditions(self):
        ui = self.make_ui()
        ui.inp.insert("/")
        self.assertTrue(ui._menu_active())
        ui.inp.insert("g ")
        self.assertFalse(ui._menu_active())  # 输入参数时空格后不再弹指令菜单
        ui2 = self.make_ui()
        ui2.blind = True
        ui2.inp.insert("/st")
        self.assertFalse(ui2._menu_active())  # 盲打模式不弹指令提示

    def test_tab_completes_instead_of_picker(self):
        ui = self.make_ui()
        ui.inp.insert("/sta")
        ui.handle_key("\t")
        self.assertEqual(ui.inp.text, "/status")
        self.assertEqual(ui.mode, "normal")  # 没有因为 Tab 打开会话选择器
        self.assertFalse(ui.inp.text.endswith(" "))  # 无参指令补全不加空格

    def test_enter_no_arg_executes_and_arg_completes(self):
        ui = self.make_ui()
        executed = []
        ui.handle_normal_input = lambda s: executed.append(s)
        ui.inp.insert("/sta")
        ui.handle_key("\r")
        self.assertEqual(executed, ["/status"])
        self.assertEqual(ui.inp.text, "")

        # 带参指令部分匹配 Enter 只补全不执行
        ui.inp.insert("/sea")
        ui.handle_key("\r")
        self.assertEqual(executed, ["/status"])
        self.assertEqual(ui.inp.text, "/search ")
        # 继续输关键词回车后正常走 handle_normal_input
        ui.inp.insert("哈哈")
        ui.handle_key("\r")
        self.assertEqual(executed, ["/status", "/search 哈哈"])

    def test_arrows_select_and_esc_dismisses_menu_only(self):
        ui = self.make_ui()
        ui.inp.insert("/")
        m0 = ui._menu_matches()
        self.assertGreater(len(m0), 2)
        ui.handle_key("<DOWN>")
        self.assertEqual(ui.menu_sel, 1)
        ui.handle_key("<UP>")
        self.assertEqual(ui.menu_sel, 0)
        # 第一次 Esc 只收起菜单，不进入老板警戒态
        ui.handle_key("\x1b")
        self.assertEqual(ui.mode, "normal")
        self.assertFalse(ui._menu_active())
        # 再编辑输入菜单恢复；或者不按编辑再按 Esc 进入老板态
        ui.handle_key("\x1b")
        self.assertEqual(ui.mode, "locked")

    def test_menu_render_lines_and_clear(self):
        ui = self.make_ui()
        ui.draw_bottom = tui.TerminalUI.draw_bottom.__get__(ui, tui.TerminalUI)  # 用真实绘制
        ui.size = lambda: (100, 30)
        import contextlib
        buf = io.StringIO()
        ui.inp.insert("/")
        with contextlib.redirect_stdout(buf):
            ui.draw_bottom(force=True)
        self.assertGreater(ui._menu_drawn_h, 1)
        self.assertEqual(ui.region_top(), 30 - 2 - ui._menu_drawn_h)
        self.assertIn("/ls", buf.getvalue())
        # 输入非斜杠后菜单收起，高度归 0 且输出含清行序列
        buf2 = io.StringIO()
        ui.inp.clear()
        ui.inp.insert("hi")
        with contextlib.redirect_stdout(buf2):
            ui.draw_bottom()
        self.assertEqual(ui._menu_drawn_h, 0)
        self.assertIn("\x1b[K", buf2.getvalue())
        self.assertEqual(ui.region_top(), 28)


class PortabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_resolve_napcat_dirs_custom_and_portable(self):
        root = self.tmpdir.name
        # 构造 NodeShell 形态：<root>/D_NapCat/index.js + napcat/config
        shell = os.path.join(root, "D_NapCat")
        os.makedirs(os.path.join(shell, "napcat", "config"))
        open(os.path.join(shell, "index.js"), "w").write("// stub")
        node_dir, home = server.resolve_napcat_dirs({"napcat_dir": shell}, base_dir=root)
        self.assertEqual(os.path.normpath(node_dir), os.path.normpath(shell))
        self.assertEqual(os.path.normpath(home), os.path.normpath(os.path.join(shell, "napcat")))

        # 传 napcat 配置子目录也能识别
        nd2, hm2 = server.resolve_napcat_dirs({"napcat_dir": os.path.join(shell, "napcat")}, base_dir=root)
        self.assertEqual(os.path.normpath(nd2), os.path.normpath(shell))

        # config 里的路径在另一台机器上不存在时，自动回退到项目内便携目录（若存在）
        portable_shell = os.path.join(root, "NapCat", "NodeShell")
        os.makedirs(os.path.join(portable_shell, "napcat", "config"))
        open(os.path.join(portable_shell, "index.js"), "w").write("// stub")
        nd3, hm3 = server.resolve_napcat_dirs({"napcat_dir": "Z:\\nonexistent\\path\\napcat"}, base_dir=root)
        self.assertEqual(os.path.normpath(nd3), os.path.normpath(portable_shell))

    def test_merge_and_provision_onebot_config_idempotent(self):
        ndir = os.path.join(self.tmpdir.name, "NodeShell")
        nhome = os.path.join(ndir, "napcat")
        os.makedirs(os.path.join(nhome, "config"))
        open(os.path.join(ndir, "index.js"), "w").write("// stub")
        cfg_dir = os.path.join(nhome, "config")
        # 预置用户自己的 websocketServers 和已存在的按账号配置
        existing = {
            "network": {
                "httpServers": [],
                "httpClients": [],
                "websocketServers": [{"name": "keep-me", "port": 3001}],
            },
            "parseMultMsg": True,
        }
        with open(os.path.join(cfg_dir, "onebot11_123456.json"), "w", encoding="utf-8") as f:
            json.dump(existing, f)
        w1 = server.provision_onebot_config_files(nhome, 3000, "http://127.0.0.1:8765/onebot")
        self.assertTrue(w1)
        w2 = server.provision_onebot_config_files(nhome, 3000, "http://127.0.0.1:8765/onebot")
        self.assertEqual(w2, [])  # 第二次完全幂等，不再重写文件

        for fn in ("onebot11.json", "onebot11_123456.json"):
            d = json.load(open(os.path.join(cfg_dir, fn), encoding="utf-8"))
            self.assertEqual(len(d["network"]["httpServers"]), 1)
            self.assertEqual(len(d["network"]["httpClients"]), 1)
            self.assertEqual(d["network"]["httpClients"][0]["url"], "http://127.0.0.1:8765/onebot")
            self.assertFalse(d["network"]["httpClients"][0]["reportSelfMessage"])
        d_uin = json.load(open(os.path.join(cfg_dir, "onebot11_123456.json"), encoding="utf-8"))
        self.assertTrue(d_uin["parseMultMsg"])
        self.assertEqual(d_uin["network"]["websocketServers"][0]["port"], 3001)
        env_txt = open(os.path.join(cfg_dir, ".env"), encoding="utf-8").read()
        self.assertIn("NAPCAT_DISABLE_MULTI_PROCESS=1", env_txt)

    def test_provisioned_used_by_bridge_hot_apply_diff_only(self):
        # Bridge.ensure_onebot_provisioned 只在 NapCat 已安装时写文件，且配置一致时不调用 SetConfig
        ndir = os.path.join(self.tmpdir.name, "NodeShell")
        nhome = os.path.join(ndir, "napcat")
        os.makedirs(os.path.join(nhome, "config"))
        open(os.path.join(ndir, "index.js"), "w").write("// stub")
        b = IsolatedBridge(self.tmpdir.name, napcat_dir=nhome, listen_port=18765)
        try:
            calls = []
            b.napcat_webui_info = lambda: {"reachable": True, "host": "127.0.0.1", "port": 16099, "token": "t", "url": "http://127.0.0.1:16099/webui?token=t"}
            merged_net = server.merge_onebot_network({}, 13000, "http://127.0.0.1:18765/onebot", "")

            def fake_webui(ep, payload=None, timeout=10):
                calls.append(ep)
                if ep.endswith("GetConfig"):
                    return {"code": 0, "data": merged_net}
                return {"code": 0, "data": None}

            b.webui_api = fake_webui
            r = b.ensure_onebot_provisioned(hot_apply=True)
            self.assertTrue(r["ok"])
            self.assertTrue(r["hot_applied"])
            self.assertFalse(any("SetConfig" in c for c in calls))  # 已一致，不触发 SetConfig
        finally:
            b.hist_store.close()

    def test_tui_base_url_respects_custom_port(self):
        d = os.path.join(self.tmpdir.name, "cfg")
        os.makedirs(d)
        with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"listen_host": "127.0.0.1", "listen_port": 9765}, f)
        self.assertEqual(tui.resolve_local_base_url(d), "http://127.0.0.1:9765")
        with open(os.path.join(d, "config.local.json"), "w", encoding="utf-8") as f:
            json.dump({"listen_port": 18765}, f)
        self.assertEqual(tui.resolve_local_base_url(d), "http://127.0.0.1:18765")

    def test_setup_script_compile_and_default_path(self):
        import setup_napcat
        self.assertTrue(setup_napcat.ASSET_FULL.endswith(".zip"))
        self.assertTrue(os.path.isfile(os.path.join(setup_napcat.BASE_DIR, "setup_napcat.py")))


class MultiAccountTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmpdir.cleanup()

    def _quiet_bridge(self):
        b = IsolatedBridge(self.tmpdir.name)
        b.set_napcat_auto_login = lambda u, force=False: None
        return b

    def test_multi_account_registry_and_legacy_state_compat(self):
        d = self.tmpdir.name
        with open(os.path.join(d, "login_state.json"), "w", encoding="utf-8") as f:
            json.dump({"last_uin": "111111", "updated_at": 1.0}, f)  # 旧版单账号格式
        b = self._quiet_bridge()
        try:
            self.assertEqual(server.BridgeState._load_last_uin(b), "111111")
            b.remember_uin("111111", "号A")
            b.remember_uin("222222", "号B")
            with open(os.path.join(d, "login_state.json"), encoding="utf-8") as f:
                saved = json.load(f)
            self.assertEqual(saved["last_uin"], "222222")
            self.assertEqual(saved["accounts"]["111111"]["nickname"], "号A")
            self.assertEqual(saved["accounts"]["222222"]["nickname"], "号B")

            b.set_default_account("111111")
            self.assertEqual(b.default_uin, "111111")
            with open(os.path.join(d, "login_state.json"), encoding="utf-8") as f:
                saved2 = json.load(f)
            self.assertEqual(saved2["default_uin"], "111111")
            # 账号列表合并本地保存的昵称（无网络 NapCat 不可达也能展示本地保存项）
            b.ensure_napcat_running = lambda wait_sec=20, quick_uin="": False
            lst = b.list_login_accounts()
            uins = {x["uin"]: x for x in lst["accounts"]}
            self.assertIn("111111", uins)
            self.assertTrue(uins["111111"]["is_default"])
            self.assertEqual(uins["222222"]["nickname"], "号B")
        finally:
            b.hist_store.close()

    def test_account_storage_isolation_sessions_pins_history(self):
        d = self.tmpdir.name
        b = self._quiet_bridge()
        try:
            b.remember_uin("111111", "号A")
            idx_a = b.ensure_session("group", 1001)
            b.pinned_keys.add("group:1001")
            b.push_message("group", 1001, 8888, "张三", "A号专属历史消息", msg_id="ma1")
            b.persist_sessions()

            b.remember_uin("222222", "号B")
            self.assertEqual(b.account_uin, "222222")
            self.assertEqual(len(b.sessions), 0)  # 看不到 A 号的会话列表
            self.assertEqual(b.pinned_keys, set())
            self.assertEqual(b.hist_store.query("group", 1001, 10), [])  # 看不到 A 号的历史存档

            b.ensure_session("group", 2002)
            b.push_message("group", 2002, 9999, "李四", "B号专属历史消息", msg_id="mb1")
            b.persist_sessions()

            # 切回 A 号：会话、置顶、历史全部原样恢复，且没有 B 号数据混入
            b.remember_uin("111111")
            self.assertEqual(b.account_uin, "111111")
            self.assertIn("group:1001", b.pinned_keys)
            self.assertTrue(any(s["id"] == 1001 for s in b.sessions))
            self.assertFalse(any(s["id"] == 2002 for s in b.sessions))
            rows_a = b.hist_store.query("group", 1001, 10)
            self.assertEqual(len(rows_a), 1)
            self.assertEqual(rows_a[0]["text"], "A号专属历史消息")
            self.assertTrue(os.path.isfile(os.path.join(d, "history_111111.db")))
            self.assertTrue(os.path.isfile(os.path.join(d, "history_222222.db")))
            self.assertTrue(os.path.isfile(os.path.join(d, "session_state_111111.json")))
        finally:
            b.hist_store.close()

    def _stub_napcat_online_env(self, b, initial_cur_uin):
        state = {"logged_in": bool(initial_cur_uin), "cur_uin": initial_cur_uin or "", "killed": 0, "q_args": [], "sq_calls": []}

        def fake_ensure(wait_sec=20, quick_uin=""):
            if quick_uin:
                state["q_args"].append(str(quick_uin))
                state["cur_uin"] = str(quick_uin)
                state["logged_in"] = True  # 模拟 -q 参数启动后自动快速登录成功
            return True

        def fake_kill(wait_sec=10):
            state["killed"] += 1
            state["logged_in"] = False
            state["cur_uin"] = ""
            return True

        def fake_status():
            return {"isLogin": state["logged_in"], "loginPhase": "ready" if state["logged_in"] else "waiting_qrcode"}

        def fake_webui(ep, payload=None, timeout=10):
            if ep.endswith("SetQuickLogin"):
                state["sq_calls"].append(dict(payload or {}))
                state["cur_uin"] = str((payload or {}).get("uin"))
                state["logged_in"] = True
                return {"code": 0}
            if ep.endswith("GetQQLoginInfo"):
                return {"code": 0, "data": {"uin": state["cur_uin"]}}
            return {"code": 0, "data": {}}

        def fake_call_onebot(ep, payload, timeout=6):
            if ep.endswith("get_login_info"):
                return {"data": {"user_id": int(state["cur_uin"]), "nickname": "昵称" + state["cur_uin"][-2:]}}
            if ep.endswith("get_group_list"):
                return {"data": [{"group_id": 1001, "group_name": "测试群"}]}
            if ep.endswith("get_friend_list"):
                return {"data": [{"user_id": 8888, "nickname": "好友甲"}]}
            return {"data": {}}

        b.ensure_napcat_running = fake_ensure
        b.ensure_onebot_provisioned = lambda hot_apply=True, extra_uins=None: {"ok": True}
        b.check_qq_login_status = fake_status
        b.webui_api = fake_webui
        b.call_onebot = fake_call_onebot
        b._kill_napcat_process = fake_kill
        return state

    def test_switch_to_already_online_account_does_not_restart(self):
        b = self._quiet_bridge()
        try:
            st = self._stub_napcat_online_env(b, "111111")
            b._get_quick_login_map = lambda: {"111111": {"uin": "111111", "nickName": "昵称11", "isQuickLogin": True}}
            r = b.switch_to_account("111111", wait_sec=3)
            self.assertTrue(r["logged_in"])
            self.assertTrue(r.get("already"))
            self.assertEqual(st["killed"], 0)
            self.assertEqual(st["q_args"], [])
            self.assertEqual(b.account_uin, "111111")
        finally:
            b.hist_store.close()

    def test_switch_expired_target_keeps_current_online_account(self):
        b = self._quiet_bridge()
        try:
            st = self._stub_napcat_online_env(b, "111111")
            b._get_quick_login_map = lambda: {"111111": {"uin": "111111", "isQuickLogin": True}}
            r = b.switch_to_account("333333", wait_sec=3)
            self.assertFalse(r["ok"])
            self.assertTrue(r.get("need_qr"))
            self.assertEqual(st["killed"], 0)  # 目标无免扫码凭证时绝不动当前在线号
            self.assertTrue(st["logged_in"])
            self.assertEqual(st["cur_uin"], "111111")
        finally:
            b.hist_store.close()

    def test_switch_different_online_account_restarts_with_quick_uin(self):
        b = self._quiet_bridge()
        try:
            st = self._stub_napcat_online_env(b, "111111")
            b._get_quick_login_map = lambda: {
                "111111": {"uin": "111111", "nickName": "号A", "isQuickLogin": True},
                "222222": {"uin": "222222", "nickName": "号B", "isQuickLogin": True},
            }
            r = b.switch_to_account("222222", wait_sec=8)
            self.assertTrue(r["logged_in"], r)
            self.assertEqual(r["method"], "switch_restart")
            self.assertEqual(st["killed"], 1)
            self.assertEqual(st["q_args"], ["222222"])
            self.assertEqual(b.account_uin, "222222")
            self.assertTrue(r.get("sessions") is not None)
            self.assertEqual(r["group_count"], 1)
        finally:
            b.hist_store.close()

    def test_switch_when_logged_out_calls_setquicklogin_directly(self):
        b = self._quiet_bridge()
        try:
            st = self._stub_napcat_online_env(b, "")
            b._get_quick_login_map = lambda: {"222222": {"uin": "222222", "nickName": "号B", "isQuickLogin": True}}
            r = b.switch_to_account("222222", wait_sec=5)
            self.assertTrue(r["logged_in"])
            self.assertEqual(r["method"], "quick_login")
            self.assertEqual(st["killed"], 0)
            self.assertEqual(st["sq_calls"], [{"uin": "222222"}])
            self.assertEqual(b.account_uin, "222222")
        finally:
            b.hist_store.close()

    def test_switch_detects_desktop_qq_account_conflict_fast(self):
        b = self._quiet_bridge()
        try:
            st = self._stub_napcat_online_env(b, "")
            # 模拟 QQ 内核冲突：loginError 立即返回“无法重复登录”，且二维码也带新 url（不能误判为可继续扫码）
            b.check_qq_login_status = lambda: {
                "isLogin": False, "loginPhase": "waiting_qrcode",
                "loginError": "当前账号(222222)已登录,无法重复登录",
            }
            b._submit_set_quick_login = lambda target: None
            b._get_quick_login_map = lambda: {"222222": {"uin": "222222", "nickName": "号B", "isQuickLogin": True}}
            t0 = time.time()
            r = b.switch_to_account("222222", wait_sec=30)
            self.assertLess(time.time() - t0, 5.0)
            self.assertFalse(r["ok"])
            self.assertEqual(r["reason"], "account_conflict")
            self.assertEqual(r["conflict_uin"], "222222")
            self.assertFalse(r["need_qr"])
            self.assertEqual(r["message"], "检测到官方QQ已登录, 请关闭")
        finally:
            b.hist_store.close()

    def test_provision_extra_uins_creates_account_specific_config(self):
        nhome = os.path.join(self.tmpdir.name, "napcat")
        server.provision_onebot_config_files(nhome, 3000, "http://127.0.0.1:8765/onebot", extra_uins=["778899"])
        p = os.path.join(nhome, "config", "onebot11_778899.json")
        self.assertTrue(os.path.isfile(p))
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        net = d["network"]
        self.assertEqual(net["httpServers"][0]["port"], 3000)
        self.assertEqual(net["httpClients"][0]["url"], "http://127.0.0.1:8765/onebot")

    def test_tui_account_picker_keys_and_qr_entry(self):
        ui = tui.TerminalUI("http://127.0.0.1:1")
        ui.acct_items = [
            {"uin": "111111", "nickname": "号A", "is_quick_login": True},
            {"uin": "222222", "nickname": "号B", "is_quick_login": True},
        ]
        ui.mode = "acct"
        orig_out = sys.stdout
        sys.stdout = io.StringIO()
        try:
            self.assertIsNone(ui.handle_acct_key("<DOWN>"))
            self.assertEqual(ui.acct_sel, 1)
            self.assertEqual(ui.handle_acct_key("\r"), "acct_switch:222222")
            self.assertEqual(ui.handle_acct_key("1"), "acct_switch:111111")
            self.assertEqual(ui.acct_sel, 0)
            self.assertEqual(ui.handle_acct_key("d"), "acct_default:111111")
            self.assertIsNone(ui.handle_acct_key("s"))  # S 进入扫码页
            self.assertEqual(ui.mode, "qr")
            self.assertFalse(ui.qr_try_auto)
            ui.mode = "acct"
            ui.handle_acct_key("\x1b")  # Esc 直接回正常聊天
            self.assertEqual(ui.mode, "normal")
        finally:
            sys.stdout = orig_out

    def test_cmd_catalog_qr_aliases(self):
        names = [m["cmd"] for m in tui.compute_cmd_matches("/acc")]
        self.assertIn("/qr", names)

    def test_prepare_qr_login_online_restarts_and_clears_autologin(self):
        d = self.tmpdir.name
        ndir = os.path.join(d, "napcat")
        os.makedirs(os.path.join(ndir, "config"))
        os.makedirs(os.path.join(ndir, "cache"))
        wpath = os.path.join(ndir, "config", "webui.json")
        with open(wpath, "w", encoding="utf-8") as f:
            json.dump({"host": "127.0.0.1", "port": 6099, "token": "t", "autoLoginAccount": "1357991837"}, f)
        raw_qp = os.path.join(ndir, "cache", "qrcode.png")
        with open(raw_qp, "wb") as f:
            f.write(b"old_png_bytes_" * 20)

        b = self._quiet_bridge()
        b.cfg["napcat_dir"] = ndir
        state = {"isLogin": True, "killed": 0, "q_args": []}
        try:
            b.napcat_webui_info = lambda: {"reachable": True, "url": "http://127.0.0.1:6099/webui?token=t", "host": "127.0.0.1", "port": 6099}
            b.check_qq_login_status = lambda: {"isLogin": state["isLogin"], "loginPhase": "ready" if state["isLogin"] else "waiting_qrcode"}
            b._current_logged_uin = lambda: "1357991837"

            def fake_kill(wait_sec=10):
                state["killed"] += 1
                state["isLogin"] = False
                return True

            def fake_ensure(wait_sec=20, quick_uin=""):
                state["q_args"].append(quick_uin)
                return True

            def fake_webui(ep, payload=None, timeout=10):
                if ep.endswith("RefreshQRcode"):
                    # 模拟新二维码写入（确保 mtime 变化）
                    time.sleep(0.02)
                    with open(raw_qp, "wb") as wf:
                        wf.write(b"fresh_new_qr_png_bytes_" * 20)
                    return {"code": 0, "data": {"qrcodeurl": "https://example/qr"}}
                return {"code": 0, "data": {}}

            b._kill_napcat_process = fake_kill
            b.ensure_napcat_running = fake_ensure
            b.webui_api = fake_webui
            r = b.prepare_qr_login()
            self.assertTrue(r["ok"], r)
            self.assertTrue(r["restarted"])
            self.assertEqual(r["restarted_from_uin"], "1357991837")
            self.assertEqual(state["killed"], 1)
            self.assertEqual(state["q_args"], [""])  # 重启不能带 -q，否则又把旧号登回去
            with open(wpath, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["autoLoginAccount"], "")
        finally:
            b.hist_store.close()

    def test_prepare_qr_login_offline_does_not_restart(self):
        ndir = os.path.join(self.tmpdir.name, "napcat")
        os.makedirs(os.path.join(ndir, "config"))
        os.makedirs(os.path.join(ndir, "cache"))
        with open(os.path.join(ndir, "config", "webui.json"), "w", encoding="utf-8") as f:
            json.dump({"host": "127.0.0.1", "port": 6099, "token": "t", "autoLoginAccount": ""}, f)
        raw_qp = os.path.join(ndir, "cache", "qrcode.png")

        b = self._quiet_bridge()
        b.cfg["napcat_dir"] = ndir
        try:
            b.napcat_webui_info = lambda: {"reachable": True, "url": "u", "host": "127.0.0.1", "port": 6099}
            b.check_qq_login_status = lambda: {"isLogin": False, "loginPhase": "waiting_qrcode"}
            b._kill_napcat_process = lambda wait_sec=10: (_ for _ in ()).throw(AssertionError("offline 不应杀进程"))

            def fake_webui(ep, payload=None, timeout=10):
                with open(raw_qp, "wb") as wf:
                    wf.write(b"qr_bytes_" * 30)
                return {"code": 0}

            b.webui_api = fake_webui
            r = b.prepare_qr_login()
            self.assertTrue(r["ok"])
            self.assertFalse(r["restarted"])
            self.assertEqual(r["restarted_from_uin"], "")
        finally:
            b.hist_store.close()

    def test_qr_exclusive_blocks_background_autologin_and_state_writes(self):
        b = self._quiet_bridge()
        b.cfg["napcat_dir"] = os.path.join(self.tmpdir.name, "no_webui_dir")
        os.makedirs(os.path.join(b.cfg["napcat_dir"], "config"))
        calls = {"ensure": 0}
        b.ensure_napcat_running = lambda *a, **kw: calls.__setitem__("ensure", calls["ensure"] + 1) or True
        try:
            b._qr_exclusive_until = time.time() + 60
            r = b.try_quick_login()
            self.assertFalse(r["ok"])
            self.assertEqual(r["reason"], "qr_exclusive_active")
            self.assertEqual(calls["ensure"], 0)  # 独占期内不触发任何 NapCat 拉起/自动登录

            server.BridgeState.set_napcat_auto_login(b, "111111")
            self.assertFalse(os.path.exists(os.path.join(b.cfg["napcat_dir"], "config", "webui.json")))

            b.handle_onebot_event({
                "post_type": "message", "message_type": "group", "group_id": 12345,
                "user_id": 999, "self_id": 222222, "message_id": 1, "time": int(time.time()),
                "sender": {"nickname": "路人"}, "message": [{"type": "text", "data": {"text": "hi"}}],
            })
            self.assertNotEqual(b.last_uin, "222222")  # 扫码页期间不被别的 self_id 改自动登录目标

            b._qr_exclusive_until = 0.0
            server.BridgeState.set_napcat_auto_login(b, "111111")
            wpath = os.path.join(b.cfg["napcat_dir"], "config", "webui.json")
            self.assertTrue(os.path.isfile(wpath))
        finally:
            b.hist_store.close()

    def test_tui_cancel_qr_restores_previous_account(self):
        ui = tui.TerminalUI("http://127.0.0.1:1")
        ui.mode = "qr"
        ui._qr_restore_uin = "1357991837"
        spawned = []

        class DummyThread:
            def __init__(self, target=None, args=(), daemon=None, **kw):
                self.target = target
                self.args = args
                spawned.append((target, args))

            def start(self):
                pass

        orig_out = sys.stdout
        orig_thread = tui.threading.Thread
        sys.stdout = io.StringIO()
        tui.threading.Thread = DummyThread
        try:
            ui.exit_qr_mode()
            self.assertEqual(ui.mode, "normal")
            self.assertEqual(ui._qr_restore_uin, "")
            targets = [t for (t, a) in spawned if t == ui._restore_prev_account_worker]
            self.assertEqual(len(targets), 1)
            self.assertEqual(spawned[0][1], ("1357991837",))

            # 扫码成功后退出不应触发恢复原账号
            spawned.clear()
            ui.mode = "qr"
            ui._qr_restore_uin = "1357991837"
            ui.http_post = lambda path, body, timeout=10: {"ok": True, "nickname": "新号", "uin_masked": "123****456"}
            ui.http_get = lambda path, timeout=10: {"sessions": [{"index": 0, "type": "group", "id": 1, "fake_path": "tests/test_auth.py", "title": "测试群"}], "last_seq": 10}
            ui._finish_qr_login()
            self.assertEqual(ui.mode, "normal")
            self.assertEqual(len(spawned), 0)
            self.assertEqual(ui.active_session, 0)
        finally:
            tui.threading.Thread = orig_thread
            sys.stdout = orig_out


class ReliabilityTests(unittest.TestCase):
    def _make_ui(self):
        ui = tui.TerminalUI("http://127.0.0.1:1")
        ui.cols, ui.rows = 100, 30
        ui._out = []
        ui.write_lines = lambda lines, force=False: ui._out.extend(lines)
        ui.draw_bottom = lambda force=False: None
        return ui

    def test_post_send_is_nonblocking(self):
        ui = self._make_ui()
        ui.active_session = 0
        import threading as _th
        started = _th.Event()

        def slow_post(path, body, timeout=12):
            started.set()
            time.sleep(1.5)
            return {"ok": True}

        ui.http_post = slow_post
        t0 = time.time()
        ui.send_text("hello")
        elapsed = time.time() - t0
        self.assertLess(elapsed, 0.3, "send_text must not block keyboard thread")
        self.assertTrue(started.wait(2.0))

    def test_post_send_heals_backend_and_retries(self):
        ui = self._make_ui()
        ui.active_session = 0
        calls = []

        def flaky_post(path, body, timeout=12):
            calls.append(path)
            if path == "/api/history":
                return {"lines": []}
            if len(calls) == 1:
                raise OSError("connection refused")
            return {"ok": True}

        ui.http_post = flaky_post
        orig_ensure = tui.ensure_backend
        tui.ensure_backend = lambda base, force_restart=False: True
        try:
            ui._post_send_worker({"session_index": 0, "text": "补发我"}, confirm=False)
        finally:
            tui.ensure_backend = orig_ensure
        self.assertEqual(calls, ["/api/send", "/api/send"] if "/api/history" not in calls else calls)
        self.assertIn("/api/send", calls)
        self.assertEqual(calls.count("/api/send"), 2)
        self.assertEqual(ui.inp.text, "")  # 成功则不残留原文

    def test_post_send_persistent_failure_restores_text(self):
        ui = self._make_ui()
        ui.active_session = 0
        ui.http_post = lambda path, body, timeout=12: (_ for _ in ()).throw(OSError("still down"))
        orig_ensure = tui.ensure_backend
        tui.ensure_backend = lambda base, force_restart=False: False
        try:
            ui._post_send_worker({"session_index": 0, "text": "别弄丢这句"}, confirm=False)
        finally:
            tui.ensure_backend = orig_ensure
        self.assertEqual(ui.inp.text, "别弄丢这句")
        self.assertTrue(any("发送未成功" in x.get("text", "") for x in ui._out if isinstance(x, dict)))

    def test_resync_after_reconnect_resets_seq_cursor(self):
        ui = self._make_ui()
        ui.last_seq = 999  # 旧后端已积累的大游标
        ui.last_amb = 888
        ui.active_session = 2

        def fake_get(path, timeout=10):
            return {"sessions": [{"index": 2, "fake_path": "tests/test_inventory.py"}], "last_seq": 3, "last_amb": 1}

        ui.http_get = fake_get
        ui.http_post = lambda path, body, timeout=10: {"lines": [{"kind": "plain", "text": "hist"}]}
        ok = ui._resync_after_reconnect()
        self.assertTrue(ok)
        self.assertEqual(ui.last_seq, 3)
        self.assertEqual(ui.last_amb, 1)
        self.assertTrue(any(x.get("text") == "hist" for x in ui._out if isinstance(x, dict)))

    def test_call_onebot_raises_on_status_failed(self):
        b = IsolatedBridge(tempfile.mkdtemp())
        b.cfg["onebot_http_url"] = "http://127.0.0.1:9"

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"status": "failed", "retcode": 0, "message": "bad target"}).encode("utf-8")

        orig_open = server.LOCAL_OPENER.open
        server.LOCAL_OPENER.open = lambda req, timeout=10: FakeResp()
        try:
            with self.assertRaises(RuntimeError):
                b.call_onebot("/send_group_msg", {})
        finally:
            server.LOCAL_OPENER.open = orig_open
            b.hist_store.close()


if __name__ == "__main__":
    unittest.main()
