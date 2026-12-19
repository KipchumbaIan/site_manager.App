# Site Manager for Windows

Two separate Windows apps are available:

- **Site Manager Standalone** bundles and starts its own local FastAPI server. It works without internet and does not
  connect or synchronize with the hosted Render service. Its SQLite data is stored at
  `%APPDATA%\Site Manager\site.db`, separate from both Render and the repository's `data\site.db`. On first launch,
  create the local Admin account with a password of at least 12 characters.
- **Site Manager Web** opens the hosted service at `https://site-manager-app.onrender.com/` and requires internet.
  It does not run a local backend or keep a separate copy of the site's database. It has a separate Windows app profile
  so it can be installed and used alongside Standalone.

The two apps are independent. Data entered in the standalone app is not synchronized to the web app. Back up the
standalone `site.db` file to preserve its local records.

## Install

Download the matching installer artifact from a successful Windows Installer workflow run:

- `site-manager-standalone-windows-installer` contains `Site-Manager-Standalone-Setup-1.2.0.exe`.
- `site-manager-web-windows-installer` contains `Site-Manager-Web-Setup-1.2.0.exe`.

Run either or both installers. The installers are not code-signed, so Windows may show an unknown-publisher warning.

## Build

On Windows with Node.js 22 or newer and Python 3.13:

```shell
python -m pip install -r ..\requirements.txt -r requirements-build.txt
npm ci
npm run dist:win
```

The standalone installer is written to `dist-standalone\`; the web installer is written to `dist-web\`. The standalone
build creates the bundled local API executable before electron-builder packages it. To build just one app, run
`npm run dist:win:standalone` or `npm run dist:win:web`.
