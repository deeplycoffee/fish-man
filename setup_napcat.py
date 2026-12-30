# -*- coding: utf-8 -*-
"""
fish-man 跨机器一键 NapCat 部署工具（纯 Python 标准库）

适用场景：在另一台 Windows 电脑上刚下载好 fish-man，还没有 NapCat，或者想放在任意自定义目录。
自动完成：
  1. 下载自包含 NapCat Node Shell（自带 node.exe，无需安装 Node / 注入官方 QQ）；
  2. 解压到指定目录（默认项目内便携目录 ./NapCat/NodeShell，已加入 .gitignore）；
  3. 写入禁用多进程 .env 和 OneBot 11 配置（HTTP 服务端 + 消息上报回调），开箱即被 server.py 自动识别。

用法：
  python setup_napcat.py                        # 默认装到项目内 ./NapCat/NodeShell（自包含 118MB，无需 Node）
  python setup_napcat.py --dir D:\\Tools\\NapCat  # 安装到自定义目录
  python setup_napcat.py --lite                 # 精简包（34MB，需本机已安装 Node.js）
"""

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from server import load_config, provision_onebot_config_files  # noqa: E402

RELEASE_BASE = "https://github.com/XingYunStar/NapCatQQ/releases/download/v4.18.42/"
ASSET_FULL = "NapCat.Shell.Windows.Node.zip"
ASSET_LITE = "NapCat.Shell.zip"


def _download(url, dest, timeout=30):
    """下载文件并打印进度；先走系统代理环境，失败再尝试直连。"""
    for attempt, opener in enumerate((None, urllib.request.build_opener(urllib.request.ProxyHandler({})))):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "fish-man-setup"})
            ctx = urllib.request.urlopen(req, timeout=timeout) if opener is None else opener.open(req, timeout=timeout)
            total = int(ctx.headers.get("Content-Length") or 0)
            got = 0
            last_pct = -1
            with ctx, open(dest, "wb") as f:
                while True:
                    chunk = ctx.read(1024 * 256)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        pct = int(got * 100 / total)
                        if pct >= last_pct + 5:
                            last_pct = pct
                            print(f"\r下载进度: {pct:3d}% ({got / 1048576:.1f}/{total / 1048576:.1f} MB)", end="", flush=True)
            print()
            return
        except Exception as e:
            print(f"\n下载尝试 {attempt + 1} 失败：{e}")
    raise RuntimeError("无法从 GitHub 下载 NapCat 安装包（可手动下载后解压到指定目录再重跑本脚本）：" + url)


def _locate_index_root(extract_root):
    """zip 可能直接平铺 index.js，也可能多套了一层目录；找到真正含 index.js 的目录。"""
    if os.path.isfile(os.path.join(extract_root, "index.js")):
        return extract_root
    for root, dirs, files in os.walk(extract_root):
        if "index.js" in files:
            return root
        # 限制搜索深度避免遍历无关缓存
        if root.count(os.sep) - extract_root.count(os.sep) > 3:
            dirs[:] = []
    return None


def setup_napcat(target_dir, lite=False, force=False):
    target_dir = os.path.normpath(os.path.abspath(target_dir))
    os.makedirs(target_dir, exist_ok=True)

    if os.path.isfile(os.path.join(target_dir, "index.js")) and not force:
        print(f"[OK] 目录中已存在 NapCat，跳过下载：{target_dir}")
    else:
        asset = ASSET_LITE if lite else ASSET_FULL
        url = RELEASE_BASE + asset
        print(f"[1/3] 下载 NapCat 安装包：{url}")
        tmp_parent = os.path.dirname(target_dir)
        os.makedirs(tmp_parent, exist_ok=True)
        tmp_dir = tempfile.mkdtemp(prefix="fishman_napcat_", dir=tmp_parent)
        zip_path = os.path.join(tmp_dir, asset)
        try:
            _download(url, zip_path)
            print("[2/3] 正在解压安装包...")
            ex_dir = os.path.join(tmp_dir, "extract")
            os.makedirs(ex_dir, exist_ok=True)
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(ex_dir)
            src_root = _locate_index_root(ex_dir)
            if not src_root:
                raise RuntimeError("压缩包内未找到 index.js，解压结构异常")
            # 清空目标目录旧文件后移入新文件
            for item in os.listdir(target_dir):
                p = os.path.join(target_dir, item)
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    try:
                        os.remove(p)
                    except Exception:
                        pass
            for item in os.listdir(src_root):
                shutil.move(os.path.join(src_root, item), os.path.join(target_dir, item))
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # 3. 写入 .env 与 OneBot 11 配置
    print("[3/3] 写入 NapCat 运行与 OneBot 11 网络配置...")
    cfg = load_config()
    napcat_home = os.path.join(target_dir, "napcat")
    if not os.path.isdir(napcat_home) and os.path.isdir(os.path.join(target_dir, "config")):
        napcat_home = target_dir
    os.makedirs(os.path.join(napcat_home, "config"), exist_ok=True)

    import urllib.parse
    http_port = urllib.parse.urlparse(cfg.get("onebot_http_url", "http://127.0.0.1:3000")).port or 3000
    listen_port = int(cfg.get("listen_port", 8765))
    callback_url = f"http://127.0.0.1:{listen_port}/onebot"
    token = cfg.get("onebot_access_token", "") or ""
    written = provision_onebot_config_files(napcat_home, http_port, callback_url, token)

    # 若装在非默认位置，写入本地 gitignored 的 config.local.json 便于后端准确识别
    default_local = os.path.normpath(os.path.join(BASE_DIR, "NapCat", "NodeShell"))
    if target_dir != default_local or lite:
        lp = os.path.join(BASE_DIR, "config.local.json")
        local_cfg = {}
        if os.path.exists(lp):
            try:
                with open(lp, "r", encoding="utf-8") as f:
                    local_cfg = json.load(f)
            except Exception:
                local_cfg = {}
        if isinstance(local_cfg, dict):
            local_cfg["napcat_dir"] = napcat_home
            with open(lp, "w", encoding="utf-8") as f:
                json.dump(local_cfg, f, ensure_ascii=False, indent=2)
            print(f"[OK] 已写入本地路径配置 config.local.json -> napcat_dir={napcat_home}")

    node_ok = os.path.isfile(os.path.join(target_dir, "node.exe"))
    if lite and not node_ok and not shutil.which("node"):
        print("[警告] 精简包未自带 node.exe，且系统 PATH 中未找到 node；请先安装 Node.js 或去掉 --lite 重跑。")

    print("=" * 64)
    print(f"[完成] NapCat 部署目录：{target_dir}")
    print(f"[完成] OneBot HTTP 服务端：127.0.0.1:{http_port}  |  消息上报：{callback_url}")
    print(f"[完成] 已更新配置文件 {len(written)} 个，并已禁用多进程（不再弹空窗口）。")
    print("接下来直接运行：")
    print("  python tui.py")
    print("进入终端后输入 /qr 用手机 QQ 扫码登录即可（首次登录会自动应用上面的网络配置）。")
    print("=" * 64)


def main():
    parser = argparse.ArgumentParser(description="fish-man 一键部署 NapCat 自包含运行环境")
    parser.add_argument("--dir", default="", help="NapCat 安装目录（默认 项目目录/NapCat/NodeShell）")
    parser.add_argument("--lite", action="store_true", help="下载 34MB 精简包（需本机已安装 Node.js）")
    parser.add_argument("--force", action="store_true", help="即使目标目录已有 NapCat 也重新下载覆盖")
    args = parser.parse_args()
    target = args.dir or os.path.join(BASE_DIR, "NapCat", "NodeShell")
    setup_napcat(target, lite=args.lite, force=args.force)


if __name__ == "__main__":
    main()
