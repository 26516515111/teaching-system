import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiProblem, apiFetch } from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "csrf_token=; Max-Age=0; Path=/";
});

describe("apiFetch", () => {
  it("sends JSON with same-origin credentials", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ok: true }), { status: 200, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(apiFetch<{ ok: boolean }>("/example", { method: "POST", body: JSON.stringify({ value: 1 }) })).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledWith("/api/example", expect.objectContaining({ credentials: "include" }));
    const headers = fetchMock.mock.calls[0][1].headers as Headers;
    expect(headers.get("content-type")).toBe("application/json");
  });

  it("returns undefined for 204", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
    await expect(apiFetch<void>("/empty")).resolves.toBeUndefined();
  });

  it("adds the CSRF cookie to mutating requests", async () => {
    document.cookie = "csrf_token=csrf-test-token; Path=/";
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);

    await apiFetch<void>("/auth/logout", { method: "POST" });

    const headers = fetchMock.mock.calls[0][1].headers as Headers;
    expect(headers.get("X-CSRF-Token")).toBe("csrf-test-token");
  });

  it("converts problem details to ApiProblem", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ title: "无权限", detail: "请重新登录", status: 401 }), { status: 401, headers: { "content-type": "application/problem+json" } })));
    await expect(apiFetch("/private")).rejects.toMatchObject({ name: "ApiProblem", status: 401, detail: "请重新登录" });
  });
});
