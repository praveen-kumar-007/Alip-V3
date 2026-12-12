import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => cleanup());

/**
 * Newer Node versions define their own global storage object, which is not usable without a file and hides
 * the one jsdom provides. The tests of the display preferences need a working one, as a browser has, so a
 * small in-memory store is put in its place. (Without it the app still works: src/lib/prefs.ts catches the failure.)
 */
function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (key) => data.get(key) ?? null,
    key: (index) => Array.from(data.keys())[index] ?? null,
    removeItem: (key) => void data.delete(key),
    setItem: (key, value) => void data.set(key, String(value)),
  };
}

if (typeof window !== "undefined") {
  Object.defineProperty(window, "localStorage", { value: memoryStorage(), configurable: true });
}
