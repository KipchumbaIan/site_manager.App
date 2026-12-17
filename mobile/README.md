# Site Manager Android app

The Android app bundles the Site Manager screens and connects to the hosted service when online. It can start offline after you have signed in and loaded data on that device.

Offline behavior:

- While online, open **Account → Prepare offline data** before heading to a site. This downloads the current site lists, workers, today's attendance sheets, materials, this month's expenses, and monthly payroll/payment summaries.
- Previously loaded API data is available from the device cache. Pages or filters not previously loaded may need an internet connection.
- Attendance sheets, expenses, and material changes can be recorded offline. They are marked as pending and sync when a connection returns.
- Payroll/payment changes and account administration still require internet.
- Adding a department requires internet. Site Managers can add departments only to their assigned sites from the Workers page.
- The offline sign-in cache expires after seven days. Resolve failed sync items from the in-app Offline changes panel; the server can reject entries that conflict with payments or current stock.
- New website UI changes require rebuilding the APK. Server-side data and normal online changes continue to use the hosted service.
- PDF, Excel, and CSV exports open Android's share sheet so you can save them to a destination app or share them.

The Android application ID is `com.kipchumbaian.sitemanager`. Confirm the final ID before publishing to Google Play because changing it later creates a separate app.

## Build a debug APK

Install Node.js 22 or newer and Android Studio with its Android SDK. Then, from this directory:

```shell
npm ci
npm run test:offline
npm run android:apk
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`. Install it on an emulator or connected Android device with Android Studio, or transfer the APK to the phone and allow installation from that source.

`npm run android:apk` copies the current web UI from the repository's `static/` directory and syncs Capacitor before building. Run `npm run android:sync` by itself when you only need to refresh the native project.

`npm run android:add` is only needed once if the native `android/` project is absent. `npm run android:open` opens the project in Android Studio.

## Build a debug APK with GitHub Actions

Pushing a change under `mobile/`, `static/`, or `app/` starts the Android debug APK workflow. You can also start it manually from the repository's Actions tab. Download the `site-manager-debug-apk` artifact from the completed workflow run; artifacts are retained for 14 days.

The debug APK is for testing. A Play Store release needs a signed Android App Bundle and a confirmed application ID.
