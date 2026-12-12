/** Test helpers: the whole app rendered against a stubbed API (no network). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { App } from "../App";
import { AuthProvider } from "../auth";
import { ToastProvider } from "../components/Toast";

export type Handler = (url: URL, init: RequestInit) => unknown;

export interface StubCall {
  method: string;
  path: string;
  headers: Record<string, string>;
  body: unknown;
}

/** Routes are keyed "METHOD /path" (path without /api/v1). A route not listed answers 404. */
export function stubApi(routes: Record<string, Handler | unknown>): StubCall[] {
  const calls: StubCall[] = [];
  const mock = vi.fn(async (input: string, init: RequestInit = {}) => {
    const url = new URL(input, "http://localhost");
    const method = init.method ?? "GET";
    const key = `${method} ${url.pathname.replace("/api/v1", "")}`;
    calls.push({ method, path: url.pathname, headers: (init.headers ?? {}) as Record<string, string>, body: typeof init.body === "string" ? JSON.parse(init.body) : null });
    if (!(key in routes)) return new Response(JSON.stringify({ detail: `no stub for ${key}` }), { status: 404 });
    const route = routes[key];
    const out = typeof route === "function" ? (route as Handler)(url, init) : route;
    if (out instanceof Response) return out;
    return new Response(JSON.stringify(out), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", mock);
  return calls;
}

export function renderApp(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <ToastProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </ToastProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

export const demoUser = (role: string, must = false) => ({ id: 2, username: "u", full_name: "Demo User", role, must_change_password: must });

/** A SYNTHETIC case, shaped like GET /cases/{id}. */
export const CASE = {
  id: 1,
  label: "SYNTHETIC CASE",
  court: null,
  notes: null,
  created_at: "2026-11-30T21:26:09+05:30",
  created_by: "reviewer",
  books: [],
  reports: [{ id: 1, label: "CS 116/02", extents: [], number_variants: [] }],
};
