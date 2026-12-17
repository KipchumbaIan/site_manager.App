# Site Manager for Windows

The Windows app opens the hosted Site Manager in its own desktop window and uses the same account and data as the website. It requires internet for the first load and for online-only features. The app receives UI updates when the website is updated; rebuilding the Windows installer is only needed for desktop-shell changes.

The app uses the website's offline support after the device has loaded the app and prepared offline data. Attendance, materials, and expenses can be recorded offline and synced later. Payroll/payment changes and account administration still require internet.

## Install

Download the `site-manager-windows-installer` artifact from a successful Windows Installer workflow run. Run `Site-Manager-Setup-1.0.0.exe` and follow the installer. The installer is not code-signed, so Windows may show an unknown-publisher warning.

## Build

On Windows with Node.js 22 or newer:

```shell
npm ci
npm run dist:win
```

The installer is written to `dist/Site-Manager-Setup-1.0.0.exe`.
