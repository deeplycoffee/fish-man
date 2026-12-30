# -*- coding: utf-8 -*-
"""
本地消息历史存档（纯标准库 sqlite3）

解决 NapCat 部分群本地无缓存、拉历史返回“消息undefined不存在”的问题：
后端每收到/发出一条消息就顺手存档一份，重启不丢，越用越全。
"""

import sqlite3
import threading
import time


class HistoryStore:
    def __init__(self, db_path):
        self.db_path = db_path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    skey TEXT NOT NULL,
                    stype TEXT NOT NULL,
                    sid INTEGER NOT NULL,
                    msg_id TEXT NOT NULL DEFAULT '',
                    ts INTEGER NOT NULL,
                    time_str TEXT NOT NULL,
                    sender_name TEXT NOT NULL,
                    text TEXT NOT NULL,
                    is_self INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_messages_skey_ts ON messages(skey, ts, id)"
            )
            self.conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_messages_skey_msgid ON messages(skey, msg_id) WHERE msg_id != ''"
            )

    def add(self, stype, sid, msg_id, ts, time_str, sender_name, text, is_self=False):
        skey = f"{stype}:{int(sid)}"
        mid = "" if msg_id is None else str(msg_id)
        try:
            ts_i = int(ts)
        except Exception:
            ts_i = int(time.time())
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO messages (skey, stype, sid, msg_id, ts, time_str, sender_name, text, is_self) VALUES (?,?,?,?,?,?,?,?,?)",
                (skey, stype, int(sid), mid, ts_i, str(time_str), str(sender_name), str(text), 1 if is_self else 0),
            )

    def query(self, stype, sid, count=15):
        skey = f"{stype}:{int(sid)}"
        count = max(1, min(500, int(count)))
        with self.lock:
            cur = self.conn.execute(
                "SELECT msg_id, ts, time_str, sender_name, text, is_self FROM messages WHERE skey=? ORDER BY ts DESC, id DESC LIMIT ?",
                (skey, count),
            )
            rows = cur.fetchall()
        out = []
        for r in reversed(rows):
            out.append({
                "msg_id": r[0], "ts": r[1], "time": r[2], "sender_name": r[3], "text": r[4], "is_self": bool(r[5]),
            })
        return out

    def search(self, keyword, stype=None, sid=None, limit=20):
        kw = f"%{keyword}%"
        with self.lock:
            if stype and sid is not None:
                cur = self.conn.execute(
                    "SELECT skey, ts, time_str, sender_name, text, is_self FROM messages WHERE skey=? AND text LIKE ? ORDER BY ts DESC LIMIT ?",
                    (f"{stype}:{int(sid)}", kw, int(limit)),
                )
            else:
                cur = self.conn.execute(
                    "SELECT skey, ts, time_str, sender_name, text, is_self FROM messages WHERE text LIKE ? ORDER BY ts DESC LIMIT ?",
                    (kw, int(limit)),
                )
            rows = cur.fetchall()
        return [{"skey": r[0], "time": r[2], "sender_name": r[3], "text": r[4], "is_self": bool(r[5])} for r in rows]

    def delete_msg(self, msg_id):
        if msg_id in (None, ""):
            return
        with self.lock, self.conn:
            self.conn.execute("DELETE FROM messages WHERE msg_id=?", (str(msg_id),))

    def total_count(self):
        with self.lock:
            cur = self.conn.execute("SELECT COUNT(*) FROM messages")
            return int(cur.fetchone()[0])

    def close(self):
        with self.lock:
            try:
                self.conn.close()
            except Exception:
                pass
