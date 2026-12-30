# -*- coding: utf-8 -*-
"""
场景化数据交互引擎（供 server.py 与 tui.py 共用）

产出两类行（格式均为 {"kind": ..., "text": ...}）：
  - ambient 场景背景流：成段连贯的开发场景（SQL 查询、依赖下载、报错堆栈、Vite HMR、pytest）
  - 聊天行：根据当前场景嵌入对应的数据字段（remark / note / body / data 等）
kind 可选值：dim, plain, green, red, yellow, cyan, purple, blue
"""

import random
import time

SCENARIOS = ["sql", "download", "error", "vite", "pytest"]

SCENARIO_LABELS = {
    "sql": "数据库 / Redis 查询",
    "download": "依赖与模型下载",
    "error": "接口报错与异常堆栈",
    "vite": "Vite HMR / WebSocket 帧",
    "pytest": "pytest 单元测试",
}

SCENARIO_CHOICES = {
    "1": "sql", "sql": "sql",
    "2": "download", "dl": "download", "download": "download",
    "3": "error", "err": "error", "error": "error",
    "4": "vite", "ws": "vite", "vite": "vite",
    "5": "pytest", "test": "pytest", "pytest": "pytest",
}

SQL_TABLES = ["t_order_record", "t_pay_callback", "t_user_param", "t_metric_snapshot", "task_schedule", "t_inventory_lock"]
SQL_MODULES = ["order_core", "pay_channel", "auth_service", "param_service", "report_job", "inventory_svc"]

DL_PACKAGES = [
    ("torch-2.4.1-cp312-cp312-win_amd64.whl", "2.4 GB"),
    ("onnxruntime_gpu-1.19.2-py3-none-any.whl", "286.4 MB"),
    ("model_weights_fp16.safetensors", "1.7 GB"),
    ("chromedriver-win64-131.0.6778.zip", "9.8 MB"),
    ("ffmpeg-master-latest-win64-gpl.zip", "168.2 MB"),
    ("faiss_cpu-1.9.0-py3-none-any.whl", "18.6 MB"),
    ("dataset_part_07.tar.gz", "512.0 MB"),
]

VUE_FILES = [
    "/src/views/ParametersView.vue", "/src/components/RequestDrawer.vue",
    "/src/views/MonitorView.vue", "/src/views/ModelView.vue",
    "/src/api/parameters.ts", "/src/stores/requestSource.ts",
]


def ts():
    return time.strftime("%H:%M:%S")


def L(kind, text):
    return {"kind": kind, "text": text}


class ScenarioEngine:
    def __init__(self, scenario="sql"):
        self.scenario = scenario if scenario in SCENARIOS else "sql"
        self.last_chunk_ts = 0.0
        self.fake_cwd = "D:\\projects\\order-service"
        self._dl_state = None

    def set_scenario(self, name):
        name = SCENARIO_CHOICES.get(str(name).lower(), None)
        if name:
            self.scenario = name
            self._dl_state = None
            return True
        return False

    def next_scenario(self):
        i = SCENARIOS.index(self.scenario)
        self.scenario = SCENARIOS[(i + 1) % len(SCENARIOS)]
        self._dl_state = None
        return self.scenario

    # ---------------- 背景场景片段（每次返回一段连贯行） ----------------
    def next_ambient_chunk(self):
        fn = {
            "sql": self._chunk_sql,
            "download": self._chunk_download,
            "error": self._chunk_error,
            "vite": self._chunk_vite,
            "pytest": self._chunk_pytest,
        }[self.scenario]
        return fn()

    def _chunk_sql(self):
        t = SQL_TABLES[random.randint(0, len(SQL_TABLES) - 1)]
        m = SQL_MODULES[random.randint(0, len(SQL_MODULES) - 1)]
        n = random.randint(2, 18)
        ms = round(random.uniform(0.8, 28.0), 2)
        choice = random.random()
        out = []
        if choice < 0.6:
            sql = f"SELECT id, module, status, update_time FROM {t} WHERE status IN (0,1) LIMIT {random.randint(10, 100)};"
            out.append(L("dim", f"{ts()} [SQL ] [{m}] {sql}"))
            if random.random() < 0.3:
                out.append(L("green", f"{ts()} [OK  ] {n} rows in set ({ms} ms)"))
            else:
                for i in range(min(n, 4)):
                    rid = random.randint(10200, 99800)
                    out.append(L("plain", f"{ts()} [ROW ] id={rid} module={m} status={random.choice([0,1,200])} cost_ms={round(random.uniform(1,9),1)}"))
                out.append(L("dim", f"{ts()} [SQL ] [{m}] OK, {n} rows in set ({ms} ms)"))
        elif choice < 0.8:
            out.append(L("dim", f"{ts()} [REDIS] [{m}] HGETALL cache:{t}:hot_v2 -> fields={random.randint(3, 24)} ttl=291s"))
            out.append(L("plain", f"{ts()} [POOL] [{m}] checkout conn=0x{random.randint(1000,9999):x} pool_used=6/20"))
        else:
            out.append(L("yellow", f"{ts()} [WARN] [{m}] slow query detected ({round(ms*8,1)} ms): SELECT * FROM {t} WHERE tenant_id = 1024"))
        return out

    def _chunk_download(self):
        # 维护一个进行中的下载任务，逐次推进进度条，形成真实连贯下载
        st = self._dl_state
        if st is None:
            pkg, size = random.choice(DL_PACKAGES)
            st = {"pkg": pkg, "size": size, "pct": random.randint(2, 15), "speed": round(random.uniform(6.0, 48.0), 1), "cid": random.randint(2, 12)}
            self._dl_state = st
            return [
                L("cyan", f"{ts()} [DL  ] Collecting {pkg}"),
                L("dim", f"{ts()} [DL  ]   Downloading {pkg} ({st['size']}) from https://cdn.internal.dev/artifacts/"),
            ]
        inc = random.randint(4, 19)
        st["pct"] = min(100, st["pct"] + inc)
        st["speed"] = round(max(3.0, min(60.0, st["speed"] + random.uniform(-4.0, 4.0))), 1)
        bar_len = 24
        filled = int(bar_len * st["pct"] / 100)
        bar = "█" * filled + "░" * (bar_len - filled)
        eta = max(0, int((100 - st["pct"]) / max(1.0, st["speed"] * 0.4)))
        out = [
            L("plain", f"{ts()} [DL  ] [{st['cid']}/12] {bar} {st['pct']:3d}% | {st['speed']} MB/s | ETA 00:{eta:02d}"),
        ]
        if st["pct"] >= 100:
            sha = hex(random.randint(16 ** 12, 16 ** 13))[2:]
            out.append(L("green", f"{ts()} [DL  ] [OK ] {st['pkg']} sha256:{sha[:16]}... verified ({st['size']})"))
            self._dl_state = None
            if random.random() < 0.4:
                out.append(L("dim", f"{ts()} [PIP ] Installing collected packages... Successfully installed"))
        return out

    def _chunk_error(self):
        r = random.random()
        out = []
        if r < 0.35:
            out.extend([
                L("red", f"{ts()} [ERROR] Traceback (most recent call last):"),
                L("dim", f"  File \"{self.fake_cwd}\\api\\parameters.py\", line 142, in save_parameters"),
                L("dim", "    resp = await session.post(url, json=payload, timeout=15)"),
                L("red", "  httpx.ReadTimeout: timed out"),
            ])
        elif r < 0.55:
            out.extend([
                L("red", f"{ts()} [vite] Internal server error: Element is missing end tag. ({random.choice(VUE_FILES)})"),
                L("dim", f"  Plugin: vite:vue | at {random.choice(VUE_FILES)}:{random.randint(80,140)}:{random.randint(3,40)}"),
                L("plain", f"{ts()} [HTTP] POST /api/parameters/save -> 500 Internal Server Error ({round(random.uniform(40,320),1)} ms)"),
            ])
        elif r < 0.75:
            out.append(L("red", f"{ts()} [HTTP] POST /api/model/predict -> 502 Bad Gateway (upstream connect refused, retry {random.randint(1,3)}/3)"))
            out.append(L("yellow", f"{ts()} [WARN] [gateway] circuit breaker half-open for pay_channel (fail_rate={random.randint(12,38)}%)"))
        else:
            out.append(L("dim", f"{ts()} [INFO] [health] POST /api/parameters/validate 200 OK ({round(random.uniform(8,45),1)} ms)"))
            out.append(L("yellow", f"{ts()} [WARN] [validate] param 'boxThresh' out of recommended range (value=0.01)"))
        return out

    def _chunk_vite(self):
        r = random.random()
        f = random.choice(VUE_FILES)
        if r < 0.4:
            return [
                L("cyan", f"{ts()} [vite] hmr update {f}"),
                L("green", f"{ts()} [vite] ✨ optimized dependencies unchanged, page reload skipped"),
            ]
        elif r < 0.65:
            ms = round(random.uniform(40, 180), 1)
            return [
                L("dim", f"{ts()} [vite] [ws:5173] ← hmr:update module={f.split('/')[-1]} (modules={random.randint(2,18)}, {ms}ms)"),
            ]
        elif r < 0.85:
            kbs = round(random.uniform(12, 340), 2)
            return [
                L("plain", f"{ts()} [build] dist/assets/{random.choice(['index','ParametersView','vendor'])}-{hex(random.randint(16**7,16**8))[2:7]}.js   {kbs} kB │ gzip: {round(kbs*0.31,2)} kB"),
            ]
        else:
            return [
                L("cyan", f"{ts()} [vite] hmr update /src/styles/index.css"),
            ]

    def _chunk_pytest(self):
        names = [
            "tests/test_parameters.py::test_save_default",
            "tests/test_order.py::test_create_order",
            "tests/test_auth.py::test_token_expire",
            "tests/test_cache.py::test_ttl_refresh",
            "tests/test_metric.py::test_calc_box_thresh",
        ]
        n = random.randint(1, 4)
        out = []
        for _ in range(n):
            t = random.choice(names)
            out.append(L("green", f"{t} PASSED [{random.randint(10,99)}%]"))
        if random.random() < 0.15:
            out.append(L("dim", f"{ts()} [cov ] TOTAL coverage 86% ({random.randint(2100, 3400)} statements)"))
        return out

    # ---------------- 聊天前后的上下文穿插 ----------------
    def context_pair(self):
        """返回 (pre_lines, post_lines)，只在有真实对话时穿插，平时不刷。"""
        if not self._ctx_enabled():
            return [], []
        t = ts()
        scen = self.scenario
        pre, post = [], []
        if scen == "sql":
            tb = random.choice(SQL_TABLES)
            m = random.choice(SQL_MODULES)
            pre = [L("dim", f"{t} [SQL ] [{m}] SELECT id, module, status, update_time FROM {tb} WHERE status IN (0,1) LIMIT {random.choice([5,10,20])};")]
            post = [L("dim", f"{t} [SQL ] [{m}] OK, 1 rows in set ({round(random.uniform(1.2, 9.5), 2)} ms)")]
        elif scen == "download":
            cid = random.randint(1, 12)
            pre = [L("dim", f"{t} [DL  ] [{cid}/12] fetching chunk #{random.randint(10, 99)} ...")]
            post = [L("dim", f"{t} [DL  ] crc32 verified chunk #{random.randint(10, 99)} ok ({random.randint(8, 42)} ms)")]
        elif scen == "error":
            path = random.choice(["/api/parameters/save", "/api/model/predict", "/api/order/query", "/api/auth/refresh"])
            pre = [L("dim", f"{t} [HTTP] POST {path} from 127.0.0.1 ...")]
            post = [L("dim", f"{t} [HTTP] response status={random.choice([200, 200, 502])} ({round(random.uniform(5, 60), 1)} ms)")]
        elif scen == "vite":
            cid = random.randint(100, 999)
            pre = [L("dim", f"{t} [vite] [ws:5173] connection #{cid} incoming frame ...")]
            post = [L("dim", f"{t} [vite] [ws:5173] connection #{cid} ack sent ({random.randint(1, 8)} ms)")]
        else:
            pre = [L("green", f"tests/test_parameters.py::test_case_{random.randint(1, 40)} PASSED [{random.randint(10, 80)}%]")]
            post = [L("green", f"tests/test_order.py::test_flow_{random.randint(1, 40)} PASSED [{random.randint(10, 95)}%]")]
        return (pre if random.random() < 0.72 else []), (post if random.random() < 0.72 else [])

    def _ctx_enabled(self):
        return getattr(self, "context_lines", True)

    # ---------------- 聊天消息的场景化嵌入（保留昵称前4字，统一普通白字） ----------------
    def format_chat(self, m):
        nick = m.get("sender_name") or m.get("module") or "user"
        text = m["text"]
        ts_ = m.get("time") or ts()
        is_self = m.get("is_self")
        scen = self.scenario

        if scen == "sql":
            rid = random.randint(10000, 99999)
            prefix = f"{ts_} [ROW ] " + ("[me] " if is_self else "")
            return [L("plain", f'{prefix}{{ "id": {rid}, "src": {json_str(nick)}, "remark": {json_str(text)}, "code": 200 }}')]

        if scen == "download":
            pct = min(99, random.randint(35, 96))
            safe = text.replace('"', "'")
            tag = f"{nick}: {safe}" if not is_self else f"me: {safe}"
            return [L("plain", f"{ts_} [DL  ] worker={nick} pct={pct}% | note={tag}")]

        if scen == "error":
            tag = "req_out" if is_self else "upstream"
            body = text.replace('"', "'")
            lv = "INFO" if is_self else "WARN"
            return [L("plain", f'{ts_} [{lv}] [http.middleware] request payload from={tag} who={nick} body="{body}"')]

        if scen == "vite":
            direction = "->" if is_self else "<-"
            return [L("plain", f'{ts_} [vite] [ws:5173] {direction} frame from={nick} data="{text.replace(chr(34), chr(39))}" len={len(text)*3}')]

        lv = "DEBUG" if is_self else "INFO"
        prefix = ">> " if is_self else ""
        return [L("plain", f"{ts_} [{lv}] [{nick}] {prefix}{text}")]


def json_str(s):
    import json
    return json.dumps(s, ensure_ascii=False)
