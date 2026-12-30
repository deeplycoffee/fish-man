# fish-man · 摸鱼终端 🐟

> 把 QQ 聊天伪装成 **SQL 查询 / 下载进度 / 报错堆栈 / Vite WebSocket 帧 / pytest 测试** 数据流 —— 没有头像、没有气泡、没有群名，群友昵称保留前 4 个字、统一普通白字，聊天只在有消息进出时前后穿插假数据，平时屏幕保持静止。

**English TL;DR:** `fish-man` disguises QQ chat as realistic developer data streams (SQL rows, dependency downloads, stack traces, Vite HMR WebSocket frames, pytest). Chat lines appear in plain white with 4-char nicknames, interleaved with brief context lines **only when messages arrive** (no idle spam). Includes login & contact-directory sync (groups + friends), a searchable session manager, native **VS Code terminal TUI**, fake-terminal **boss key**, and hex blind-typing. Powered by NapCat (OneBot 11), pure Python stdlib — **zero pip dependencies**.

## 🖼️ 界面预览

**1. SQL 查询场景（4 字昵称白字 + 前后穿插 SQL 上下文，无消息时静止）**

![SQL 查询场景](docs/screenshot-sql.png)

**2. 会话与登录管理面板（登录/扫码、同步群聊与私聊列表、搜索切换）**

![会话与登录管理](docs/screenshot-manager.png)

**3. 依赖下载场景（聊天嵌入下载任务 `note` 字段，穿插在分块校验日志之间）**

![下载场景](docs/screenshot-download.png)

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.8%2B%20stdlib%20only-brightgreen.svg)
![VS Code](https://img.shields.io/badge/VS%20Code-integrated%20terminal%20TUI-blueviolet.svg)

---


## ✨ 两种运行方式（推荐 TUI）

### 方式 1：直接跑在 VS Code 下方的「终端」面板（最像真终端）

1. 启动 NapCatQQ（见下方配置），也可以先不接 QQ 直接试玩。
2. 在 VS Code 底部「终端」面板右上角点 **`+` 新建一个终端**（不会打断你正在跑的 `npm run dev`）。
3. 运行：
   ```bash
   python "C:\code\work\龙舌兰日落\fish-man\tui.py"
   ```
   （或者在项目目录双击 `start-tui.bat`）
4. 程序启动后自动使用你当前终端的路径作为提示符（例如 `PS C:\code\work\DCR\frontend>`），若后端 `server.py` 没启动会自动用无窗口方式静默拉起。退出按 `Ctrl+C`，退出后终端留一屏干净的 `48 passed` 摘要。

特点：
- **真终端字符渲染**：没有 HTML 网页感，中文输入法整段上屏正常支持，支持 ←/→ 移动光标、Home/End 编辑长消息。
- **行宽截断 + ANSI 滚动区**：日志只在上方滚动区滚动，底部输入行固定不动。

### 方式 2：网页 / VS Code 内嵌标签页

- 双击 `start-moyu.bat` 启动后端，浏览器访问 `http://127.0.0.1:8765`。
- 或运行 `install-vscode.bat` 安装免打包扩展，`Ctrl+Shift+P` → `Run pytest tests (Verbose)` 在编辑器标签页里打开（标签名 `test_order.py — pytest`）。

## 🎭 五种数据交互场景（让聊天成为数据本身）

用 `/scene [名字]` 或 `F9` 切换场景。不只是背景假日志不同，**聊天消息的伪装载体也会跟着变**：

| 场景指令 | 背景剧本（连贯小剧场） | 聊天消息伪装成 |
|---|---|---|
| `/scene sql` | SQL 查询语句、连接池检出、慢查询告警、结果集行 | 查询结果里的 JSON 记录：`{ "id": 65213, "src": "sql_builder", "remark": "聊天内容", "code": 200 }` |
| `/scene download` | pip/wheel/模型权重持续下载（进度条、速度、ETA 逐行推进、sha256 校验） | 并发下载任务的进度注释：`worker=order_core  pct=65% \| note=...` |
| `/scene error` | Python Traceback 堆栈、Vite Vue 模板报错、502/500 网关错误、限流告警 | 异常中间件打印的请求体参数：`body="..."` |
| `/scene vite` | Vite HMR 热更新（贴合 Vue/TS 项目）、资源打包体积清单 | WebSocket 自定义数据帧：`[ws:5173] ← custom frame from=... data="..."` |
| `/scene pytest` | 测试用例通过、覆盖率报告 | `[INFO] [昵称前4字] 聊天内容` |

> 发言人显示**群名片/昵称的前 4 个字**（如 `产品经理`），所有聊天正文统一使用普通白字（无颜色），靠名字区分不同群友。想关掉穿插上下文可在 `config.json` 设 `context_lines: false`。
> 图片、表情、语音、卡片一律只显示 `[图片]` 等文本占位（网页版 CSP 禁掉 `img-src`），想看图用 `/img` 把链接复制到剪贴板。


## 🆕 v0.3 更新：按需穿插上下文 + 登录与会话管理

- **屏幕不再自动乱跳**：默认关闭空闲背景流，只有**有真实消息进出时**，才在对话前后穿插 1~2 行贴合当前场景的假数据（如 SQL 语句 + 查询耗时），将对话穿插在数据流中间。想手动开背景流可用 `/auto` 开关。
- **保留群友昵称（限前 4 个字）**：发言人显示群名片/昵称的前 4 个字符（如 `产品经理`），统一普通白字。
- **登录与会话管理**：
  - `/login`：检查 NapCat 登录状态，自动拉取并缓存你的**全部群聊列表**和**好友列表**；未登录时输 `/webui` 在浏览器打开 NapCat 扫码登录页（默认 `http://127.0.0.1:6099`）。
  - **TUI 全屏会话管理器**：按 **`Tab`** 或输入 **`/ls`** 打开 —— 直接打字过滤群名/好友昵称，↑↓ 移动、回车进入、`Ctrl+R` 同步通讯录、`Esc`/`Tab` 关闭。未读消息数实时显示在列表里。
  - **网页版管理抽屉**：按 `F9` 或 `/win` 打开右侧管理面板，支持「当前窗口 / 群聊 / 私聊」三个页签、搜索、点选添加、移除会话和未读角标。面板打开时 `Esc` 优先关闭面板。
  - **按群名关键词发送**：无需记群号，输入 `/g 摸鱼 今晚去哪` 即可自动匹配群名含“摸鱼”的群并发送（`/p 老王 ...` 同理）。已添加的会话自动持久化到 `config.json`。

## 🛡️ 老板键与快捷键速查

仓库里附带了一份**可以直接贴进 VS Code 代码顶部的 `//` 注释版速查表**：[`docs/boss-keys-comment.txt`](docs/boss-keys-comment.txt)（也可以复制到 `.vue` / `.ts` 文件顶部当普通开发注释）。

### 终端 TUI 版（`tui.py`）

| 按键 / 指令 | 效果 |
|---|---|
| `Esc` | **老板警戒态**：清掉聊天，显示 pytest 报错栈 + 假终端。敲 `dir`/`ls`、`git status`、`git log`、`pytest`、`cls` 等只回**假命令输出**（中文瞎敲也只回“不是内部或外部命令”），绝不发 QQ。再按 Esc 不会退出！ |
| 输入 `moyu` 回车 / `Ctrl+\` | 解除警戒态（暗号在 `config.json` 可改，不回显；`Ctrl+\` 为备用硬解除） |
| `Ctrl+\`（平时） | 一键清屏阅后即焚（同步清后端内存消息） |
| `F7` / `/blind` | **盲打模式**：输入内容在屏幕上显示为十六进制数据块（`e4 bb 8a...`），原文绝不上屏 |
| `F4` / `/clear` | 清屏并清后端缓存 |
| `F8` / `/tail` | 只读高速假日志流（隐藏输入行；在 VS Code 里 `F8` 可能被“下一个问题”拦截，此时用 `/tail`） |
| `F9` / `/scene` | 切换下一个场景，或 `/scene sql` 指定场景 |
| `F2` / `F3`（或 `/next` `/prev`） | 切换下一个 / 上一个会话（屏幕只显示假测试文件路径） |
| `/g 群号 [消息]` / `/p QQ号 [消息]` | 切换群/私聊并可选直接发送 |
| `/u 序号` | 切到指定序号会话 |
| `/back [条数]` | 找回当前会话最近 N 条（默认 15） |
| `/demo` | 本地模拟群友对话（不用连 QQ 试玩所有功能） |
| `Ctrl+C` | 退出 TUI，终端留下一屏干净的 `48 passed` |

### 网页 / 扩展面板版（`index.html`）

- `Esc` 老板警戒态（暗号 `moyu` 或 `Ctrl+Alt+M` 解除，警戒态输入框支持假命令）。
- `F8` 只读假日志流；`Alt+B` **毛玻璃模糊盲打**（中文输入法候选框照常弹出）。
- `Alt+C` 阅后即焚；`Alt+H` 隐藏输入行；`F2` / `Shift+F2` 切会话。
- 指令 `/scene`、`/g`、`/p`、`/u`、`/back`、`/img`、`/demo`、`/clear` 与 TUI 通用。

## 🚀 可靠登录 QQ（已预装环境 / 从源码部署）

> 注意：**NapCat 上游仓库（`NapNeko/NapCatQQ`）已清空 GitHub Releases 和主分支源码**，官方旧一键安装器（`NapCatInstaller.exe`）内部硬编码去上游下载 `NapCat.Shell.zip`，现在会因 404 失败。
> 本工具采用**社区归档发行版 + 纯 Node 自包含模式**运行，无需注入、无需管理员权限，也不影响你电脑上正在使用的官方 QQ。

### 方式 A：本机已预装的环境（`C://NapCat`）
本机已在 `C://NapCat//NodeShell` 部署好 NapCat v4.18.42（来自社区归档仓库 [XingYunStar/NapCatQQ](https://github.com/XingYunStar/NapCatQQ) `v4.18.42` 的 `NapCat.Shell.Windows.Node.zip` 自包含包），并已预写好网络配置：
- HTTP 服务端：`127.0.0.1:3000`（供本工具发消息）
- HTTP 客户端上报：`http://127.0.0.1:8765/onebot`（登录后消息自动推给本工具，**无需手动去 WebUI 点设置**）

启动与登录方式（任选其一）：
0. **免扫码自动登录（已记住上次账号时自动生效）**：任何方式登录成功后，工具会自动记录你的 QQ 号（保存在本地 `login_state.json`）并写入 NapCat 的 `autoLoginAccount`。之后**启动后端、启动 `tui.py`、或输入 `/qr`** 都会先调用 NapCat 原生 `SetQuickLogin` **免扫码恢复登录并自动同步群/好友**，直到 QQ 登录凭证本身过期才需要重新扫码。想换账号时用 `/qr force` 强制出码。
1. **在 fish-man 里直接扫码（推荐）**：
   - 终端 TUI 输入 **`/qr`**：直接在**当前终端窗口内用字符画出黑白二维码**（纯标准库解码 PNG 并绘制半块字符，不弹浏览器也不弹看图软件）。按 `R` 手动换新码，`Esc` 退出；二维码临期前会自动换新，手机扫码确认后**自动检测登录并同步群/好友列表**，随后自动切回聊天界面。
   - 网页版按 **`F9`**（或 `/win`）打开管理抽屉 → 点 **`显示扫码登录二维码`**：二维码直接嵌在面板里，**扫码成功后自动检测登录并同步群聊/好友列表**。
2. **WebUI 方式**：输入 **`/webui`**——工具会自动读取 `webui.json` 里的真实 token，拼出 `http://127.0.0.1:6099/webui?token=<token>` 完整地址在浏览器打开（不会打开无 token 的死地址），在「QQ 登录」页扫码。
3. **手动启动**：双击 `C://NapCat//start-napcat.bat`。该进程使用独立内存与 QQ 运行时，关闭它自己的控制台窗口即可停止。

### 方式 B：换机器从零部署（纯 Node 自包含）
1. 从 [XingYunStar/NapCatQQ](https://github.com/XingYunStar/NapCatQQ/releases/tag/v4.18.42) 下载 **`NapCat.Shell.Windows.Node.zip`**（118 MB，自带 `node.exe`、`wrapper.node`、`QQNT.dll` 和 `napcat` 运行时）。
2. 完整解压到一个**纯英文无空格路径**（如 `C://NapCat//NodeShell`）。
3. 预写网络配置：在 `<解压目录>\napcat\config\` 下放好 `onebot11.json`（参考 `config/onebot11.example.json`），将 HTTP 服务端设为 `127.0.0.1:3000`、HTTP 客户端 URL 设为 `http://127.0.0.1:8765/onebot`。
4. 用自带 Node 直接运行（免管理员）：
   ```bat
   cd /d C://NapCat//NodeShell
   node.exe index.js
   ```
5. 在本项目的 `config.json` 中把 `napcat_dir` 指向 `<解压目录>\napcat`、`napcat_bat` 指向启动脚本即可。所有本地 HTTP 请求已内置 `ProxyHandler({})` 直连回环地址，不受系统代理影响。

## 🏗️ 架构与隐私设计

```
QQ 群 / 好友 <--> NapCatQQ (OneBot 11)
                      │ HTTP 客户端上报 POST -> http://127.0.0.1:8765/onebot
                      │ HTTP 服务端 <--- POST /send_group_msg 等
                      ▼
        server.py（本地 127.0.0.1:8765，双通道队列）
                      ├── ambient 通道：ScenarioEngine 连贯场景流
                      └── messages 通道：真实聊天（按当前场景即时渲染为数据行）
                      ▼
        tui.py（VS Code 终端）  /  index.html（网页或 VS Code 扩展 Webview）
```

- **真实号码与昵称不出后端**：网页前端只能拿到会话序号 `session_index` 和渲染好的日志行，看不到群号、QQ 号或真实昵称。
- **防本地 CSRF**：所有 `/api/*` POST 要求自定义请求头 `X-Moyu-Client: 1` 且拒绝跨域预检，浏览器里其他网站无法偷偷调用本机接口发消息。
- **网页标题不闪消息**：`<title>` 固定，绝不带未读数或群名。

## ⚠️ 免责声明

本项目仅供学习交流与工具研究使用，使用非官方协议端可能导致账号风控，请谨慎使用小号。合理安排工作与休息。

## License

MIT

## 🆕 实时收消息与自动历史加载

- 后端完整支持解析 Node HTTP 客户端的 `Transfer-Encoding: chunked` 请求体，NapCat `httpClients` 实时推送不再被丢弃。
- 打开/切换任何群聊或私聊会话（`Tab` 回车、`F2/F3`、`/g`、`/p`、`/u`）都会**自动拉取最近 15 条历史消息**穿插显示在当前数据场景中；输入 `/history [条数]` 可手动重新拉取（最多 50 条）。历史消息不回写进实时队列，避免重复滚动。
