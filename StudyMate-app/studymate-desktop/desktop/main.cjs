const { app, BrowserWindow, Menu, dialog, session, shell } = require("electron");
const { randomBytes } = require("node:crypto");
const path = require("node:path");
const { existsSync, mkdirSync } = require("node:fs");
const { desktopRuntime, origin, header } = require("./runtime.cjs");

const resources = app.isPackaged && existsSync(path.join(process.resourcesPath, "studymate-release.json"))
  ? process.resourcesPath : undefined;
const root = resources ? path.join(resources, "studymate")
  : app.isPackaged ? path.resolve(path.dirname(process.execPath), "../../..")
  : path.resolve(__dirname, "..");
const token = randomBytes(32).toString("hex");
const data = process.env.STUDYMATE_DATA_DIR || (resources
  ? path.join(process.env.LOCALAPPDATA || app.getPath("appData"), "StudyMate")
  : path.join(root, "data"));
const runtime = desktopRuntime(root, token, {data, resources});

app.setName("StudyMate");
if (resources) {
  app.commandLine.appendSwitch("lang", "zh-CN");
  if (process.env.STUDYMATE_HARDWARE_ACCELERATION !== "1") app.disableHardwareAcceleration();
}
// Keep Chromium's lock, cookies and cache in this installation's writable data
// directory instead of sharing Electron's default profile with other projects.
const profile = path.join(data, "desktop-profile");
mkdirSync(profile, {recursive: true});
app.setPath("userData", profile);
let win;
const primaryInstance = app.requestSingleInstanceLock();
if (!primaryInstance) app.quit();
app.on("second-instance", () => { if (win && !win.isDestroyed()) win.focus(); });
let allowQuit = false;
let checkingQuit = false;

async function confirmQuit() {
  if (checkingQuit || allowQuit) return;
  checkingQuit = true;
  try {
    if (await runtime.hasActiveJob().catch(() => false)) {
      const {response} = await dialog.showMessageBox(win, {
        type: "question", title: "StudyMate", message: "课程正在生成",
        detail: "退出会中断生成。下次启动时，等待中的任务和已保存的生成进度可以继续。",
        buttons: ["留在应用", "保存后退出"], defaultId: 0, cancelId: 0,
      });
      if (response !== 1) return;
    }
    allowQuit = true;
    app.quit();
  } finally {
    checkingQuit = false;
  }
}

app.on("before-quit", event => {
  if (allowQuit || !win || win.isDestroyed()) runtime.stop();
  else {
    event.preventDefault();
    void confirmQuit();
  }
});

async function connect() {
  try {
    await runtime.start();
    if (win && !win.isDestroyed()) {
      await win.loadURL(origin + "/");
      if (win && !win.isDestroyed()) win.show();
    }
  } catch (error) {
    if (!win || win.isDestroyed()) return;
    const { response } = await dialog.showMessageBox({
      type: "info", buttons: ["重试", "退出"], cancelId: 1, title: "StudyMate",
      message: "桌面应用暂时无法启动",
      detail: error.message + "\n启动日志：" + runtime.log,
    });
    if (response === 0) return connect();
    app.quit();
  }
}

function createWindow() {
  win = new BrowserWindow({
    title: "StudyMate", width: 1340, height: 878, minWidth: 880, minHeight: 600,
    icon: path.join(__dirname, "icon.png"), backgroundColor: "#f8fafc",
    show: false, autoHideMenuBar: true,
    webPreferences: {
      sandbox: true, contextIsolation: true, nodeIntegration: false,
      webSecurity: true, webviewTag: false,
    }
  });
  const contents = win.webContents;
  contents.setUserAgent(contents.getUserAgent() + " StudyMateDesktop/" + app.getVersion());
  const restrict = (event, url) => {
    if (new URL(url).origin !== origin) event.preventDefault();
  };
  contents.on("will-navigate", restrict);
  contents.on("will-redirect", restrict);
  contents.setWindowOpenHandler(({url, frameName, referrer}) => {
    if (frameName === "studymate-course-source" && referrer?.url) {
      const source = URL.parse(url);
      const from = URL.parse(referrer.url);
      if (source && ["https:", "http:"].includes(source.protocol) && !source.username && !source.password &&
          from?.origin === origin) {
        void shell.openExternal(source.href).catch(() => {});
      }
    }
    return { action: "deny" };
  });
  void connect();
  win.on("close", event => {
    if (allowQuit) return;
    event.preventDefault();
    void confirmQuit();
  });
  win.on("closed", () => { win = null; });
}

if (primaryInstance) app.whenReady().then(() => {
  session.defaultSession.webRequest.onBeforeSendHeaders({urls: [origin + "/*"]}, (details, done) => {
    const requestHeaders = Object.fromEntries(Object.entries(details.requestHeaders)
      .filter(([name]) => name.toLowerCase() !== header));
    requestHeaders[header] = token;
    done({requestHeaders});
  });
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  session.defaultSession.setPermissionCheckHandler(() => false);
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: "学习", submenu: [
      { label: "返回", accelerator: "Alt+Left", click: () => win?.webContents.navigationHistory.goBack() },
      { label: "前进", accelerator: "Alt+Right", click: () => win?.webContents.navigationHistory.goForward() },
      { role: "reload", label: "刷新" }, { role: "quit", label: "退出" }
    ] },
    { role: "editMenu", label: "编辑" },
    { label: "视图", submenu: [{role: "zoomIn"}, {role: "zoomOut"}, {role: "resetZoom"}, {role: "togglefullscreen"}] },
  ]));
  createWindow();
  app.on("activate", () => { if (!win) createWindow(); });
});
app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
