# ASH Native Android shell

`android/` is a minimal native Android wrapper around the local Liquid Glass
web interface. It does not replace the Python assistant: it hosts
`http://127.0.0.1:8765/` in a WebView and adds the two capabilities the
browser cannot provide reliably on Android.

## What it adds

- **Native speech recognition** (`SpeechRecognizer`) — the web UI's mic
  button calls `ASHNative.startVoiceInput()` when the bridge exists, and
  partial/final results are delivered back to `window.ashNativeVoiceResult`.
- **Native text-to-speech** (`TextToSpeech`) — replies are spoken with
  `ASHNative.speak()` when voice mode is on.
- **Offline page** (`assets/offline.html`) with a Retry button when the ASH
  server is not running.

## Security

- The WebView only trusts `127.0.0.1:8765` / `localhost:8765`; any other
  link opens in the system browser instead.
- `network_security_config.xml` forbids cleartext everywhere except
  loopback.
- JavaScript and DOM storage are enabled; file and content access are not.
- The microphone permission is requested at runtime and only granted to the
  page's audio-capture request.

## Start ASH first

```sh
python ash.py ui            # http://127.0.0.1:8765
```

## Build

On this device the Android SDK lives in the `ubuntu` proot container:

```sh
cd android
adev './gradlew assembleDebug'
# APK: app/build/outputs/apk/debug/app-debug.apk
```

Gradle 9.9, AGP 9.5.1, Kotlin 2.4.21, compileSdk 37, minSdk 24. The build is
configured for a phone-sized heap (`-Xmx1024m`, no parallel execution).

## Install

Copy the APK to shared storage and open it on the phone, or with a connected
device: `adb install -r app/build/outputs/apk/debug/app-debug.apk`.
