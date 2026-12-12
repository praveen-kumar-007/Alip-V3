/**
 * Harness for the LIVE tests (npm run test:live). They drive the app's own API client and screens
 * against the demo API started by backend/scripts/devserver.py. There is no browser here, so the
 * harness does the two things a browser would do: keep the session cookie, and resolve /api/v1 to the server.
 * The demo sign-ins below are the public development ones printed by devserver.py; the data is SYNTHETIC.
 */
import { vi } from "vitest";
import { setCsrfToken } from "../api/client";
import * as ep from "../api/endpoints";
import type { Role, User } from "../api/types";

export const ORIGIN = process.env.ALIP_API_TARGET ?? "http://127.0.0.1:8000";

export const DEMO: Record<string, { username: string; password: string }> = {
  administrator: { username: "admin", password: "Alpha-demo-passphrase-1" },
  reviewer: { username: "reviewer", password: "Bravo-demo-passphrase-2" },
  reader: { username: "reader", password: "Charlie-demo-passphrase-3" },
};

interface Jar {
  cookies: Map<string, string>;
  csrf: string | null;
  user: User | null;
}

const jars = new Map<string, Jar>();
let current: Jar = { cookies: new Map(), csrf: null, user: null };
export const requestLog: { method: string; path: string; status: number }[] = [];

const realFetch = globalThis.fetch;

async function liveFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const path = typeof input === "string" ? input : input.toString();
  const url = path.startsWith("http") ? path : ORIGIN + path;
  const headers = new Headers(init.headers as Record<string, string> | undefined);
  const jar = current;
  if (jar.cookies.size) headers.set("Cookie", Array.from(jar.cookies, ([k, v]) => `${k}=${v}`).join("; "));
  // the signal is dropped: under jsdom it is not the AbortSignal class Node's fetch expects
  const response = await realFetch(url, { method: init.method, headers, body: init.body });
  for (const line of response.headers.getSetCookie()) {
    const [pair] = line.split(";");
    const eq = (pair ?? "").indexOf("=");
    if (eq < 0) continue;
    const name = pair!.slice(0, eq).trim();
    const value = pair!.slice(eq + 1).trim();
    if (value === "" || /max-age=0/i.test(line)) jar.cookies.delete(name);
    else jar.cookies.set(name, value);
  }
  requestLog.push({ method: init.method ?? "GET", path: path.replace(ORIGIN, ""), status: response.status });
  return response;
}

/** Stand-in for XMLHttpRequest (used only by upload()): same calls, sent through the cookie-keeping fetch. */
class FetchXhr {
  status = 0;
  responseText = "";
  withCredentials = false;
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  private method = "GET";
  private url = "";
  private headers: Record<string, string> = {};
  open(method: string, url: string): void {
    this.method = method;
    this.url = url;
  }
  setRequestHeader(name: string, value: string): void {
    this.headers[name] = value;
  }
  send(body: FormData): void {
    liveFetch(this.url, { method: this.method, headers: this.headers, body })
      .then(async (r) => {
        this.status = r.status;
        this.responseText = await r.text();
        this.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 1 });
        this.onload?.();
      })
      .catch(() => this.onerror?.());
  }
}

export function installLive(): void {
  vi.stubGlobal("fetch", liveFetch);
  if (typeof XMLHttpRequest === "undefined") vi.stubGlobal("XMLHttpRequest", FetchXhr);
}

export async function serverIsUp(): Promise<boolean> {
  try {
    const r = await realFetch(`${ORIGIN}/api/v1/health`);
    return r.ok;
  } catch {
    return false;
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Make `key` the current session, signing in the first time. A 429 from the sign-in limiter is waited out. */
export async function actAs(key: Role | string, credentials?: { username: string; password: string }): Promise<User> {
  let jar = jars.get(key);
  if (jar?.user) {
    current = jar;
    setCsrfToken(jar.csrf);
    return jar.user;
  }
  jar = { cookies: new Map(), csrf: null, user: null };
  jars.set(key, jar);
  current = jar;
  const who = credentials ?? DEMO[key];
  if (!who) throw new Error(`no credentials for ${key}`);
  for (let attempt = 0; ; attempt++) {
    try {
      const session = await ep.login(who.username, who.password);
      jar.user = session.user;
      jar.csrf = session.csrf_token;
      return session.user;
    } catch (err) {
      const status = (err as { status?: number }).status;
      if (status === 429 && attempt < 2) {
        await sleep(61_000);
        continue;
      }
      throw err;
    }
  }
}

/** Forget a session locally (after a password change the server has ended it). */
export function dropSession(key: string): void {
  jars.delete(key);
}

/** Act as a browser with no session at all. */
export function actAsNobody(): void {
  current = { cookies: new Map(), csrf: null, user: null };
  setCsrfToken(null);
}

export { sleep };
