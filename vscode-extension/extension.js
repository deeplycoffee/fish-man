const vscode = require("vscode");
const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");

const PORT = 8765;
let panel = null;

function checkBackend() {
  return new Promise((resolve) => {
    const req = http.get({ host: "127.0.0.1", port: PORT, path: "/api/health", timeout: 1500 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

function findBackendDir() {
  const marker = path.join(__dirname, "backend-dir.txt");
  if (fs.existsSync(marker)) {
    const p = fs.readFileSync(marker, "utf8").trim();
    if (p && fs.existsSync(path.join(p, "server.py"))) return p;
  }
  return null;
}

function startBackendIfNeeded() {
  return new Promise(async (resolve) => {
    if (await checkBackend()) return resolve(true);
    const dir = findBackendDir();
    if (!dir) return resolve(false);

    const trySpawn = (cmd, args) => {
      try {
        const child = spawn(cmd, args, {
          cwd: dir,
          detached: true,
          stdio: "ignore",
          windowsHide: true,
        });
        child.on("error", () => {});
        child.unref();
        return true;
      } catch (_) {
        return false;
      }
    };

    trySpawn("python", ["server.py"]);
    for (let i = 0; i < 16; i++) {
      await new Promise(r => setTimeout(r, 500));
      if (await checkBackend()) return resolve(true);
    }
    trySpawn("py", ["server.py"]);
    for (let i = 0; i < 16; i++) {
      await new Promise(r => setTimeout(r, 500));
      if (await checkBackend()) return resolve(true);
    }
    resolve(await checkBackend());
  });
}

function getHtml() {
  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src http://127.0.0.1:${PORT} http://localhost:${PORT}; style-src 'unsafe-inline';">
<style>
  html, body { margin: 0; padding: 0; height: 100%; background: #0c0c0c; overflow: hidden; }
  iframe { width: 100%; height: 100%; border: 0; display: block; }
</style>
</head>
<body>
<iframe src="http://127.0.0.1:${PORT}/" allow="clipboard-write"></iframe>
</body>
</html>`;
}

async function openPanel(context) {
  const ok = await startBackendIfNeeded();
  if (!ok) {
    vscode.window.showErrorMessage("无法启动本地 test runner，请先双击项目目录下的 start-moyu.bat。");
    return;
  }

  if (panel) {
    panel.reveal(vscode.ViewColumn.Active);
    panel.webview.html = getHtml();
    return;
  }

  panel = vscode.window.createWebviewPanel(
    "pytestTaskRunner",
    "test_order.py — pytest",
    { viewColumn: vscode.ViewColumn.Active, preserveFocus: false },
    {
      enableScripts: true,
      retainContextWhenHidden: true,
    }
  );
  panel.webview.html = getHtml();
  panel.onDidDispose(() => { panel = null; }, null, context.subscriptions);
}

function activate(context) {
  context.subscriptions.push(
    vscode.commands.registerCommand("pytestTaskRunner.runSuite", () => openPanel(context)),
    vscode.commands.registerCommand("pytestTaskRunner.runVerboseTab", () => openPanel(context))
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
