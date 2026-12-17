import { cp, copyFile, mkdir, rm, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const mobileDir = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repositoryDir = resolve(mobileDir, '..');
const webDir = resolve(mobileDir, 'www');

await rm(webDir, { recursive: true, force: true });
await mkdir(webDir, { recursive: true });
await cp(resolve(repositoryDir, 'static'), resolve(webDir, 'static'), { recursive: true });
await copyFile(resolve(repositoryDir, 'static', 'index.html'), resolve(webDir, 'index.html'));
await writeFile(
  resolve(webDir, 'static', 'mobile-config.js'),
  "'use strict';\n" +
    "window.SITE_MANAGER_API_BASE = 'https://site-manager-app.onrender.com';\n" +
    'window.SITE_MANAGER_NATIVE = true;\n',
  'utf8',
);
console.log('Packaged Site Manager screens for the Android app.');
