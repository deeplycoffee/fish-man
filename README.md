# fish-man · 摸鱼终端 🐟

> 伪装成 **pytest 测试日志** 的 QQ 聊天工具 —— 没有头像、没有气泡、没有群名、没有彩色昵称，聊天内容直接混在测试输出里。

**English TL;DR:** `fish-man` is a discreet QQ client disguised as a live `pytest` / Python service log stream. No avatars, no bubbles, no group names — nicknames are mapped to fake module names and all chat lines blend into fake test results. Features a realistic fake-PowerShell **boss key**, blur-typing mode, read-only log stream mode, and native **VS Code embedded tab** support. Powered by NapCat (OneBot 11) and pure Python stdlib (zero pip dependencies).

![界面截图](docs/screenshot.png)

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.8%2B%20stdlib%20only-brightgreen.svg)
![VS Code](https://img.shields.io/badge/VS%20Code-embedded%20webview-blueviolet.svg)

---

## ✨ 为什么做它

普通的「QQ 迷你窗」或「VS Code 聊天插件」只是把聊天框**挪了个位置**，但头像、气泡、左右排版和群昵称仍然一眼就能看出是聊天软件。

`fish-man` 的思路是把**聊天界面本身消灭掉**：

- **零聊天元素**：无头像、无圆角气泡、无左右分边、无群名标题、无红点角标。
- **昵称变模块名**：发言人昵称不会出现在屏幕上，自动按 QQ 号映射成固定模块名（如 `auth_service`、`redis_cache`），同一群友永远对应同一个模块名，上下文依然看得懂。
- **假行掺假混淆**：除了真实聊天，后台每隔几秒自动滚入 `PASSED` 测试行和 SQL/缓存/HTTP 服务日志，聊天行自然淹没在日志流里。
- **富媒体降级**：图片/表情/语音/卡片默认只显示 `[图片]`、`[表情]`、`[语音]` 文本（前端 CSP 直接禁掉 `img-src`），想看图片输入 `/img` 只把原图链接复制到剪贴板，界面绝不渲染缩略图。
- **真实号码不出后端**：群号、QQ 号、真实昵称只在 Python 后端内存里处理，网页前端只拿到会话序号和代号。

## 🛡️ 老板键全家桶

| 按键 / 指令 | 效果 |
|---|---|
| `Esc` | **主老板键（警戒模式）**：瞬间清掉所有聊天文字，屏幕替换为逼真的 pytest `AssertionError` 报错栈 + 假 PowerShell。此时输入框变成**纯假终端**：你敲 `dir`、`git status`、`pytest`、`git log` 等命令都回模拟结果，乱敲中文也会回 `'xxx' 不是内部或外部命令...`，**绝对不会误发到 QQ**！ |
| 警戒态下输入暗号 + 回车 | **解除警戒**（默认暗号 `moyu`，可在 `config.json` 自定义）。暗号不会在屏幕回显，只会变成一条正常的 `pytest -q` 输出。**警戒态下再按 Esc 不会退出**，杜绝老板面前手滑恢复聊天！（备用强制解除：`Ctrl+Alt+M`） |
| `F8` | **只读日志流模式**：连底部输入框一起隐藏，变成高速滚动的 `kubectl logs -f` 式测试日志流。再按 `F8` 恢复，`Esc` 进警戒态。 |
| `Alt+B` | **毛玻璃盲打模式**：输入框里的文字实时模糊处理，但中文输入法候选框照常弹出，回车照常发送。背后站着人盯着屏幕也看不清你打的字。 |
| `Alt+C` / `/clear` | **阅后即焚清屏**：清空屏幕，并同时清空后端内存中的消息缓存。 |
| `F2` / `Shift+F2` | 切换下一个 / 上一个会话（屏幕只显示对应的假测试文件路径，如 `tests/test_order_flow.py`）。 |
| `Alt+H` | 只隐藏 / 显示底部输入行。 |
| `/g 群号 [消息]` / `/p QQ号 [消息]` | 隐蔽切换到指定群 / 私聊（可顺手把消息直接发出去），号码不会在聊天区留下记录。 |
| `/back [条数]` | 清屏后想找回上下文？拉取当前会话最近 N 条（默认 15 条）显示。 |
| `/img` | 将最近收到的图片 URL 复制到剪贴板（界面保持零图片元素）。 |
| `/demo` | **本地演示模式**：不用连 QQ 就能体验模拟群友发言和回复，用来提前试手老板键和盲打。 |

网页标签页 `<title>` 和 favicon 固定为终端测试样式，**绝不闪烁未读消息提示**。

## 🚀 快速开始

### 1. 环境准备
- Windows + Python 3.8 及以上（**只用标准库，无需 `pip install` 任何东西**）。
- [NapCatQQ](https://github.com/NapNeko/NapCatQQ)（OneBot 11 实现，负责登录 QQ）。

### 2. 配置 NapCat（让消息收发通起来）
打开 NapCat WebUI → **网络配置**，新建两项并启用：

1. **HTTP 服务端**（供本工具发消息）：
   - Host：`127.0.0.1`
   - 端口：`3000`
   - Token：可留空；如果设置了 Token，请在 `config.json` 的 `onebot_access_token` 填相同值。
2. **HTTP 客户端**（把收到的 QQ 消息推给本工具）：
   - URL：`http://127.0.0.1:8765/onebot`
   - 消息格式：`array`（推荐；字符串格式也兼容）
   - 保存并启用。

> 查自己的群号 / 好友 QQ 号（NapCat 保持运行）：
> ```bash
> python server.py --groups    # 列出群号 + 群名
> python server.py --friends   # 列出好友 QQ 号 + 昵称
> ```

### 3. 启动后端
- 双击 `start-moyu.bat`；或者
- 命令行运行 `python server.py`

后端默认监听 `http://127.0.0.1:8765`，控制台只打印启动横幅，**绝不打印聊天内容**。

### 4. 在 VS Code 里打开（三种方式任选）

**方式 A：内嵌编辑器标签页（推荐，看起来就是跑测试）**

本仓库附带免编译打包的 VS Code 扩展：
1. 双击运行 `install-vscode.bat`（会把扩展复制到 `%USERPROFILE%\.vscode\extensions\pytest-task-runner-0.1.0\` 并自动写入后端路径）。
2. 在 VS Code 按 `Ctrl+Shift+P` → 输入 `Developer: Reload Window`（开发者: 重新加载窗口）回车。
3. 按 `Ctrl+Shift+P` → 输入 **`Run pytest tests (Verbose)`**（或 `Python: Run Current File Tests`）回车。
4. 聊天终端会作为标签名为 `test_order.py — pytest` 的编辑器标签页打开。**即使后端没启动，扩展也会自动拉起隐藏后端进程**。

**方式 B：VS Code 内置 Simple Browser（零扩展）**
1. 先启动后端（方式见上）。
2. `Ctrl+Shift+P` → `Simple Browser: Show` → 输入 `http://127.0.0.1:8765`。

**方式 C：普通浏览器**
直接打开 `http://127.0.0.1:8765`。

## ⚙️ 配置说明（config.json）

| 字段 | 说明 |
|---|---|
| `listen_host` / `listen_port` | 本地服务监听地址与端口（默认 `127.0.0.1:8765`） |
| `onebot_http_url` | NapCat 的 HTTP 服务端地址（默认 `http://127.0.0.1:3000`） |
| `onebot_access_token` | NapCat HTTP 服务端 Token（未设则留空） |
| `fake_cwd` | 终端提示符与假命令里显示的假工作目录 |
| `page_title` | 浏览器 / 网页标签标题 |
| `boss_unlock_code` | Esc 警戒模式的解除暗号（默认 `moyu`） |
| `fake_log_enabled` / `fake_log_min_sec` / `fake_log_max_sec` | 假日志掺假开关与随机间隔（秒） |
| `show_self_sent` | 是否显示自己刚发出的消息（以 `>>` 前缀区分） |
| `module_aliases` | 自定义「QQ号 → 模块名」映射，例如 `{"123456": "lisi_backend"}` |
| `sessions` | 预置常用会话数组，如 `[{"type":"group","id":123456}]`，启动后自动定位到第一个 |

## 🏗️ 工作原理

```
手机/电脑 QQ 消息
       │
   NapCatQQ (OneBot 11)
       │  ┌─ HTTP 客户端上报 POST ──> http://127.0.0.1:8765/onebot
       │  │                          （server.py 提取纯文本、昵称转模块名）
       │  └─ HTTP 服务端 <─── POST /api/send ── 本地网页前端 (index.html)
       ▼
  QQ 群 / 私聊
```

- `server.py`：基于 `http.server.ThreadingHTTPServer` 的本地桥接服务，内存环形队列缓存最近 400 条消息。发消息只通过 `urllib.request` 调 NapCat HTTP 接口。
- 安全细节：所有 `/api/*` POST 请求校验自定义请求头 `X-Moyu-Client: 1` 并拒绝 `OPTIONS` 跨域预检，防止你浏览器里打开的其他网页偷偷向你本机的桥接口发请求（防本地 CSRF 误发消息）。

## ⚠️ 免责声明

- 本项目仅供学习交流和个人效率工具研究使用。使用 NapCat 等非官方协议端登录 QQ **存在异地登录验证、风控甚至限制账号的风险**，强烈建议使用小号，并自行承担账号相关风险。
- 请合理安排工作与休息时间，因摸鱼导致的任何后果由使用者自行承担 🐟。

## License

MIT
