const { app, BrowserWindow, dialog, shell } = require("electron");
const { spawn } = require("child_process");
const http = require("http");
const net = require("net");
const path = require("path");
const fs = require("fs");

const SERVER_PORT = 8788;
const SERVER_URL = `http://127.0.0.1:${SERVER_PORT}`;

let serverProc = null;
let mainWindow = null;

function log(line) {
  try {
    const dir = app.getPath("userData");
    fs.mkdirSync(dir, { recursive: true });
    fs.appendFileSync(path.join(dir, "desktop.log"), `[${new Date().toISOString()}] ${line}\n`);
  } catch (e) {}
}

function portOpen(port, timeout = 400) {
  return new Promise((resolve) => {
    const socket = new net.Socket();
    const done = (ok) => {
      socket.destroy();
      resolve(ok);
    };
    socket.setTimeout(timeout);
    socket.once("connect", () => done(true));
    socket.once("timeout", () => done(false));
    socket.once("error", () => done(false));
    socket.connect(port, "127.0.0.1");
  });
}

async function waitServer(url, retries = 80) {
  for (let i = 0; i < retries; i++) {
    const ok = await new Promise((resolve) => {
      const req = http.get(url, (res) => {
        res.resume();
        resolve(res.statusCode >= 200 && res.statusCode < 500);
      });
      req.on("error", () => resolve(false));
      req.setTimeout(1200, () => {
        req.destroy();
        resolve(false);
      });
    });
    if (ok) return true;
    await new Promise((r) => setTimeout(r, 300));
  }
  return false;
}

function findServerExe() {
  const candidates = [
    path.join(process.resourcesPath, "WOSB_Vault_Server.exe"),
    path.join(process.resourcesPath, "dist", "WOSB_Vault_Server.exe"),
    path.join(__dirname, "dist", "WOSB_Vault_Server.exe"),
  ];
  return candidates.find((p) => {
    try { return fs.existsSync(p); } catch (e) { return false; }
  });
}

async function startServer() {
  // Если сервер уже запущен (например, после быстрого перезапуска) — не дублируем.
  if (await portOpen(SERVER_PORT)) {
    log("Порт 8788 уже занят — используем запущенный сервер");
    return true;
  }

  const exe = findServerExe();
  if (!exe) {
    dialog.showErrorBox(
      "Ошибка запуска",
      "Не найден WOSB_Vault_Server.exe. Пересоберите серверный движок:\n" +
        "build_exe.bat (PyInstaller) и повторите сборку Electron."
    );
    return false;
  }

  log("Запуск сервера: " + exe);
  serverProc = spawn(exe, [], { windowsHide: true, stdio: "ignore" });
  serverProc.on("error", (err) => log("Ошибка сервера: " + err.message));
  serverProc.on("exit", (code) => log("Сервер завершился, код " + code));

  const ready = await waitServer(SERVER_URL + "/api/health");
  if (!ready) {
    dialog.showErrorBox(
      "Сервер не отвечает",
      "WOSB_Vault_Server.exe запущен, но " + SERVER_URL + " не отвечает.\n" +
        "Подробности: " + path.join(app.getPath("userData"), "desktop.log")
    );
  }
  return ready;
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1200,
    height: 820,
    minWidth: 720,
    minHeight: 520,
    backgroundColor: "#0f1117",
    autoHideMenuBar: true,
    title: "WOSB Vault",
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      spellcheck: false,
    },
  });

  // Внешние ссылки — в системный браузер, а не внутри приложения.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (!url.startsWith(SERVER_URL)) shell.openExternal(url);
    return { action: "deny" };
  });

  mainWindow.loadURL(SERVER_URL + "/");
  mainWindow.on("closed", () => { mainWindow = null; });
}

function stopServer() {
  if (serverProc && !serverProc.killed) {
    try { serverProc.kill(); } catch (e) {}
    serverProc = null;
  }
}

app.whenReady().then(async () => {
  const ok = await startServer();
  if (!ok) {
    app.quit();
    return;
  }
  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  stopServer();
  app.quit();
});

app.on("before-quit", stopServer);
process.on("exit", stopServer);
