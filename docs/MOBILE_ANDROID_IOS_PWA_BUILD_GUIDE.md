# AURA HMS — Android, iOS & PWA Build and Distribution Guide

AURA HMS runs from **one shared React + TypeScript codebase** (`frontend/`) communicating over HTTPS with your existing Django REST Framework + Supabase PostgreSQL backend (`backend/`):

1. **Desktop Website** (Render / Vite)
2. **Mobile Browser & Installable PWA** (`manifest.webmanifest` + healthcare-safe static-only `sw.js`)
3. **Native Android App** (`frontend/android`, App ID: `com.aura.hospital`, `targetSdkVersion = 36`)
4. **Native iOS App** (`frontend/ios`, Bundle ID: `com.aura.hospital`, Swift Package Manager)

---

## 1. Sync Web Build Into Native Apps

Whenever you update React code or `frontend/.env` (`VITE_API_BASE_URL=https://hms-backend-xz55.onrender.com/api/v1`):

```powershell
cd frontend
npm run cap:sync
```

This builds `frontend/dist` and copies the bundled web assets into both `android/` and `ios/` — **the app runs bundled locally and calls the Django API over HTTPS (never a remote URL WebView)**.

---

## 2. Building Android APK & Google Play AAB (Windows / macOS / Linux)

### Prerequisites on Build Machine
- **JDK 21 (Temurin / Adoptium)** or **Android Studio** (includes JetBrains Runtime JDK).
  - Install via winget: `winget install EclipseAdoptium.Temurin.21.JDK`
- **Android SDK** (already detected on this machine at `C:\Users\Mohan\AppData\Local\Android\Sdk`).

### Build Commands (PowerShell)
```powershell
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
cd frontend\android

# 1. Build Debug APK (for direct USB/phone testing)
.\gradlew.bat assembleDebug
# Output: frontend\android\app\build\outputs\apk\debug\app-debug.apk

# 2. Build Signed Release APK (direct installation) & AAB (Google Play Store)
# First configure your release keystore in Android Studio -> Build -> Generate Signed App Bundle / APK
.\gradlew.bat assembleRelease
.\gradlew.bat bundleRelease
# Outputs:
#   APK: frontend\android\app\build\outputs\apk\release\app-release.apk
#   AAB: frontend\android\app\build\outputs\bundle\release\app-release.aab
```

> **Note:** `frontend/android/app/src/main/AndroidManifest.xml` is pre-configured with `android:allowBackup="false"`, `android:usesCleartextTraffic="false"`, `CAMERA`, `POST_NOTIFICATIONS`, `ACCESS_NETWORK_STATE`, and the `aura://` deep-link scheme.

---

## 3. Building & Distributing iOS via Xcode & TestFlight (Requires macOS)

> **Important:** Apple requires **macOS + Xcode** and an **Apple Developer Program** account ($99/year) to sign, archive, and upload iOS builds to TestFlight or Ad Hoc devices.

1. Copy the repository to a Mac and run:
   ```bash
   cd frontend
   npm install
   npm run cap:ios
   ```
2. In **Xcode** (`frontend/ios/App/App.xcodeproj`):
   - Select the **App** target → **Signing & Capabilities**:
     - Select your **Apple Developer Team**.
     - Verify Bundle Identifier is `com.aura.hospital`.
     - Add **Push Notifications** and **Background Modes → Remote notifications** if enabling APNs.
   - Verify `Info.plist` usage descriptions (already pre-configured for Camera, Photo Library, Face ID, `aura://` URL scheme, and `ITSAppUsesNonExemptEncryption = false`).
3. **TestFlight Distribution:**
   - Select **Any iOS Device (arm64)** → **Product → Archive** → **Distribute App → App Store Connect → Upload**.
4. **Ad Hoc Distribution:**
   - Register tester device UDIDs in Apple Developer Portal → **Product → Archive** → **Distribute App → Release Testing (Ad Hoc)**.

---

## 4. Installing as a Mobile PWA (Zero App Store Required)

- **Android (Chrome):** Open your deployed HTTPS URL (`https://hms-frontend-n4zq.onrender.com`) → tap **⋮ Menu → Install App / Add to Home Screen**.
- **iPhone / iPad (Safari):** Open the URL → tap **Share → Add to Home Screen**.
- **Healthcare Privacy Guarantee:** `frontend/public/sw.js` caches **only** static shell assets (`/assets/*`, icons, manifest) and strictly **never** caches `/api/` or Supabase responses.
