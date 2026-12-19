'use strict';

const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { app, BrowserWindow, dialog, shell } = require('electron');

const SITE_URL = 'https://site-manager-app.onrender.com/';
const buildMode = app.isPackaged
  ? JSON.parse(fs.readFileSync(path.join(process.resourcesPath, 'site-manager-mode.json'), 'utf8')).mode
  : (process.env.SITE_MANAGER_MODE || 'standalone');
if (!['standalone', 'web'].includes(buildMode)) throw new Error(`Unknown Site Manager build mode: ${buildMode}`);
const isLocalApp = buildMode === 'standalone';
const hasSingleInstanceLock = app.requestSingleInstanceLock();
if (!hasSingleInstanceLock) app.quit();
const dataDirectory = path.join(app.getPath('appData'), isLocalApp ? 'Site Manager' : 'Site Manager Web');
app.setPath('userData', dataDirectory);

let serverProcess;
let mainWindow;
let siteOrigin;

function isInternalUrl(url) {
  try {
    return new URL(url).origin === siteOrigin;
  } catch {
    return false;
  }
}

function openExternal(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return;
  }
  if (!['http:', 'https:', 'mailto:', 'tel:'].includes(parsed.protocol)) return;
  shell.openExternal(parsed.toString()).catch((error) => console.error('Unable to open external link:', error));
}

function reserveLocalPort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const { port } = probe.address();
      probe.close((error) => error ? reject(error) : resolve(port));
    });
  });
}

async function localPort(dataDirectory) {
  const file = path.join(dataDirectory, 'server-port.json');
  try {
    const saved = JSON.parse(fs.readFileSync(file, 'utf8')).port;
    if (!Number.isInteger(saved) || saved < 1024 || saved > 65535) {
      throw new Error('The saved local server port is invalid.');
    }
    return saved;
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  const port = await reserveLocalPort();
  fs.writeFileSync(file, JSON.stringify({ port }), { encoding: 'utf8', mode: 0o600 });
  return port;
}

function serverResponds(port) {
  return new Promise((resolve) => {
    const request = http.get({
      host: '127.0.0.1',
      port,
      path: '/api/auth/setup-status',
      timeout: 1500,
    }, (response) => {
      response.resume();
      resolve(response.statusCode === 200);
    });
    request.on('error', () => resolve(false));
    request.on('timeout', () => {
      request.destroy();
      resolve(false);
    });
  });
}

function startBackend(port, dataDirectory) {
  const serverEnvironment = {
    ...process.env,
    DATABASE_URL: '',
    PORT: String(port),
    SITE_DB: path.join(dataDirectory, 'site.db'),
    SITE_MANAGER_LOCAL_APP: '1',
  };
  let command, args, cwd;
  if (app.isPackaged) {
    command = path.join(process.resourcesPath, 'backend', 'site-manager-server.exe');
    args = [];
    cwd = dataDirectory;
  } else {
    command = process.env.PYTHON || 'python';
    args = [path.join(__dirname, 'server.py')];
    cwd = path.resolve(__dirname, '..');
  }
  serverProcess = spawn(command, args, {
    cwd,
    env: serverEnvironment,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  let output = '';
  let exited = null;
  let spawnError = null;
  const collectOutput = (chunk) => {
    output = (output + chunk.toString()).slice(-6000);
  };
  serverProcess.stdout.on('data', collectOutput);
  serverProcess.stderr.on('data', collectOutput);
  serverProcess.once('error', (error) => { spawnError = error; });
  serverProcess.once('exit', (code, signal) => {
    exited = `Local server exited (code ${code}, signal ${signal || 'none'}).`;
  });
  return (async () => {
    const deadline = Date.now() + 60000;
    while (Date.now() < deadline) {
      if (spawnError) throw new Error(`Could not start the local server: ${spawnError.message}`);
      if (exited) throw new Error(`${exited}${output ? `\n\n${output}` : ''}`);
      if (await serverResponds(port)) return;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    throw new Error(`The local server did not become ready in time.${output ? `\n\n${output}` : ''}`);
  })();
}

function stopBackend() {
  if (serverProcess && serverProcess.exitCode === null) serverProcess.kill();
  serverProcess = null;
}

function createWindow(siteUrl) {
  siteOrigin = new URL(siteUrl).origin;
  const webPreferences = {
    contextIsolation: true,
    nodeIntegration: false,
    sandbox: true,
  };
  if (isLocalApp) webPreferences.preload = path.join(__dirname, 'preload.cjs');
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 900,
    minWidth: 800,
    minHeight: 600,
    autoHideMenuBar: true,
    backgroundColor: '#f3f0e8',
    webPreferences,
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (!isInternalUrl(url)) openExternal(url);
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (isInternalUrl(url)) return;
    event.preventDefault();
    openExternal(url);
  });
  mainWindow.loadURL(siteUrl).catch((error) => {
    console.error('Unable to load Site Manager:', error);
    if (!mainWindow.isDestroyed()) {
      dialog.showMessageBox(mainWindow, {
        type: 'error',
        title: 'Unable to open Site Manager',
        message: isLocalApp
          ? 'The local Site Manager server is running, but its page could not be opened.'
          : 'Connect to the internet and reopen the web app.',
        detail: error.message,
      });
    }
  });
}

app.whenReady().then(async () => {
  if (!hasSingleInstanceLock) return;
  app.setAppUserModelId(isLocalApp
    ? 'com.kipchumbaian.sitemanager.desktop'
    : 'com.kipchumbaian.sitemanager.web');
  fs.mkdirSync(dataDirectory, { recursive: true });
  try {
    if (isLocalApp) {
      const port = await localPort(dataDirectory);
      await startBackend(port, dataDirectory);
      createWindow(`http://127.0.0.1:${port}/`);
    } else {
      createWindow(SITE_URL);
    }
  } catch (error) {
    console.error('Unable to start the local Site Manager:', error);
    dialog.showErrorBox('Unable to start Site Manager', error.message);
    stopBackend();
    app.quit();
  }
});

app.on('second-instance', () => {
  if (!hasSingleInstanceLock) return;
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.focus();
  }
});
app.on('before-quit', stopBackend);
app.on('window-all-closed', () => app.quit());
