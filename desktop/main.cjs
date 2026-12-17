'use strict';

const { app, BrowserWindow, dialog, shell } = require('electron');

const SITE_URL = 'https://site-manager-app.onrender.com/';
const SITE_ORIGIN = new URL(SITE_URL).origin;

function isInternalUrl(url) {
  try {
    return new URL(url).origin === SITE_ORIGIN;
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

function createWindow() {
  const window = new BrowserWindow({
    width: 1280,
    height: 900,
    minWidth: 800,
    minHeight: 600,
    autoHideMenuBar: true,
    backgroundColor: '#f3f0e8',
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  window.webContents.setWindowOpenHandler(({ url }) => {
    if (!isInternalUrl(url)) openExternal(url);
    return { action: 'deny' };
  });
  window.webContents.on('will-navigate', (event, url) => {
    if (isInternalUrl(url)) return;
    event.preventDefault();
    openExternal(url);
  });
  window.loadURL(SITE_URL).catch((error) => {
    console.error('Unable to load Site Manager:', error);
    if (!window.isDestroyed()) {
      dialog.showMessageBox(window, {
        type: 'error',
        title: 'Unable to open Site Manager',
        message: 'Connect to the internet and reopen the app.',
        detail: error.message,
      });
    }
  });
}

app.whenReady().then(() => {
  app.setAppUserModelId('com.kipchumbaian.sitemanager.desktop');
  createWindow();
});

app.on('window-all-closed', () => app.quit());
