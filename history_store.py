# -*- coding: utf-8 -*-
"""
本地消息历史存档（纯标准库 sqlite3）

- 撤回不删除原内容：群友撤回只把 recalled 置 1，原文永久保留可回看（recall_last 主动清理除外）。
- 存储健康：自动迁移旧表结构；按条数上限与保留天数滚动清理；定期 wal_checkpoint(TRUNCATE) 防止 WAL 无限膨胀；
  close() 时主动 checkpoint 并关闭连接（幂等安全）。
"""

import os
import sqlite3
import threading
import time


class HistoryStore:
    def __init__(self, db_path, max_rows=50000, max_age_days=30):
        self.db_path = db_path
        self.max_rows = int(max_rows or 0)
        self.max_age_days = float(max_age_days or 0)
        self.lock = threading.RLock()
        self._closed = False
        self._writes = 0
        self._last_maint = time.time()
        self.conn = sqlite3.connect(db_path, check_same_thread=False, timeout=10)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA busy_timeout=5000;")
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
                    is_self INTEGER NOT NULL DEFAULT 0,
                    recalled INTEGER NOT NULL DEFAULT 0,
                    mentioned INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_messages_skey_ts ON messages(skey, ts, id)"
            )
            self.conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_messages_skey_msgid ON messages(skey, msg_id) WHERE msg_id != ''"
            )
        # 旧版本表结构自动补齐新列
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(messages)").fetchall()}
        with self.conn:
            if "recalled" not in cols:
                self.conn.execute("ALTER TABLE messages ADD COLUMN recalled INTEGER NOT NULL DEFAULT 0")
            if "mentioned" not in cols:
                self.conn.execute("ALTER TABLE messages ADD COLUMN mentioned INTEGER NOT NULL DEFAULT 0")
        # 启动时做一次轻量维护（清理过期/超量 + checkpoint）
        try:
            self.maintain()
        except Exception:
            pass

    def _maintain_if_needed(self):
        now = time.time()
        # 每 100 次写入或每小时触发一次维护
        if self._writes % 100 == 0 or now - self._last_maint >= 3600:
            try:
                self.maintain()
            except Exception:
                pass

    def maintain(self):
        """执行滚动清理（条数上限 + 保留天数）并收缩 WAL 文件（非事务上下文执行 checkpoint）。"""
        with self.lock:
            if self._closed:
                return
            now = time.time()
            self._last_maint = now
            with self.conn:
                if self.max_age_days > 0:
                    cutoff = int(now - self.max_age_days * 86400)
                    self.conn.execute("DELETE FROM messages WHERE ts < ?", (cutoff,))
                if self.max_rows > 0:
                    self.conn.execute(
                        "DELETE FROM messages WHERE id NOT IN (SELECT id FROM messages ORDER BY id DESC LIMIT ?)",
                        (self.max_rows,),
                    )
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);").fetchall()

    def add(self, stype, sid, msg_id, ts, time_str, sender_name, text, is_self=False, mentioned=False):
        skey = f"{stype}:{int(sid)}"
        mid = "" if msg_id is None else str(msg_id)
        try:
            ts_i = int(ts)
        except Exception:
            ts_i = int(time.time())
        with self.lock:
            if self._closed:
                return
            with self.conn:
                self.conn.execute(
                    "INSERT OR IGNORE INTO messages (skey, stype, sid, msg_id, ts, time_str, sender_name, text, is_self, mentioned) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (skey, stype, int(sid), mid, ts_i, str(time_str), str(sender_name), str(text), 1 if is_self else 0, 1 if mentioned else 0),
                )
                if mentioned and mid:
                    # 远端历史回补或重复上报时也确保 mentioned 标记不被忽略
                    self.conn.execute(
                        "UPDATE messages SET mentioned=1 WHERE skey=? AND msg_id=?",
                        (skey, mid),
                    )
            self._writes += 1
            self._maintain_if_needed()

    def query(self, stype, sid, count=15):
        skey = f"{stype}:{int(sid)}"
        count = max(1, min(500, int(count)))
        with self.lock:
            if self._closed:
                return []
            cur = self.conn.execute(
                "SELECT msg_id, ts, time_str, sender_name, text, is_self, recalled, mentioned FROM messages WHERE skey=? ORDER BY ts DESC, id DESC LIMIT ?",
                (skey, count),
            )
            rows = cur.fetchall()
        out = []
        for r in reversed(rows):
            out.append({
                "msg_id": r[0], "ts": r[1], "time": r[2], "sender_name": r[3], "text": r[4], "is_self": bool(r[5]),
                "recalled": bool(r[6]), "mentioned": bool(r[7]),
            })
        return out

    def search(self, keyword, stype=None, sid=None, limit=20):
        kw = f"%{keyword}%"
        with self.lock:
            if self._closed:
                return []
            if stype and sid is not None:
                cur = self.conn.execute(
                    "SELECT skey, ts, time_str, sender_name, text, is_self, recalled, mentioned FROM messages WHERE skey=? AND text LIKE ? ORDER BY ts DESC LIMIT ?",
                    (f"{stype}:{int(sid)}", kw, int(limit)),
                )
            else:
                cur = self.conn.execute(
                    "SELECT skey, ts, time_str, sender_name, text, is_self, recalled, mentioned FROM messages WHERE text LIKE ? ORDER BY ts DESC LIMIT ?",
                    (kw, int(limit)),
                )
            rows = cur.fetchall()
        return [
            {"skey": r[0], "time": r[2], "sender_name": r[3], "text": r[4], "is_self": bool(r[5]), "recalled": bool(r[6]), "mentioned": bool(r[7])}
            for r in rows
        ]

    def mark_recalled(self, msg_id, stype=None, sid=None):
        """将消息标记为已撤回（不删除原文），返回受影响行的信息列表用于实时提示。"""
        if msg_id in (None, "") or self._closed:
            return []
        mid = str(msg_id)
        with self.lock:
            if self._closed:
                return []
            sql = "SELECT skey, stype, sid, msg_id, ts, sender_name, text FROM messages WHERE msg_id=?"
            params = [mid]
            if stype and sid is not None:
                sql += " AND skey=?"
                params.append(f"{stype}:{int(sid)}")
            rows = self.conn.execute(sql, params).fetchall()
            with self.conn:
                if stype and sid is not None:
                    self.conn.execute(
                        "UPDATE messages SET recalled=1 WHERE msg_id=? AND skey=?",
                        (mid, f"{stype}:{int(sid)}"),
                    )
                else:
                    self.conn.execute("UPDATE messages SET recalled=1 WHERE msg_id=?", (mid,))
        return [
            {"skey": r[0], "stype": r[1], "sid": r[2], "msg_id": r[3], "ts": r[4], "sender_name": r[5], "text": r[6]}
            for r in rows
        ]

    def get_by_msg_id(self, msg_id):
        if msg_id in (None, ""):
            return None
        with self.lock:
            if self._closed:
                return None
            r = self.conn.execute(
                "SELECT skey, stype, sid, msg_id, ts, sender_name, text, recalled FROM messages WHERE msg_id=? LIMIT 1",
                (str(msg_id),),
            ).fetchone()
        if not r:
            return None
        return {"skey": r[0], "stype": r[1], "sid": r[2], "msg_id": r[3], "ts": r[4], "sender_name": r[5], "text": r[6], "recalled": bool(r[7])}

    def delete_msg(self, msg_id):
        if msg_id in (None, ""):
            return
        with self.lock:
            if self._closed:
                return
            with self.conn:
                self.conn.execute("DELETE FROM messages WHERE msg_id=?", (str(msg_id),))

    def total_count(self):
        with self.lock:
            if self._closed:
                return 0
            cur = self.conn.execute("SELECT COUNT(*) FROM messages")
            return int(cur.fetchone()[0])

    def stats(self):
        """返回存档行数、DB/WAL 文件大小（字节）与保留策略配置。"""
        with self.lock:
            rows = 0 if self._closed else int(self.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
        db_bytes = wal_bytes = 0
        if self.db_path != ":memory:":
            try:
                if os.path.exists(self.db_path):
                    db_bytes = os.path.getsize(self.db_path)
                if os.path.exists(self.db_path + "-wal"):
                    wal_bytes = os.path.getsize(self.db_path + "-wal")
            except Exception:
                pass
        return {
            "rows": rows,
            "db_bytes": db_bytes,
            "wal_bytes": wal_bytes,
            "total_bytes": db_bytes + wal_bytes,
            "max_rows": self.max_rows,
            "max_age_days": self.max_age_days,
        }

    def close(self):
        """主动收缩 WAL 并关闭连接（幂等，可重复调用）。"""
        with self.lock:
            if self._closed:
                return
            self._closed = True
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);").fetchall()
            except Exception:
                pass
            try:
                self.conn.close()
            except Exception:
                pass
