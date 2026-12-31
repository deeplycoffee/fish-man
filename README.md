# fish-man · 摸鱼终端

> 把 QQ 群聊与私聊伪装成 **真实服务器日志流** 的终端工具（对接 NapCat OneBot 11，纯 Python 标准库零依赖）。
> 没有头像、没有气泡：群友昵称取前 4 个字、聊天正文一律普通白字，默认 `/scene log` 让聊天行与周围日志使用**完全一致的日志模板**（时间戳、线程/logger 风格统一），中间穿插按真实频次加权的服务器日志（白/灰 80%+、绿约 9%、黄约 7%、红仅约 3%），历史消息也在原时间线上被日志稀释。

**核心特性**：
- **像日志不像聊天**：实时消息前后穿插真实格式日志；支持 `/` 输入实时补全菜单、长消息自动折行、`/scene` 多载体切换。
- **Tab 会话管理器**：`[置顶]` + QQ 最近活跃排序（`/get_recent_contact` 校准并显示活跃时间）、`[未读N]` 与 `[有人@你]` 黄色徽标及预览、打字筛选；`Ctrl+R` 一键同步群/好友。
- **本地 SQLite 历史存档**：收发消息自动落盘合并远端缓存；**群友撤回原话保留并标「已撤回」**；支持 `/search` 全文搜索、自动清理与 WAL 收缩。
- **被 @ 提醒与表情**：被 `@` 时上方多出黄色 `WARN` 日志提醒；直接发 Unicode emoji，支持 `/face` 发 244 种 QQ 原生小黄脸、收表情自动映射 emoji。
- **登录与老板键**：`/qr` 多账号选择面板免扫码切换（各自独立会话与历史存档）+ 终端内扫码（`/qr scan`）；`Esc` 一秒切到假 pytest 报错 + 假 CMD 警戒终端；支持保护群二次确认、`/recall` 撤回、`/status` 健康自检；NapCat 单实例防弹窗；断线自愈（后端被外部杀掉自动拉起并重同步序号、NapCat 掉线自动免扫码恢复、发送异步不卡键盘且失败退回原文）。

**English TL;DR:** `fish-man` disguises QQ group/direct chats (via NapCat OneBot 11) as realistic server terminal logs inside VS Code's integrated terminal. Chat bodies stay plain white (4-char nicknames) in the exact same log template as surrounding weighted logs (mostly plain/gray INFO & HTTP access logs, sparse yellow WARN, very rare red ERROR). Features a **Tab session picker** (pinning, activity-order sorting with timestamps, unread and @me badges), **SQLite local archive** (recalled messages keep their original text marked as recalled, full-text `/search`), **terminal-embedded QR login** with auto quick-login recovery, `/` command autocomplete, emoji & native QQ stickers, and a fake-CMD **boss key**. Pure Python stdlib, **zero pip dependencies**.

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.9%2B%20stdlib%20only-brightgreen.svg)
![VS Code](https://img.shields.io/badge/VS%20Code-integrated%20terminal%20TUI-blueviolet.svg)

- **详细操作手册与排障**：[`docs/USAGE.md`](docs/USAGE.md)
- **可直接贴进 VS Code 代码顶部的老板键速查注释**：[`docs/boss-keys-comment.txt`](docs/boss-keys-comment.txt)

---

## 🖼️ 界面预览

### 实机运行截图

**1. 实机运行（VS Code 集成终端内直接运行 `tui.py`：上方是项目代码，下方日志流里自然夹着白字消息、`@我` 提醒与撤回留档标记）**

![VS Code 实机运行效果](docs/screenshot-real-vscode.png)

**2. 实机双向聊天（群友发言按昵称前四字白字嵌入日志、自己发言 `from="我"`，混在 HTTP / Redis / 定时任务日志之间）**

![实机双向聊天效果](docs/screenshot-real-chat.png)

### VS Code 实机风格功能预览（真实程序 ANSI 渲染 + 合成演示数据）

**3. 按下 `Tab` 会话管理器（`[置顶]` 在前、其余按最近活跃排序并带时间；`[有人@你]`、`[未读N]` 黄色高亮显示预览）**

![Tab 会话管理器预览](docs/screenshot-picker.png)

**4. 首次登录扫码（`/qr` 直接在终端内画二维码，不弹浏览器；扫码确认后自动登录并记忆账号；图中二维码为合成演示矩阵，非真实凭证）**

![首次登录终端扫码预览](docs/screenshot-login.png)

### 场景与功能示意图

**5. 默认 `/scene log` 同模板日志流示意（聊天行与周围日志同格式，按频次加权 5 色，聊天正文纯白）**

![日志流场景](docs/screenshot-sql.png)

**6. Tab 会话管理器示意图**

![会话与登录管理](docs/screenshot-manager.png)

**7. 本地历史存档搜索 + emoji 速查 + `/status` 健康自检示意**

![历史搜索与自检](docs/screenshot-download.png)

---

## 🚀 快速开始（推荐：直接在 VS Code 下方终端运行）

### 0. 全新电脑首次准备 NapCat（已装过 NapCat 可跳过）

环境要求：**Windows 10/11 + Python 3.9 及以上**（纯标准库，无需 `pip install` 任何东西）。

如果这台电脑还没有 NapCat，直接运行一键部署脚本（也可以在项目目录双击 `start-tui.bat` 前先跑一次它）：

```bash
python setup_napcat.py
# 或者在运行 TUI 时加参数触发：python tui.py --setup-napcat
```

- 自动下载社区归档的自包含包 `NapCat.Shell.Windows.Node.zip`（自带 `node.exe`，无需安装 Node.js，也不注入你的官方 QQ）。
- 默认解压到项目内便携目录 `./NapCat/NodeShell`（已加入 `.gitignore`），想装到别的盘用 `python setup_napcat.py --dir D:\Tools\NapCat`。
- 自动写好禁用多进程的 `.env` 和 OneBot 11 网络配置，**不用再手动改 JSON**。已经装了 Node.js 想下 34MB 小体积精简包可加 `--lite`。
- 如果这台机器**已经在别的目录装好了 NapCat**：直接跳过这步，后端会自动搜索识别（见下文「跨机器自动识别」）。

### 1. 启动 TUI

在 VS Code 底部「终端」面板点 **`+` 新建一个终端**（不影响你正在跑的 `npm run dev` / `pytest`），进入项目目录执行：

```bash
python tui.py
```

（本机预装路径下也可以直接运行：`python "C:\code\work\龙舌兰日落\fish-man\tui.py"`。）

- **后端版本自检（自动换新版）**：后端 `server.py` 没启动时自动以无窗口独立进程拉起；若 8765 上已经在跑一个**代码版本不一致的旧后端**，TUI 会根据 `build_id` 指纹通过 `/api/shutdown` 自动停掉旧进程并拉起最新代码，再也不用手动查进程。
- 想手动强制重启后端：**`python tui.py --restart`**。
- NapCat 未启动时会自动拉起，并关闭了 NapCat 多进程模式（单进程运行，**不会弹出额外空终端窗口**）。
- 按 `Ctrl+C` 退出 TUI，终端留下一屏干净的 `48 passed` 测试摘要。

### 2. 登录 QQ（多账号选择 + 免扫码切换）

- **已经登录过的 QQ**：启动后会自动尝试免扫码恢复默认/最近账号（NapCat `SetQuickLogin`），直到登录凭证过期，无需重新扫码。
- **`/qr` 账号选择面板（v0.6.0）**：输入 **`/qr`** 回车不再直接弹二维码，而是打开**多账号选择面板**，合并展示本地已保存的账号与 QQ 实时免扫码列表（`GetQuickLoginListNew`）：
  - 标有 **`[免扫码可用]`** 的账号，选中后按 **`Enter`**（或直接按数字 **`1~9`** 一键选登）即可**免扫码登录/切换，无需扫码**；
  - 若当前已登录别的 QQ，工具会先检查目标号是否具备免扫码凭证（没有则不踢当前号、直接提示），再**无窗口重启 NapCat（带 `-q 目标QQ`）**自动完成切换；
  - 面板按键：`↑↓` 选择，`Enter` / 数字 `1-9` 免扫码登录，`S`（或 `N`）进入二维码扫码新账号/失效账号，`D` 把选中账号设为默认自动登录，`R` 刷新列表，`Esc` 返回聊天；
  - 直接指令：`/qr scan`（同 `/qr force`）直接进终端二维码页；`/qr list` 在聊天流里打印账号清单；`/qr 2`（序号）或 `/qr 123456789`（QQ 号）直接后台免扫码切换；`/account`（或 `/acc`）同 `/qr`。
  - 扫码页按 `A` 也可随时切回账号选择面板。
- **在线状态下扫码换新号（v0.6.1 修复）**：NapCat 在已有 QQ 在线时会拒绝刷新二维码（`QQ Is Logined`）。现在按 `S` 或 `/qr scan` 时，若检测到当前有 QQ 在线，工具会自动保存会话、临时清空 `webui.json` 的自动登录目标并无窗口重启 NapCat 到**未登录态**，再主动刷新并渲染新二维码（全程约 7~12 秒）：
  - **扫码独占保护**：扫码期间后端进入独占态（自动暂停一切后台免扫码恢复，禁止后台改写 `autoLoginAccount`），杜绝“二维码刚出来就被自动登录旧号顶掉”的竞争问题；
  - **取消自动恢复原账号**：中途按 `Esc`（或按 `A` 回账号面板）取消扫码，后台会自动免扫码恢复刚才在线的那个账号；扫码成功后自动记入多账号免扫码列表并关闭独占；
  - **小终端防截断提示**：若 VS Code 底部终端面板高度不足以完整显示二维码矩阵，会直接红字提示拉高终端面板后按 `R` 重绘，避免扫半截失效码。
- **多账号分别存储、互不串号**：每个登录成功的 QQ 都会记入 `login_state.json` 的 `accounts`（含昵称、最近登录时间），并拥有各自独立的 `history_<QQ号>.db` 历史存档和 `session_state_<QQ号>.json`（会话列表、置顶、最近活跃摘要）。切换账号时自动关闭旧库、清空旧账号会话/未读/目录缓存并加载目标账号的专属数据，切回时原样恢复。
- **官方 QQ 占用冲突提示**：如果所选账号正登录在本机电脑版**官方 QQ 客户端**里，QQ 内核会拒绝同号重复登录（扫该号的二维码也会失败）。此时界面会几秒内直接提示 **`检测到官方QQ已登录, 请关闭`**——先关闭电脑官方 QQ 后再点该账号免扫码即可（工具绝不会替你强杀官方 QQ 进程）。

### 3. 选群 / 私聊，开始摸鱼

1. 按 **`Tab`** 打开会话管理器（置顶项在最前，其余按**最近活跃时间**倒序排列，未读以黄色徽标高亮）。
2. 直接打字搜群名关键词，或按 **`↑` / `↓`**（选择器内 `Tab` 下移、`Shift+Tab` 上移）移动，回车进入。
3. 进入后自动拉取最近 **15 条历史消息**（已被日志稀释穿插）；直接打字 + 回车即可发消息。

---

## 📜 真实日志穿插：颜色与级别权级

穿插内容是**各种格式的终端日志**，绝不出现源代码：

- **日志格式库**：Spring/Java `DispatcherServlet` 请求日志与 Mapper SQL 参数、uvicorn / FastAPI 访问日志、nginx combined 访问日志、Python 服务 INFO/DEBUG、MySQL 连接池与 Redis 命中日志、Kafka consumer poll 批处理、定时任务调度日志、`pytest PASSED` 测试行，以及少量 WARN（慢查询、熔断、上游重试）和偶发 ERROR（带灰色栈帧的短异常堆栈）。
- **连贯性**：时间戳单调微递增；同一 traceId 的 INFO 与 DEBUG 行共享同一个处理线程；报错时多行栈帧颜色一致自然。
- **颜色按真实使用频次加权**，只保留 5 种常用颜色：

| 颜色（`kind`） | 对应内容 | 大致出现频次 |
|---|---|---|
| `plain` 普通白（终端默认色） | INFO 业务日志、200/201/304 访问日志、普通 SQL/缓存日志、聊天正文 | 约 50% ~ 55%（绝对主力） |
| `dim` 灰 | DEBUG 诊断日志、连接池/参数细节、异常堆栈的 `at ...` 帧 | 约 25% ~ 30% |
| `yellow` 黄 | WARN：慢查询、上游超时重试、熔断半开 | 约 7%（少量） |
| `green` 绿 | 200 OK 部分访问日志、任务完成 `OK`、pytest `PASSED` | 约 8% ~ 10% |
| `red` 红 | ERROR 主异常行（栈帧为灰字，不整屏爆红） | 约 3% ~ 4%（偶发） |

> 聊天正文本身（`format_chat`）永远是**普通白字**，发言人显示群名片/昵称的**前 4 个字**（如 `产品经理`），自己发言带 `[me]` / `me:` 标记。
> 平时**不自动刷屏**：只有收到群友消息或你发送消息时才穿插日志；想开启空闲背景流可用 `/auto` 开关。
> 图片、表情、语音、卡片只显示 `[图片]`、`[表情]` 等文本占位；网页版想看原图可用 `/img` 复制图片链接。

## 🧾 历史消息：本地 SQLite 存档 + 远端合并 + 时间线对齐

- **双源合并，越用越全**（`history_store.py`）：NapCat 本地经常只缓存部分群的历史（实测近半群会返回“消息不存在”），因此后端用纯标准库 **`sqlite3`** 把所有收到/发出的消息实时写入本地 `history.db`（已加入 `.gitignore`）。
  - 进入会话拉历史时，会同时拉 NapCat 远端缓存并合并本地 `history.db`（按 `message_id` 与 `(时间戳, 内容)` 双重去重，按时间正序排列）。
  - 从 NapCat 拉到的历史也会顺手回存进本地库；远端接口报错或缓存为空时，只要本工具在线收过消息，本地存档照样能回看，重启也不丢。
  - **群友撤回保留原话（仅打标记）**：收到群友撤回通知时**不删除原文**，只把存档行标记为 `recalled=1`：实时界面紧跟一条黄色 `已撤回` 提示 + 灰色原话备份行（上方原话照常保留，撤回提示本身不增加未读数）；以后拉历史或 `/search` 时，即便 QQ 远端已抹掉该消息，本地也会显示原话并附 `[已撤回]` 黄色标记。（你自己主动输 `/recall` 撤回时仍会从本地存档移除该条。）
  - 存档自动维护健康：`history_max_rows`（默认 50000 条）与 `history_max_days`（默认 30 天）滚动清理，定期执行 `wal_checkpoint(TRUNCATE)` 防止 WAL 文件无限膨胀，后端正常关闭时自动收缩并关闭连接。`/status` 可查看库/WAL 体积与保留上限。
- **时间线对齐**：历史里穿插的日志不再盖“当前时间”的戳，而是围绕**每条历史消息自己的发生时间**前后浮动生成，看起来就是同一时段产生的连续日志。
- **长消息不截断**：超长聊天行按终端宽度自动折行续行（续行缩进 4 格、纯白色），不再硬切后半句。
- **指令**：进入/切换会话自动拉最近 15 条；手动 **`/history [条数]`**（上限 50）；全文搜索本地存档 **`/search 关键词`**。

## 🔒 防误发保护（保护群二次确认）

- 在 `config.local.json` 中配置 `protected_groups`（支持群号或群名关键词，例如 `["老板在的群", 123456789]`）。
- 命中名单的群用普通回车、`/g 关键词 消息` 或 `/face` 发送时，后端返回 `need_confirm`，终端显示黄色 `[保护确认]` 提示而**不会直接发出**。
- **15 秒内直接按一次空回车（或输 `/yes`）**才真正发送；输入任何其它内容或超时自动取消。
- 万一发错已发出去的消息，立即输入 **`/recall`** 可撤回最近一条由本工具发出的消息（调用 NapCat `/delete_msg`，并同步清理本地存档）。

## 🗂️ Tab 会话管理器与活跃排序、未读徽标

按 **`Tab`** 或 **`/ls`** 打开：

- **置顶 + 按活跃顺序排列**：先用 **`/pin`** 置顶当前会话（或 `/pin 群名关键词` 置顶指定群，再输一次取消），置顶会话带 `[置顶]` 徽标永远排在最前；其余会话按最后一条消息时间倒序排列，行内显示最后活跃时间（如 `15:40` 或 `12-30`）。
- 打开 Tab 时自动调用 NapCat `/get_recent_contact` 拉取 QQ 真实的最近会话时间校准顺序；活跃时间与置顶列表持久化在本地 `session_state.json`（不入 git，也不会回写 `config.json`）。
- **未读不丢但不再压过活跃时间**：未读只作为醒目徽标显示（黄色高亮行 + `[未读N]` + 消息预览），不再把“未读多但很久没说话”的群硬顶到最前面。
- **未读展示**：未读行以**黄色高亮**显示 `[未读N]` 和最后一条消息摘要（`发送人:内容预览`），顶部状态栏统计当前未读会话总数；打开选择器时新消息进来也会实时刷新重排，光标尽量停留在当前选中项不乱跳。
- **自动已读**：正在正常聊天界面查看的当前会话不会累计未读；进入会话并拉取历史后，该会话未读自动清零。
- 选择器按键：`↑`/`↓` 移动，打字筛选群名/昵称/消息摘要，`Enter` 进入，`Ctrl+R` 重新登录并同步通讯录，`Esc` 返回（正常聊天界面 `Esc` 是老板键）。

---

## 😄 Emoji 与 QQ 表情支持

- **直接输入 / 粘贴 emoji**：在底部输入框直接打 emoji 或粘贴（如 `😂`、`🎉`、`👍`）回车即可发送给 QQ，终端内也原样显示。已专门处理 Windows `msvcrt.getwch()` 把非 BMP emoji 拆成 UTF-16 代理对的问题，合并代理对并清理孤立代理字符，不会出现 UTF-8 编码报错或退格半个 emoji 的情况。
- **接收 QQ 原生小黄脸**：群友发 QQ 自带小黄脸（如笑哭、摸鱼、狗头、吃瓜）时，终端自动映射为对应的 Unicode emoji 显示（如 `🐟`、`😂`、`🐶`、`🍉`），不再只显示笼统的 `[表情]`。
- **发送 QQ 原生表情图标**：用 `/face`（简写 `/f`）发原生 QQ 表情，对方 QQ 里收到的是原汁原味的黄色小圆脸图标，而不是文字：
  - `/face 摸鱼`：发“摸鱼”表情（ID `285`，映射 `🐟`）。
  - `/face 笑哭 摸鱼 哈哈`：支持连续多个表情名/编号开头，后面带文字附言。
  - 支持中文表情名、`/名字`、别名（如 `狗头`、`笑死`、`破涕为笑`）或数字编号（如 `/face 285`）。
- **速查面板**：输入 `/emoji` 查看常用 emoji 与热门 QQ 表情名称/编号提示。完整映射表（244 个经典 QQ 小黄脸 ID，取自 NapCat 自带官方 `qface` 资源）位于 `emojis.py`。

## 🛡️ 老板键与快捷键速查

### 老板警戒态（假 CMD）

| 操作 | 效果 |
|---|---|
| **`Esc`** | 立即进入警戒态（若 `/` 指令补全菜单正展开，第一次 `Esc` 只收起菜单，再按一次才进警戒态）：清掉所有聊天，显示 `test_refund_callback` pytest 报错栈，底部变成白色 `C:\当前路径>` 假 CMD 提示符。再按 `Esc` 不会退出（防手滑） |
| 警戒态敲命令回车 | 只回假命令输出（支持 `dir`/`ls`、`cd`、`git status`、`git log`、`pytest`、`cls`/`clear`、`ver`、`whoami`、`help` 等），绝不发 QQ |
| 警戒态输 `help` 或 `/help` | 显示仿真 Windows CMD 命令帮助列表（注意不是聊天指令帮助） |
| **`exit` 或暗号 `moyu` 或 `Ctrl+\`** | **退出警戒态回到聊天**（暗号默认 `moyu`，可在 `config.json` 的 `boss_unlock_code` 修改） |

### TUI 快捷键与指令大全

| 按键 / 指令 | 说明 |
|---|---|
| `Tab` / `/ls` | 打开会话管理器（按最近活跃时间排序，未读徽标高亮） |
| `↑` / `↓`（选择器内） | 选择器上下移动；`Shift+Tab` 上移，`Ctrl+R` 同步通讯录 |
| `Enter` | 发送当前输入，或在选择器进入会话 |
| `←` / `→` / `Home` / `End` / `Del` | 编辑输入框光标位置 |
| `Esc` | 老板警戒态（假 CMD） |
| 警戒态输 `exit` 或 `moyu`，或 `Ctrl+\` | 解除警戒态回到聊天 |
| `Ctrl+\`（平时） | 清屏阅后即焚（同步清后端消息缓存与未读计数） |
| `F2` / `F3`（或 `/next` `/prev`） | 切换下一个 / 上一个已添加会话（自动拉历史） |
| `/u 序号` | 切到指定 `session_index` 的会话 |
| `/g 关键词 消息` 或 `/g 群号 [消息]` | 按群名关键词或群号切群，可顺手直接发送（例：`/g 摸鱼 今晚走吗`） |
| `/p 关键词 消息` 或 `/p QQ号 [消息]` | 按昵称关键词或 QQ 号切私聊并发送 |
| `/rm` | 从已添加会话列表移除当前会话（同时写回 `config.json`） |
| `/history [条数]` | 手动拉取当前会话最近 N 条历史（NapCat + 本地 SQLite 合并，已用同时间线日志稀释） |
| `/search 关键词` | 在本地历史存档（SQLite）中全文搜索 |
| `/recall` | 撤回最近一条由本工具发出的消息（同步从本地存档移除） |
| `/pin` / `/pin 关键词` | 置顶 / 取消置顶当前会话或指定群（Tab 里置顶项在最前） |
| `/status` | 查看健康状态：代码指纹、运行时长、NapCat/OneBot/QQ 登录状态、群友数、存档条数、保护群规则 |
| `F4` / `/clear` 或 `/cls` | 清屏并清空后端内存消息缓存 |
| `F7` / `/blind` | 盲打模式：输入在屏幕上显示为 hex 数据块，原文绝不上屏 |
| `F8` / `/tail`（再按一次退出） | 只读全屏日志流（VS Code 中 `F8` 可能被“下一个问题”抢走，推荐 `/tail`） |
| `F9` / `/scene [名字]` | 切换聊天正文的嵌入载体格式（见下节） |
| `/auto` | 开关空闲时的自动日志背景流（默认关闭） |
| `/qr`（`/account` `/acc`） | 多账号选择面板（Enter 或数字键免扫码选登，S 扫码，D 设默认） |
| `/qr scan`（`/qr force`） | 直接进终端内二维码页扫码登录新号/失效号（扫码页按 A 返回账号列表） |
| `/qr list` / `/qr <序号或QQ号>` | 以日志行打印已存账号 / 直接免扫码切换到指定序号或 QQ 号 |
| `/login` | 检查登录状态并同步全部群聊、好友列表 |
| `/webui` | 备用：自动带上 token 在浏览器打开 NapCat WebUI |
| `/emoji`（或 `/em`） | 显示 emoji 速查表与常用 QQ 原生表情编号 |
| `/face 名称 编号 [附言]`（或 `/f`） | 发送 QQ 原生小黄脸（如 `/face 摸鱼`、`/face 笑哭 摸鱼 太真实了`、`/face 285`），对方 QQ 显示为真正的表情图标 |
| `/demo` | 本地模拟群友对话（不连 QQ 也能试玩聊天、穿插与老板键） |
| `/`（输入斜杠开头） | **实时指令补全菜单**：弹出在输入框上方并随打字实时过滤；`↑↓` 选择、`Tab` 补全到输入框、`Enter` 智能处理（无参指令直接执行，带参指令补全为 `指令 ` 方便继续填参数，绝不误发）、`Esc` 收起菜单；开始输入参数（出现空格）后菜单自动隐藏 |
| `/help`（正常聊天界面） | 显示聊天指令帮助 |
| `Ctrl+C` | 退出 TUI，终端留下干净的 `48 passed` 摘要 |

> 可直接贴进 VS Code 代码顶部的 `//` 注释版速查表：[`docs/boss-keys-comment.txt`](docs/boss-keys-comment.txt)。

---

## 🎭 `/scene` 嵌入载体格式说明

穿插的随机上下文**统一是上面的真实日志流**；`/scene`（或 `F9`）切换的是**聊天正文被包进哪种数据字段**：

| 场景名 | 聊天正文伪装成 |
|---|---|
| `log`（默认） | **与周围日志完全同模板**的日志行：`15:48:01.123 INFO [http-nio-8080-exec-14] [trace] c.d.o.service.MsgHandler - remark="聊天内容" from="昵称"` 等三种变体，时间戳毫秒与相邻日志同一时间线 |
| `sql` | 查询结果 JSON 行：`[ROW ] { "id": ..., "src": "昵称前4字", "remark": "聊天内容", "code": 200 }` |
| `download` | 下载任务注释：`[DL  ] worker=昵称 pct=72% \| note=聊天内容` |
| `error` | 中间件请求体日志：`[INFO] [http.middleware] ... who=昵称 body="聊天内容"` |
| `vite` | WebSocket 帧日志：`[vite] [ws:5173] <- frame from=昵称 data="聊天内容" len=...` |
| `pytest` | 普通日志消息：`[INFO] [昵称前4字] 聊天内容` |

支持简写：`/scene log`（或 `/scene 0`）、`/scene sql`、`/scene dl`（download）、`/scene err`（error）、`/scene ws`（vite）、`/scene test`（pytest）。

### 网页 / VS Code 扩展标签页方式（可选）

- 双击 `start-moyu.bat`（或运行 `python server.py`）后浏览器打开 `http://127.0.0.1:8765`。
- 或运行 `install-vscode.bat` 安装免打包扩展，在 VS Code 按 `Ctrl+Shift+P` 执行 `Run pytest tests (Verbose)` 在编辑器标签页中打开。
- 网页版快捷键：`Esc` 警戒态（`moyu` 或 `Ctrl+Alt+M` 解除）、`F9` 或 `/win` 打开右侧会话抽屉（含内嵌二维码按钮）、`F8` 只读流、`Alt+B` 毛玻璃盲打、`Alt+C` 清屏、`F2` 切会话。

---

## 🔐 NapCat 部署与免扫码登录原理

> 上游 `NapNeko/NapCatQQ` 已清空 GitHub Releases 和主分支源码，官方旧一键安装器内置的下载地址会 404。
> 本项目采用社区归档发行版 + 纯 Node 自包含方式运行，无需注入、不影响官方 QQ。

### 本机预装环境（推荐路径）

- 部署目录：`C:\NapCat\NodeShell`（来自社区归档仓库 `XingYunStar/NapCatQQ` `v4.18.42` 的 `NapCat.Shell.Windows.Node.zip`）。
- 网络配置（`C:\NapCat\NodeShell\napcat\config\onebot11.json`）：
  - HTTP 服务端：`127.0.0.1:3000`（本工具发消息、拉历史走这里）；
  - HTTP 客户端上报：`http://127.0.0.1:8765/onebot`（NapCat 把实时收到的消息 POST 给本工具；后端支持解析 `Transfer-Encoding: chunked`）。
- **防弹窗与单实例**：`server.py` 拉起 NapCat 时串行加锁（防多线程并发重复拉起），并传入 `NAPCAT_DISABLE_MULTI_PROCESS=1` / `NAPCAT_DISABLE_MULTIPROCESSING=1`（`napcat\config\.env` 也已写入同样配置），使 NapCat 以单进程运行，不会 `fork` 出带可见控制台窗口的子进程。
- 所有本地 HTTP 请求内置 `urllib.request.ProxyHandler({})` 直连回环地址，不受系统代理/VPN 影响。

### 免扫码自动登录与多账号隔离（`login_state.json`）

1. 任何方式登录成功后（扫码、快速登录或收到 OneBot 事件拿到 `self_id`），自动把该 QQ 号与昵称写入 `login_state.json` 的 `accounts` 表，并设置 NapCat `webui.json` 的 `autoLoginAccount` 与 `SetQuickLoginQQ`（失败不会提前改写默认号，避免污染下次自启）。兼容旧版仅有 `last_uin` 的文件，自动补齐多账号结构。
2. `login_state.json` 结构：`last_uin`（最近登录账号）、`default_uin`（在 `/qr` 面板按 `D` 设置的默认自动登录账号，未设置则为空跟随 `last_uin`）、`accounts`（`{QQ号: {uin, nickname, last_login}}`）。
3. 启动时默认自动恢复 `default_uin`（为空则用 `last_uin`）；手动指定 `uin` 时走 `switch_to_account`：已在线目标号直接复用，未登录直接 `SetQuickLogin`（后台请求 + 轮询 `CheckLoginStatus`），已登录其它号则先验证免扫码资格再干净重启 NapCat 带 `-q <QQ号>` 免扫码登录。
4. **按账号隔离的本地数据**：当前账号的会话、置顶、未读、群/好友缓存分别对应 `session_state_<QQ号>.json` 与 `history_<QQ号>.db`；首次升级旧版数据时，会把旧 `session_state.json` / `history.db` 无损迁移一份给当时的 `last_uin` 账号，此后新切换的其它账号都从干净存储开始，绝不串号。
5. 所有运行时账号文件（`login_state.json`、`session_state_*.json`、`history_*.db*`）均已加入 `.gitignore`，不会提交到仓库。

### 换机器从零部署与跨机器自动适配（v0.5.0）

换到另一台 Windows 机器，只需要三步：

```bash
python setup_napcat.py   # 若本机已装 NapCat 可跳过
python tui.py            # 自动拉起后端与 NapCat
# 进入后在终端输：/qr    # 账号选择面板（已有免扫码账号直接选号登录；按 S 扫码新账号）
```

程序为跨机器运行内置了以下自动适配（本机专属配置请放在已 gitignore 的 `config.local.json`，不要改 `config.json`）：

1. **NapCat 目录自动识别顺序**（写死在 `config.json` 里的路径若在另一台电脑不存在，会自动跳过而不是报错）：
   1. 环境变量 `FISH_MAN_NAPCAT_DIR` 或 `NAPCAT_DIR`；
   2. `config.local.json`（或 `config.json`）中的 `napcat_dir`（支持写 NodeShell 根目录或 `napcat` 配置子目录，也支持相对路径）；
   3. 项目内便携目录 `./NapCat/NodeShell`、`./NapCat`（推荐新机器用 `setup_napcat.py` 默认装到这里）；
   4. 常见位置：`C:\NapCat\NodeShell`、`C:\NapCat`、`D:\NapCat\NodeShell`、`D:\NapCat`、`C:\NapCatQQ\NodeShell`。
2. **运行时程序自适应**：自包含包用自带 `node.exe`；精简包或自定义目录若没有自带 `node.exe`，自动回退使用系统 PATH 中的 `node`。
3. **OneBot 11 网络配置自动写入 + 热更新**（无需手动改 `onebot11.json`）：
   - 自动把 HTTP 服务端（端口取自 `onebot_http_url`，默认 `3000`）和 HTTP 上报回调（`http://127.0.0.1:<listen_port>/onebot`）合并写入 `onebot11.json` **以及已存在的按账号配置 `onebot11_<QQ号>.json`**，保留你原有的其他 OneBot 配置（如 WebSocket 服务）不变。
   - 同时自动写入 `napcat\config\.env` 禁用多进程，杜绝空终端窗口弹出。
   - **热生效**：NapCat 已登录且 WebUI 在线时，通过 WebUI `/api/OB11Config/GetConfig` 对比当前网络配置，**只有存在差异才调用 `SetConfig` 热生效**，不会每次请求都重连断流；首次扫码登录成功后也会自动执行一次（带 4 次短重试同步通讯录），因此新机器扫完码立即可用，无需重启 NapCat。
4. **自定义后端端口**：`config.local.json` 修改 `listen_port`（如 `8765` 被占用改成 `18765`）后，`tui.py` 会自动读取连接新端口，OneBot 上报回调地址也会同步指向新端口；`onebot_access_token` 若设置也会自动同步到 `httpServers`/`httpClients` 并在请求头携带。

---

## 🔔 被 @ 提醒（不破坏纯白聊天）

- 群友在消息里 `@` 你的 QQ 号时（支持 OneBot `at` 段与 `[CQ:at]` 两种格式；`@全体成员` 默认不触发），正文里正常显示 `@我` 而不是笼统的 `@user`。
- 聊天正文本身依然**全部纯白**，但消息上方会多出一条**黄色 `WARN [mention.alert]` 提醒日志**，醒目又混在服务器日志流里。
- 对应群聊在 **Tab 列表**中带黄色高亮 **`[有人@你]`** 徽标（多次 @ 显示 `[有人@你2]`）和消息摘要预览，顶部统计同时显示“有人@你 X 个”；被 @ 会刷新会话活跃时间让该群靠前。进入该会话后 `@我` 计数自动清零。

## ⚙️ 配置文件与“仓库永不脏”机制

- **`config.json`**：仓库自带的基础配置，**运行期永远不会被程序回写**（加群/删会话/置顶只写本地 `session_state.json`），因此 `git status` 不会因为正常使用而变脏。
- **`config.local.json`**（已加入 `.gitignore`）：本机个人覆盖配置。想改暗号、改 NapCat 路径、设置保护群时，把对应字段写在这里即可，不需要改动仓库的 `config.json`；新机器也可参考 `config.example.json`。

| 字段 | 默认值 | 说明 |
|---|---|---|
| `listen_host` / `listen_port` | `127.0.0.1` / `8765` | 本地桥接后端监听地址 |
| `onebot_http_url` | `http://127.0.0.1:3000` | NapCat OneBot HTTP 服务端地址 |
| `scenario` | `log` | 默认聊天嵌入模板（`log` 为与日志完全一致的同模板格式） |
| `boss_unlock_code` | `moyu` | 老板警戒态解除暗号 |
| `protected_groups` | `[]` | 防误发保护群（群号或群名关键词数组），发送需空回车二次确认 |
| `history_db` | `history.db` | 本地 SQLite 历史存档文件名（识别到登录账号后实际使用同目录 `history_<QQ号>.db` 按账号隔离；`:memory:` 除外） |
| `history_max_rows` | `50000` | 本地存档最多保留条数（超出滚动删最旧，0 为不限） |
| `history_max_days` | `30` | 本地存档最多保留天数（超出滚动清理，0 为不限） |
| `context_lines` | `true` | 是否在实时对话前后穿插真实日志 |
| `fake_log_enabled` | `false` | 是否默认开启空闲背景流（平时不刷屏，建议保持 `false`） |
| `show_self_sent` | `true` | 自己是否发言回显在终端 |
| `napcat_dir` | `""`（自动识别） | NapCat 目录（可写 NodeShell 根目录或 `napcat` 配置目录；本机自定义建议写到 `config.local.json`） |
| `auto_login_on_start` | `true` | 后端启动时自动免扫码恢复上次账号 |

## ✅ 测试与持续集成

- 离线单元测试位于 `tests/test_core.py`（纯标准库 `unittest`，覆盖 CQ 码清洗与异常容错、代理对合并与键盘读取、日志颜色权级与零源码检查、历史 `base_ts` 时间戳对齐、SQLite 存档合并与远端失败回退、长消息折行无损、置顶与活跃排序、撤回逻辑与存档清理、保护群二次确认、`config.local.json` 覆盖合并、会话持久化不写 `config.json`）。
- 运行测试：`python -m unittest discover -s tests -v`
- 每次 push 到 `main` 会自动运行 GitHub Actions（`.github/workflows/test.yml`，Windows 环境执行 `py_compile` + `unittest`）。

---

## 🏗️ 架构与隐私设计

```
QQ 群 / 好友 <--> NapCatQQ 单进程 (OneBot 11)
                     │ HTTP 客户端上报 POST -> http://127.0.0.1:8765/onebot
                     │ HTTP 服务端 <--- POST /send_group_msg /get_group_msg_history 等
                     ▼
       server.py（本地 127.0.0.1:8765，纯标准库 ThreadingHTTPServer）
                     ├── 后端统一维护会话、未读计数、最后一条消息摘要
                     └── ScenarioEngine 真实日志流 + 场景化聊天渲染
                     ▼
       tui.py（VS Code 终端）  /  index.html（网页或 VS Code 扩展 Webview）
```

- **防本地 CSRF**：所有 `/api/*` POST 要求自定义请求头 `X-Moyu-Client: 1` 且拒绝跨域预检，网页脚本无法偷偷调用本机接口发消息。
- **Windows 端口防抢占**：后端关闭 `allow_reuse_address`，避免新旧两个后端同时绑定 `8765` 分流请求。
- **不输出敏感日志到控制台**：`server.py` 控制台不打印聊天内容，内部异常写入本地 `server-error.log`（已被 `.gitignore` 忽略）。
- **网页版隐藏真实号码**：网页前端主要使用 `session_index`，标题固定不闪未读数。

## ❓ 常见问题速查（更多见 [`docs/USAGE.md`](docs/USAGE.md)）

- **运行 `tui.py` 闪一下就退出**：确认仓库里的 `tui.py` 末尾有 `if __name__ == "__main__": main()`（已修复）；或检查 `python` 是否可用。
- **按了 Esc 后输 `/help` 提示不是命令**：你处于老板警戒态，输 `exit` 回车即可回到聊天（警戒态底部是 `C:\...>` 而不是聊天提示）。
- **觉得弹出额外空终端窗口**：旧版本 NapCat 多进程 fork 会导致弹窗，当前版本已通过 `NAPCAT_DISABLE_MULTI_PROCESS=1` 彻底解决；若升级前残留了旧 `node.exe`，可在任务管理器结束后由本工具重新拉起一次。
- **群聊发得出去收不到**：确认没有残留多个 `server.py` 同时监听 `8765`（重启 TUI 前把旧的 `Ctrl+C` 停掉）；确认 `onebot11.json` 的 `httpClients` 指向 `http://127.0.0.1:8765/onebot`。
- **拉历史提示“历史暂未同步 / 消息不存在”**：该群在 NapCat 本地没有缓存，属正常现象；直接在群里收发新消息即可，或换个有近期消息的群拉历史。

## ⚠️ 免责声明

本项目仅供学习交流与工具研究使用，使用非官方协议端可能导致账号风控，请谨慎使用小号。合理安排工作与休息。

## License

MIT
