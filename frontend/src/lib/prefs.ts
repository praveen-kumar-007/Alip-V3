/**
 * Small display preferences of this browser: whether the side bar is collapsed, which table columns are
 * shown, the row density. This is the ONLY file allowed to touch browser storage (ESLint enforces it).
 * Nothing about a case, a user or a session is ever written here; the sign-in stays in an HttpOnly cookie
 * and the CSRF token in memory. Storage may be unavailable (private window, blocked site data): every
 * call is wrapped, and the app works the same without it.
 */
const PREFIX = "alip3.ui.";

export function readPref<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(PREFIX + key);
    return raw === null ? fallback : (JSON.parse(raw) as T);
  } catch {
    return fallback;
  }
}

export function writePref(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(PREFIX + key, JSON.stringify(value));
  } catch {
    // storage is not available: the preference lasts until the page is reloaded
  }
}

/** Forgets every display preference kept by this app in this browser. */
export function clearPrefs(): void {
  try {
    const store = window.localStorage;
    for (let i = store.length - 1; i >= 0; i--) {
      const key = store.key(i);
      if (key?.startsWith(PREFIX)) store.removeItem(key);
    }
  } catch {
    // nothing was kept
  }
}
