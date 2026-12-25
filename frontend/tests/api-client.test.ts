import { afterEach, describe, expect, it, vi } from "vitest";
import {
  apiGet,
  apiOrigin,
  apiPost,
  apiUrl,
  ApiError,
} from "@/shared/api/http";
import { stubApi } from "./mockApi";

afterEach(() => {
  document.head
    .querySelectorAll('meta[name="gpc-api-origin"]')
    .forEach((el) => el.remove());
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

function setApiOriginMeta(content: string): void {
  const meta = document.createElement("meta");
  meta.name = "gpc-api-origin";
  meta.content = content;
  document.head.appendChild(meta);
}

describe("api client", () => {
  it("prefers runtime meta[name=gpc-api-origin] over build-time env and strips trailing slashes", () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "http://localhost:8000");
    setApiOriginMeta("https://runtime-api.example.test///");
    expect(apiOrigin()).toBe("https://runtime-api.example.test");
    expect(apiUrl("/api/v1/me")).toBe(
      "https://runtime-api.example.test/api/v1/me",
    );
  });

  it("falls back to build-time env when meta[name=gpc-api-origin] is empty", () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "https://api.example.test/");
    setApiOriginMeta("   ");
    expect(apiOrigin()).toBe("https://api.example.test");
  });

  it("prefers NEXT_PUBLIC_API_ORIGIN and strips trailing slashes", () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "https://api.example.test/");
    vi.stubEnv("NEXT_PUBLIC_FINDINGS_API_ORIGIN", "https://old.example.test");
    expect(apiOrigin()).toBe("https://api.example.test");
    expect(apiUrl("/api/v1/me")).toBe("https://api.example.test/api/v1/me");
  });

  it("falls back to NEXT_PUBLIC_FINDINGS_API_ORIGIN then localhost", () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "");
    vi.stubEnv("NEXT_PUBLIC_FINDINGS_API_ORIGIN", "https://old.example.test/");
    expect(apiOrigin()).toBe("https://old.example.test");
    vi.stubEnv("NEXT_PUBLIC_FINDINGS_API_ORIGIN", "");
    expect(apiOrigin()).toBe("http://localhost:8000");
  });

  it("sends credentials and JSON headers on GET and POST", async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ ok: true }),
    })) as unknown as typeof fetch;
    vi.stubGlobal("fetch", fetchMock);

    const calls = (
      fetchMock as unknown as {
        mock: { calls: Array<[RequestInfo | URL, RequestInit | undefined]> };
      }
    ).mock.calls;
    await apiGet("/api/v1/me");
    const [getUrl, getInit] = calls[0];
    expect(String(getUrl)).toMatch(/\/api\/v1\/me$/);
    expect(getInit?.credentials).toBe("include");
    expect((getInit?.headers as Headers).get("Accept")).toBe(
      "application/json",
    );

    await apiPost("/api/v1/x", { scope: "ingestion" });
    const [, postInit] = calls[1];
    expect(postInit?.method).toBe("POST");
    expect(postInit?.body).toBe('{"scope":"ingestion"}');
    expect((postInit?.headers as Headers).get("Content-Type")).toBe(
      "application/json",
    );
  });

  it("throws ApiError with a plain sentence on HTTP failures", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_ORIGIN", "http://backend.test");
    stubApi({
      "GET /api/v1/me": () => ({
        status: 401,
        body: { detail: "not authenticated" },
      }),
    });
    await expect(apiGet("/api/v1/me")).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
      message: "Your session has ended. Sign in again.",
    });
  });

  it("maps network failures to ApiError status 0", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("failed to fetch");
      }),
    );
    await expect(apiGet("/api/v1/me")).rejects.toEqual(
      expect.objectContaining({ status: 0 }),
    );
    await expect(apiGet("/api/v1/me")).rejects.toBeInstanceOf(ApiError);
  });
});
