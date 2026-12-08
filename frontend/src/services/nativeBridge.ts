import { Capacitor } from '@capacitor/core';
import { App as CapApp } from '@capacitor/app';
import { Network } from '@capacitor/network';
import { StatusBar, Style } from '@capacitor/status-bar';
import { SplashScreen } from '@capacitor/splash-screen';
import { Camera, CameraResultType, CameraSource } from '@capacitor/camera';
import { Share } from '@capacitor/share';
import { Preferences } from '@capacitor/preferences';
import { PushNotifications } from '@capacitor/push-notifications';

/**
 * AURA HMS — Unified Native Bridge (Android, iOS & Web PWA)
 *
 * SECURITY RULES:
 * - Never stores patient clinical records, prescriptions, or lab reports locally.
 * - Clears all local session preferences on logout.
 * - Deep links to protected routes still pass through React ProtectedRoute + Django RBAC.
 */

export const isNativePlatform = (): boolean => Capacitor.isNativePlatform();
export const getNativePlatform = (): string => Capacitor.getPlatform();

/**
 * Initializes native status bar, splash screen, Android hardware back button,
 * and deep link listener (com.aura.hospital / https universal links).
 */
export async function initNativeShell(navigate: (path: string) => void): Promise<() => void> {
  const cleanups: Array<() => void> = [];

  if (!isNativePlatform()) {
    return () => {};
  }

  try {
    await StatusBar.setStyle({ style: Style.Dark });
    if (getNativePlatform() === 'android') {
      await StatusBar.setBackgroundColor({ color: '#0891b2' });
    }
  } catch {
    // Non-fatal on unsupported devices
  }

  try {
    await SplashScreen.hide();
  } catch {
    // Already hidden
  }

  // Android Hardware Back Button -> Navigate React Router history cleanly
  try {
    const backListener = await CapApp.addListener('backButton', ({ canGoBack }) => {
      if (canGoBack && window.history.length > 1) {
        window.history.back();
      } else {
        CapApp.minimizeApp();
      }
    });
    cleanups.push(() => {
      backListener.remove();
    });
  } catch {}

  // Deep Linking Handler (only allows safe internal app routes; ProtectedRoute enforces auth)
  try {
    const urlListener = await CapApp.addListener('appUrlOpen', ({ url }) => {
      try {
        const parsed = new URL(url);
        const targetPath = parsed.pathname + parsed.search;
        if (targetPath && targetPath.startsWith('/')) {
          navigate(targetPath);
        }
      } catch {
        // Ignore malformed deep link URLs
      }
    });
    cleanups.push(() => {
      urlListener.remove();
    });
  } catch {}

  return () => {
    cleanups.forEach((fn) => fn());
  };
}

/**
 * Captures a medical document / prescription / ABHA card photo using native Camera
 * (or returns null if user cancels). Requests permission only on explicit user action.
 */
export async function captureDocumentPhoto(): Promise<{ dataUrl: string; format: string } | null> {
  try {
    const photo = await Camera.getPhoto({
      quality: 85,
      allowEditing: false,
      resultType: CameraResultType.DataUrl,
      source: CameraSource.Prompt,
    });
    if (!photo.dataUrl) return null;
    return { dataUrl: photo.dataUrl, format: photo.format || 'jpeg' };
  } catch {
    return null;
  }
}

/**
 * Shares a safe non-PHI link or document summary via native iOS/Android Share Sheet.
 */
export async function shareContent(options: { title: string; text?: string; url?: string }): Promise<boolean> {
  try {
    if (isNativePlatform()) {
      await Share.share(options);
      return true;
    }
    if (navigator.share) {
      await navigator.share(options);
      return true;
    }
    if (options.url && navigator.clipboard) {
      await navigator.clipboard.writeText(options.url);
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

/**
 * Native-safe key/value store for non-PHI session preferences (active hospital ID, language).
 * Cleared automatically on logout.
 */
export const nativePreferences = {
  async set(key: string, value: string): Promise<void> {
    if (isNativePlatform()) {
      await Preferences.set({ key, value });
    } else {
      try {
        localStorage.setItem(key, value);
      } catch {}
    }
  },
  async get(key: string): Promise<string | null> {
    if (isNativePlatform()) {
      const { value } = await Preferences.get({ key });
      return value;
    }
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  },
  async clearSensitiveSession(): Promise<void> {
    const keys = ['hms_active_hospital_id', 'hms_selected_public_hospital_code', 'hms_selected_public_hospital_name'];
    for (const k of keys) {
      try {
        localStorage.removeItem(k);
      } catch {}
      if (isNativePlatform()) {
        try {
          await Preferences.remove({ key: k });
        } catch {}
      }
    }
  },
};

/**
 * Requests push notification permission on demand (never automatically on cold start).
 * Notifications must NEVER include patient names or medical PHI in preview text.
 */
export async function registerForPushNotifications(
  onToken?: (token: string) => void
): Promise<{ granted: boolean }> {
  if (!isNativePlatform()) {
    return { granted: false };
  }
  try {
    let perm = await PushNotifications.checkPermissions();
    if (perm.receive === 'prompt') {
      perm = await PushNotifications.requestPermissions();
    }
    if (perm.receive !== 'granted') {
      return { granted: false };
    }
    await PushNotifications.register();
    if (onToken) {
      PushNotifications.addListener('registration', (t) => onToken(t.value));
    }
    return { granted: true };
  } catch {
    return { granted: false };
  }
}

/**
 * Subscribes to live network connectivity changes on Android, iOS, and Web.
 */
export async function subscribeNetworkStatus(
  callback: (connected: boolean) => void
): Promise<() => void> {
  if (isNativePlatform()) {
    try {
      const current = await Network.getStatus();
      callback(current.connected);
      const listener = await Network.addListener('networkStatusChange', (s) => {
        callback(s.connected);
      });
      return () => {
        listener.remove();
      };
    } catch {
      return () => {};
    }
  }

  callback(typeof navigator !== 'undefined' ? navigator.onLine : true);
  const onOnline = () => callback(true);
  const onOffline = () => callback(false);
  window.addEventListener('online', onOnline);
  window.addEventListener('offline', onOffline);
  return () => {
    window.removeEventListener('online', onOnline);
    window.removeEventListener('offline', onOffline);
  };
}

/**
 * Registers the healthcare-safe PWA Service Worker on web browsers only
 * (never caches /api/ responses or patient clinical data).
 */
export function registerHealthcareSafePwa(): void {
  if (isNativePlatform()) return;
  if (typeof window === 'undefined' || !('serviceWorker' in navigator)) return;
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {
      // Non-fatal in development environments
    });
  });
}
