/**
 * The one place that talks to the API.
 *
 *  - The base URL is same-origin (/api/v1): the Vite dev server and nginx both proxy it, so the session
 *    cookie is a first-party HttpOnly cookie the page can never read.
 *  - The CSRF token lives in this module's memory only. It is never written to browser storage.
 *  - Every non-GET request carries X-CSRF-Token.
 *  - A 401 clears the token and tells the app to show the sign-in page.
 *  - Errors keep the server's own words: `detail`, and `rule` (the database rule that refused a write).
 */

export const API_BASE = "/api/v1";

export type Query = Record<string, string | number | boolean | null | undefined | string[]>;

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly rule: string | null;
  readonly requestId: string | null;

  constructor(status: number, detail: string, rule: string | null = null, requestId: string | null = null) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.rule = rule;
    this.requestId = requestId;
  }
}

let csrfToken: string | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function hasCsrfToken(): boolean {
  return csrfToken !== null;
}

/** The CSRF header for a request this module does not send itself (Ask ALIP reads its answer as a stream). */
export function csrfHeaders(): Record<string, string> {
  return csrfToken ? { "X-CSRF-Token": csrfToken } : {};
}

/** Tells the app the session is gone (used by a request this module does not send itself). */
export function notifyUnauthorized(): void {
  csrfToken = null;
  unauthorizedHandler?.();
}

/** Called once by the app: what to do when the server says the session is gone. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

export function buildUrl(path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === null || value === undefined || value === "") continue;
    if (Array.isArray(value)) value.forEach((v) => params.append(key, v));
    else params.append(key, String(value));
  }
  const qs = params.toString();
  return `${API_BASE}${path}${qs ? `?${qs}` : ""}`;
}

/** FastAPI answers a failed validation with a list of problems; everything else with a sentence. */
function detailText(detail: unknown, status: number): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((d) => {
      if (d && typeof d === "object") {
        const item = d as { loc?: unknown; msg?: unknown };
        const where = Array.isArray(item.loc) ? item.loc.filter((p) => p !== "body" && p !== "query").join(".") : "";
        const msg = typeof item.msg === "string" ? item.msg : "not accepted";
        return where ? `${where}: ${msg}` : msg;
      }
      return String(d);
    });
    if (parts.length) return parts.join("; ");
  }
  return `The server answered ${status} without giving a reason.`;
}

export async function errorFrom(status: number, bodyText: string): Promise<ApiError> {
  let parsed: unknown = null;
  try {
    parsed = bodyText ? JSON.parse(bodyText) : null;
  } catch {
    parsed = null;
  }
  const body = parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : {};
  const rule = typeof body.rule === "string" && body.rule ? body.rule : null;
  const requestId = typeof body.request_id === "string" && body.request_id ? body.request_id : null;
  return new ApiError(status, detailText(body.detail, status), rule, requestId);
}

function afterStatus(status: number, path: string): void {
  if (status === 401) {
    csrfToken = null;
    // a wrong password at sign-in is also a 401; that one is shown on the form, not treated as "signed out"
    if (!path.startsWith("/auth/login")) unauthorizedHandler?.();
  }
}

export interface RequestOptions {
  query?: Query;
  body?: unknown;
  form?: FormData;
  signal?: AbortSignal;
}

async function send(method: string, path: string, opts: RequestOptions = {}): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" };
  let body: BodyInit | undefined;
  if (opts.form) {
    body = opts.form;
  } else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  if (method !== "GET" && method !== "HEAD" && csrfToken) headers["X-CSRF-Token"] = csrfToken;
  let response: Response;
  try {
    response = await fetch(buildUrl(path, opts.query), { method, headers, body, credentials: "include", signal: opts.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "The server could not be reached. Check the connection and try again.");
  }
  if (!response.ok) {
    afterStatus(response.status, path);
    throw await errorFrom(response.status, await response.text());
  }
  return response;
}

export async function request<T>(method: string, path: string, opts: RequestOptions = {}): Promise<T> {
  const response = await send(method, path, opts);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  get: <T>(path: string, query?: Query, signal?: AbortSignal) => request<T>("GET", path, { query, signal }),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, { body: body ?? {} }),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, { body }),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, { body }),
  del: <T>(path: string) => request<T>("DELETE", path),
};

/** A file answered by the API (the Word / PDF export). */
export async function download(path: string): Promise<{ blob: Blob; fileName: string | null }> {
  const response = await send("GET", path);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="?([^";]+)"?/.exec(disposition);
  return { blob: await response.blob(), fileName: match?.[1] ?? null };
}

/** A file the server makes from what the screen sends (the selected articles of the tally). */
export async function downloadPost(path: string, body: unknown): Promise<{ blob: Blob; fileName: string | null }> {
  const response = await send("POST", path, { body });
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="?([^";]+)"?/.exec(disposition);
  return { blob: await response.blob(), fileName: match?.[1] ?? null };
}

/** Upload with progress. fetch cannot report upload progress, so this one request uses XMLHttpRequest. */
export function upload<T>(path: string, form: FormData, onProgress?: (fraction: number) => void): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", buildUrl(path));
    xhr.withCredentials = true;
    xhr.setRequestHeader("Accept", "application/json");
    if (csrfToken) xhr.setRequestHeader("X-CSRF-Token", csrfToken);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onerror = () => reject(new ApiError(0, "The server could not be reached. The file was not uploaded."));
    xhr.onabort = () => reject(new ApiError(0, "The upload was stopped."));
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as T);
        } catch {
          reject(new ApiError(xhr.status, "The server's answer could not be read."));
        }
        return;
      }
      afterStatus(xhr.status, path);
      void errorFrom(xhr.status, xhr.responseText).then(reject);
    };
    xhr.send(form);
  });
}

export function pageImageUrl(pageId: number): string {
  return `${API_BASE}/pages/${Math.trunc(pageId)}/image`;
}
