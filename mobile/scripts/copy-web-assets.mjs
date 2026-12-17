import { cp, mkdir, readFile, rm, writeFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const mobileDir = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const repositoryDir = resolve(mobileDir, '..');
const webDir = resolve(mobileDir, 'www');

await rm(webDir, { recursive: true, force: true });
await mkdir(webDir, { recursive: true });
await cp(resolve(repositoryDir, 'static'), resolve(webDir, 'static'), { recursive: true });
const index = await readFile(resolve(repositoryDir, 'static', 'index.html'), 'utf8');
const coreScript = '<script src="/static/core.js" defer></script>';
if (!index.includes(coreScript)) throw new Error('Could not find the core script in the mobile app HTML.');
await writeFile(
  resolve(webDir, 'index.html'),
  index.replace(coreScript, '<script src="/static/native-download.js" defer></script>\n' + coreScript),
  'utf8',
);
await writeFile(
  resolve(webDir, 'static', 'mobile-config.js'),
  "'use strict';\n" +
    "window.SITE_MANAGER_API_BASE = 'https://site-manager-app.onrender.com';\n" +
    'window.SITE_MANAGER_NATIVE = true;\n',
  'utf8',
);
console.log('Packaged Site Manager screens for the Android app.');
