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

SCENARIOS = ["log", "sql", "download", "error", "vite", "pytest"]

SCENARIO_LABELS = {
    "log": "真实服务日志同模板",
    "sql": "数据库 / Redis 查询",
    "download": "依赖与模型下载",
    "error": "接口报错与异常堆栈",
    "vite": "Vite HMR / WebSocket 帧",
    "pytest": "pytest 单元测试",
}

SCENARIO_CHOICES = {
    "0": "log", "log": "log", "same": "log",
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
    def __init__(self, scenario="log"):
        self.scenario = scenario if scenario in SCENARIOS else "log"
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

    # ---------------- 背景场景片段（每次返回一段连贯日志行） ----------------
    def next_ambient_chunk(self):
        # 兼容 tail / 空闲背景流：全部走真实日志引擎
        return self.log_block()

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

    # ---------------- 真实终端日志引擎（按真实频次加权分配颜色与级别） ----------------
    # 颜色收敛为 5 种：plain(默认白) > dim(灰) > green(成功/200) > yellow(WARN) > red(少量 ERROR)
    LOG_LEVEL_WEIGHTS = [
        ("info", 34),     # 普通业务/框架 INFO -> plain
        ("http", 22),     # HTTP 访问日志 -> plain 为主，少量 green
        ("db", 16),       # SQL / Redis / 连接池 -> dim/plain
        ("debug", 11),    # DEBUG 诊断 -> dim
        ("warn", 9),      # WARN 告警 -> yellow
        ("success", 8),   # 任务完成 / pytest PASSED / 健康检查 -> green
        ("error", 3),     # 偶发报错+短堆栈 -> red 1~2 行 + dim 栈帧
    ]
    _LOG_CHOICES = [k for k, w in LOG_LEVEL_WEIGHTS for _ in range(w)]

    def _log_ts(self, fmt="iso_ms", base_ts=None):
        """单调微递增时间戳；给定 base_ts（如历史消息时间）时围绕它前后小范围浮动，保证时间线咬合。"""
        if base_ts is not None:
            clock = float(base_ts) + random.uniform(0.0, 0.035)
        else:
            now = time.time()
            last = getattr(self, "_log_clock", now - 0.5)
            clock = max(last, now - 1.2) + random.uniform(0.001, 0.16)
            if clock > now + 0.8:
                clock = now - random.uniform(0.01, 0.4)
            self._log_clock = clock
        if fmt == "iso_ms":
            return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock)) + f".{int(clock * 1000) % 1000:03d}"
        if fmt == "comma_ms":
            return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(clock)) + f",{int(clock * 1000) % 1000:03d}"
        if fmt == "hms_ms":
            return time.strftime("%H:%M:%S", time.localtime(clock)) + f".{int(clock * 1000) % 1000:03d}"
        if fmt == "iso_t":
            return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(clock)) + f".{int(clock * 1000) % 1000:03d}+08:00"
        return time.strftime("%H:%M:%S", time.localtime(clock))

    def _trace(self):
        return f"{random.randint(0, 16 ** 12):012x}"

    def log_block(self, base_ts=None):
        """按权重抽取一类真实日志（或一小段连贯上下文），返回 [{"kind","text"}, ...]。
        只产出日志/报错/测试结果，绝不出现源代码；颜色受级别约束。
        """
        kind = random.choice(self._LOG_CHOICES)
        ts = self._log_ts("iso_ms", base_ts=base_ts)
        self._log_base_ts = base_ts
        if kind == "info":
            return self._log_info(ts)
        if kind == "http":
            return self._log_http(base_ts=base_ts)
        if kind == "db":
            return self._log_db(base_ts=base_ts)
        if kind == "debug":
            return self._log_debug(base_ts=base_ts)
        if kind == "warn":
            return self._log_warn(base_ts=base_ts)
        if kind == "success":
            return self._log_success(base_ts=base_ts)
        return self._log_error(base_ts=base_ts)

    def _fmt_t(self, fmt, base_ts=None):
        t = float(base_ts) if base_ts is not None else time.time()
        return time.strftime(fmt, time.localtime(t))

    def _log_info(self, ts):
        tid = self._trace()
        path = random.choice([
            "/api/v1/parameters/query", "/api/v1/orders/detail", "/api/v2/model/infer",
            "/api/v1/user/profile", "/api/internal/config/sync", "/api/v1/report/export",
        ])
        rows = random.randint(3, 240)
        ms = round(random.uniform(1.5, 42.0), 2)
        choice = random.random()
        if choice < 0.34:
            th = random.randint(2, 18)
            out = [
                L("plain", f"{ts}  INFO  [http-nio-8080-exec-{th}] [{tid[:8]}] o.s.w.s.DispatcherServlet - POST {path} 200 ({ms} ms)"),
            ]
            if random.random() < 0.45:
                out.append(L("dim", f"{ts}  DEBUG [http-nio-8080-exec-{th}] [{tid[:8]}] c.d.o.r.ParamMapper - ==> Parameters: tenantId={random.randint(10, 99)}, page=1"))
            return out
        if choice < 0.68:
            return [L("plain", f"{ts} INFO  [order.service:142] [req:{tid[:10]}] loaded page size={rows} from cache={random.choice(['hit', 'miss', 'hit'])}, cost={ms}ms")]
        if choice < 0.85:
            return [
                L("plain", f"{ts} [kafka-consumer-3] poll batch topic=order-events partition={random.randint(0,5)} offset={random.randint(90000, 999999)} records={random.randint(16, 200)} lag={random.randint(0, 40)}"),
            ]
        return [L("plain", f"{ts} INFO  [scheduler-{random.randint(1,8)}] cron job report_metric_sync triggered, misfire_policy=DO_NOTHING shard={random.randint(0, 7)}/{random.randint(8, 16)}")]

    def _log_http(self, base_ts=None):
        ip = f"10.24.{random.randint(1, 60)}.{random.randint(2, 250)}"
        port = random.randint(40000, 63000)
        method = random.choice(["GET", "GET", "GET", "POST", "PUT", "POST"])
        path = random.choice([
            "/api/v1/orders?page=1&size=20", "/healthz", "/api/v1/parameters?scene=default",
            "/metrics", "/api/v2/reports/query", "/api/v1/auth/refresh", "/assets/index-8f3c1a.js",
        ])
        code = random.choices([200, 200, 200, 200, 201, 204, 304, 404], weights=[55, 10, 10, 10, 5, 4, 4, 2])[0]
        if random.random() < 0.55:
            # uvicorn 风格（200 大部分保持 plain，偶尔 green）
            lvl = "green" if code in (200, 201) and random.random() < 0.25 else "plain"
            return [L(lvl, f'INFO:     {ip}:{port} - "{method} {path} HTTP/1.1" {code} {"OK" if code == 200 else ""}'.rstrip())]
        # nginx combined
        dstr = self._fmt_t("%d/%b/%Y:%H:%M:%S %z", base_ts)
        return [L("plain", f'{ip} - - [{dstr}] "{method} {path} HTTP/1.1" {code} {random.randint(0 if code == 204 else 182, 4096)} "-" "python-httpx/0.27.0" rt={round(random.uniform(0.002, 0.06), 3)}')]

    def _log_db(self, base_ts=None):
        tb = random.choice(SQL_TABLES)
        ms = round(random.uniform(0.4, 14.0), 2)
        r = random.random()
        if r < 0.35:
            return [L("dim", f"{self._log_ts('iso_ms', base_ts)} [SQL] SELECT id, module, status, update_time FROM {tb} WHERE status IN (0,1) LIMIT {random.choice([10, 20, 50])} -- {ms}ms rows={random.randint(1, 50)}")]
        if r < 0.62:
            return [L("plain", f"{self._log_ts('iso_ms', base_ts)} [pool] checkout conn=0x{random.randint(4096, 65535):x} active=7/20 idle=13 wait=0.2ms acquire={ms}ms")]
        if r < 0.82:
            return [L("dim", f"{self._log_ts('comma_ms', base_ts)} INFO  [redis.client] HGETALL cache:hot:{tb} hit fields={random.randint(3, 18)} ttl={random.randint(60, 3500)}s")]
        return [L("plain", f"{self._log_ts('iso_t', base_ts)} 0 [Note] InnoDB: buffer pool hit rate {random.randint(980, 999)}/1000 pages_used={random.randint(32, 512)}k")]

    def _log_debug(self, base_ts=None):
        return [L("dim", random.choice([
            f"{self._log_ts('comma_ms', base_ts)} DEBUG [gc] young gc pause {round(random.uniform(2, 19), 1)} ms, heap used {random.randint(38, 62)}% -> {random.randint(21, 34)}%",
            f"{self._log_ts('hms_ms', base_ts)} [netty] channel active remote=/10.20.0.{random.randint(2, 250)}:{random.randint(5000, 30000)} idle_timeout=60s",
            f"{self._log_ts('comma_ms', base_ts)} DEBUG [http.client] connection reused keep-alive to 127.0.0.1:3000 inflight=2 max=20",
            f"{self._log_ts('iso_ms', base_ts)}  DEBUG [config] refresh keys=['boxThresh','scoreWeight','maxRetry'] version=v{random.randint(40, 99)}",
        ]))]

    def _log_warn(self, base_ts=None):
        ms = round(random.uniform(210.0, 1800.0), 1)
        return [L("yellow", random.choice([
            f"{self._log_ts('iso_ms', base_ts)}  WARN  [http-nio-8080-exec-9] c.d.o.service.RiskGuard - slow downstream call url=/api/risk/check cost={ms}ms threshold=200ms",
            f"{self._log_ts('comma_ms', base_ts)} WARNING [upstream] retrying request attempt={random.randint(1, 2)}/3 after status=502 backoff={random.randint(50, 300)}ms",
            f"{self._log_ts('hms_ms', base_ts)} [WARN ] slow query detected Query_time={round(ms / 1000, 3)} Lock_time=0.0001 Rows_examined={random.randint(8000, 96000)}",
            f"{self._log_ts('iso_ms', base_ts)}  WARN  [gateway] circuit breaker half-open for pay_channel (fail_rate={random.randint(12, 28)}%, window=60s)",
        ]))]

    def _log_success(self, base_ts=None):
        if random.random() < 0.5:
            tname = random.choice([
                "tests/test_parameters.py::test_save_default", "tests/test_order.py::test_create_order",
                "tests/test_auth.py::test_token_expire", "tests/test_cache.py::test_ttl_refresh",
            ])
            return [L("green", f"{tname} PASSED [{random.randint(12, 99):2d}%]")]
        return [L("green", f"{self._log_ts('hms_ms', base_ts)} [OK] task settle_batch_{random.randint(1000, 9999)} completed processed={random.randint(80, 640)} failed=0 cost={random.randint(40, 380)}ms")]

    def _log_error(self, base_ts=None):
        """低频报错：1~2 行红字 + 灰色栈帧（绝不整屏爆红）。"""
        tid = self._trace()[:10]
        ts = self._log_ts("iso_ms", base_ts)
        if random.random() < 0.55:
            return [
                L("red", f"{ts} ERROR [http-nio-8080-exec-13] [{tid}] o.a.c.c.DispatcherServlet - Servlet.service() threw exception"),
                L("dim", f"java.net.SocketTimeoutException: Read timed out after 3000ms"),
                L("dim", f"\tat java.base/java.net.SocketInputStream.socketRead0(Native Method)"),
                L("dim", f"\tat com.example.gateway.HttpClient.execute(HttpClient.java:{random.randint(80, 220)})"),
            ]
        return [
            L("red", f"{self._log_ts('comma_ms', base_ts)} ERROR [worker-7] [req:{tid}] task execute failed: RuntimeError: invalid payload schema (key='params' missing)"),
            L("dim", f'    raise ValueError("schema validation failed for field params")'),
            L("red", "RuntimeError: schema validation failed (marked 1 retryable error, backoff 5s)"),
        ]

    # 兼容旧调用名：历史稀释与场景穿插都走同一个真实日志引擎
    def code_filler(self, min_lines=1, max_lines=4, base_ts=None, prev_ts=None):
        want = random.randint(min_lines, max(1, max_lines))
        blocks = []
        total = 0
        n_target = max(1, (want + 1) // 2)
        # 若给定上一条消息时间 prev_ts，则日志时间在上一条与当前消息之间平滑递进（单调不减）
        if prev_ts is not None and base_ts is not None and base_ts > prev_ts:
            span = min(float(base_ts) - float(prev_ts), 90.0)
            t0 = max(float(prev_ts), float(base_ts) - span)
            t1 = float(base_ts)
        else:
            t0 = t1 = base_ts
        for k in range(n_target):
            if t0 is not None and t1 is not None and t1 > t0:
                frac = min(1.0, (k + random.uniform(0.1, 0.7)) / max(1, n_target))
                bt = t0 + (t1 - t0) * frac
            else:
                bt = base_ts
            b = self.log_block(base_ts=bt)
            blocks.append(b)
            total += len(b)
        while total < want:
            b = self.log_block(base_ts=base_ts)
            blocks.append(b)
            total += len(b)
        return [ln for blk in blocks for ln in blk]

    # ---------------- 聊天前后的上下文穿插 ----------------
    def context_pair(self, base_ts=None):
        """返回 (pre_lines, post_lines)，只在有真实对话时穿插，平时不刷。"""
        if not self._ctx_enabled():
            return [], []
        pre = self.code_filler(1, 2, base_ts=base_ts) if random.random() < 0.88 else []
        post = self.code_filler(1, 1, base_ts=base_ts) if random.random() < 0.6 else []
        if not pre and not post:
            pre = self.log_block(base_ts=base_ts)
        return pre, post

    def _ctx_enabled(self):
        return getattr(self, "context_lines", True)

    # ---------------- 聊天消息的场景化嵌入（保留昵称前4字，统一普通白字） ----------------
    def format_chat(self, m):
        nick = m.get("sender_name") or m.get("module") or "user"
        text = m["text"]
        ts_ = m.get("time") or ts()
        is_self = m.get("is_self")
        scen = self.scenario

        if scen == "log":
            epoch = m.get("ts_epoch") or time.time()
            tms = time.strftime("%H:%M:%S", time.localtime(epoch)) + f".{int(float(epoch) * 1000) % 1000:03d}"
            body = text.replace('"', "'")
            r = random.random()
            if r < 0.5:
                th = random.randint(2, 18)
                tid = self._trace()[:8]
                return [L("plain", f'{tms}  INFO  [http-nio-8080-exec-{th}] [{tid}] c.d.o.service.MsgHandler - remark="{body}" from="{nick}"')]
            if r < 0.8:
                tid = self._trace()[:10]
                return [L("plain", f'{tms} INFO  [order.service:142] [req:{tid}] user="{nick}" payload="{body}"')]
            return [L("plain", f'{tms} [msg-worker-{random.randint(1, 6)}] consume topic=chat_events sender="{nick}" note="{body}" ok')]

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
