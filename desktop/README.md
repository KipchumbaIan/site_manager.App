# Site Manager for Windows

The Windows app bundles and starts its own local FastAPI server. It works without internet and does not connect
or synchronize with the hosted Render service. Its SQLite data is stored at
`%APPDATA%\Site Manager\site.db`, separate from both Render and the repository's `data\site.db`.

On first launch, create the local Admin account with a password of at least 12 characters. Add sites and workers
to begin using the app. Back up `site.db` to preserve local records.

## Install

Download the `site-manager-windows-installer` artifact from a successful Windows Installer workflow run. Run
`Site-Manager-Setup-1.1.0.exe` and follow the installer. The installer is not code-signed, so Windows may show
an unknown-publisher warning.

## Build

On Windows with Node.js 22 or newer and Python 3.13:

```shell
python -m pip install -r ..\requirements.txt -r requirements-build.txt
npm ci
npm run dist:win
```

The installer is written to `dist-standalone\Site-Manager-Setup-1.1.0.exe`. The `build:server` step creates the bundled
local API executable before electron-builder packages the installer.
