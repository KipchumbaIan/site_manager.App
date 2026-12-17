# Site Manager Android app

This Capacitor app opens the live Site Manager website in an Android WebView. It reuses the site's screens, login, and hosted data; new website releases appear in the app without rebuilding the APK. Internet access is required.

The Android application ID is `com.kipchumbaian.sitemanager`. Confirm the final ID before publishing to Google Play because changing it later creates a separate app.

## Build a debug APK

Install Node.js 22 or newer and Android Studio with its Android SDK. Then, from this directory:

```shell
npm ci
npm run android:sync
npm run android:apk
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`. Install it on an emulator or connected Android device with Android Studio, or transfer the APK to the phone and allow installation from that source.

`npm run android:add` is only needed once if the native `android/` project is absent. `npm run android:open` opens the project in Android Studio.

## Build a debug APK with GitHub Actions

Pushing a change under `mobile/` starts the Android debug APK workflow. You can also start it manually from the repository's Actions tab. Download the `site-manager-debug-apk` artifact from the completed workflow run; artifacts are retained for 14 days.

The debug APK is for testing. A Play Store release needs a signed Android App Bundle and a confirmed application ID.
