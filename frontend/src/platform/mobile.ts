import { Capacitor } from "@capacitor/core";
import { Preferences } from "@capacitor/preferences";

const ACCESS_TOKEN_KEY = "teaching_learning_access_token";

export const isAndroidApp =
  Capacitor.isNativePlatform() && Capacitor.getPlatform() === "android";

export const apiBaseUrl = isAndroidApp
  ? (import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") ??
    "http://10.0.2.2:8000")
  : "";

export function apiUrl(path: string): string {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return `${apiBaseUrl}/api${normalized}`;
}

export async function getAccessToken(): Promise<string | null> {
  if (!isAndroidApp) return null;
  return (await Preferences.get({ key: ACCESS_TOKEN_KEY })).value;
}

export async function saveAccessToken(token: string): Promise<void> {
  await Preferences.set({ key: ACCESS_TOKEN_KEY, value: token });
}

export async function clearAccessToken(): Promise<void> {
  if (isAndroidApp) await Preferences.remove({ key: ACCESS_TOKEN_KEY });
}
