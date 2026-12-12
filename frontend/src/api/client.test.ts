import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, buildUrl, hasCsrfToken, setCsrfToken, setUnauthorizedHandler } from "./client";
import * as ep from "./endpoints";

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function lastCall(mock: ReturnType<typeof vi.fn>): { url: string; init: RequestInit & { headers: Record<string, string> } } {
  const call = mock.mock.calls[mock.mock.calls.length - 1] as [string, RequestInit & { headers: Record<string, string> }];
  return { url: call[0], init: call[1] };
}

describe("API client", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    setCsrfToken(null);
    setUnauthorizedHandler(null);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("sends cookies with every request and uses the same-origin base /api/v1", async () => {
    fetchMock.mockImplementation(async () => json(200, []));
    await api.get("/cases");
    const { url, init } = lastCall(fetchMock);
    expect(url).toBe("/api/v1/cases");
    expect(init.credentials).toBe("include");
  });

  it("sends X-CSRF-Token on every non-GET request and never on a GET", async () => {
    fetchMock.mockImplementation(async () => json(200, {}));
    setCsrfToken("tok-123");
    await api.get("/cases");
    expect(lastCall(fetchMock).init.headers["X-CSRF-Token"]).toBeUndefined();
    for (const run of [() => api.post("/x", { a: 1 }), () => api.put("/x", {}), () => api.patch("/x", {}), () => api.del("/x")]) {
      await run();
      expect(lastCall(fetchMock).init.headers["X-CSRF-Token"]).toBe("tok-123");
    }
  });

  it("takes the CSRF token from the sign-in answer and from /auth/me, and keeps it out of browser storage", async () => {
    const user = { id: 1, username: "reviewer", full_name: "R", role: "reviewer", must_change_password: false };
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    fetchMock.mockResolvedValueOnce(json(200, { user, csrf_token: "from-login" }));
    await ep.login("reviewer", "pw");
    fetchMock.mockResolvedValueOnce(json(200, {}));
    await api.post("/spans/1/confirm");
    expect(lastCall(fetchMock).init.headers["X-CSRF-Token"]).toBe("from-login");

    fetchMock.mockResolvedValueOnce(json(200, { user, csrf_token: "from-me" }));
    await ep.me();
    fetchMock.mockResolvedValueOnce(json(200, {}));
    await api.post("/spans/1/confirm");
    expect(lastCall(fetchMock).init.headers["X-CSRF-Token"]).toBe("from-me");

    expect(setItem).not.toHaveBeenCalled();
    setItem.mockRestore();
  });

  it("on 401 forgets the token and tells the app to show the sign-in page", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    setCsrfToken("tok");
    fetchMock.mockResolvedValue(json(401, { detail: "Please sign in." }));
    await expect(api.get("/cases")).rejects.toMatchObject({ status: 401, detail: "Please sign in." });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    expect(hasCsrfToken()).toBe(false);
  });

  it("a wrong password at sign-in is shown on the form, not treated as a lost session", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    fetchMock.mockResolvedValue(json(401, { detail: "Wrong user name or password." }));
    await expect(ep.login("x", "y")).rejects.toMatchObject({ status: 401, detail: "Wrong user name or password." });
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("keeps the database's reason and the name of the rule that refused the write", async () => {
    fetchMock.mockResolvedValue(json(409, { detail: 'new row for relation "segment_status" violates check constraint "segment_status_check"', rule: "segment_status_check" }));
    const err = await api.put("/reports/1/status/M05", { status: "MISFILED" }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, rule: "segment_status_check" });
    expect((err as ApiError).detail).toContain("segment_status_check");
  });

  it("keeps the request id of an unexpected error and does not call a 403 a lost session", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    fetchMock.mockResolvedValueOnce(json(500, { detail: "The server could not complete the request.", request_id: "abc123" }));
    await expect(api.get("/x")).rejects.toMatchObject({ status: 500, requestId: "abc123", rule: null });
    fetchMock.mockResolvedValueOnce(json(403, { detail: "This action needs the reviewer role." }));
    await expect(api.post("/x")).rejects.toMatchObject({ status: 403, detail: "This action needs the reviewer role." });
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("turns a list of validation problems into one readable sentence", async () => {
    fetchMock.mockResolvedValue(json(422, { detail: [{ loc: ["body", "label"], msg: "String should have at least 2 characters", type: "string_too_short" }] }));
    await expect(api.post("/cases", { label: "" })).rejects.toMatchObject({ status: 422, detail: "label: String should have at least 2 characters" });
  });

  it("says so plainly when the server cannot be reached", async () => {
    fetchMock.mockRejectedValue(new TypeError("fetch failed"));
    await expect(api.get("/cases")).rejects.toMatchObject({ status: 0, detail: "The server could not be reached. Check the connection and try again." });
  });

  it("leaves empty filters out of the query string", () => {
    expect(buildUrl("/cases/1/issues", { status: "open", kind: null, book_id: undefined, q: "" })).toBe("/api/v1/cases/1/issues?status=open");
  });
});
