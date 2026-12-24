import { vi } from "vitest";

export interface MockResult {
  status?: number;
  body: unknown;
  headers?: Record<string, string>;
}

export type MockHandler = (
  init?: RequestInit,
) => MockResult | Promise<MockResult>;

export const ME_READY = {
  github_id: 42,
  login: "team-member",
  tenant_slug: "acme",
  role: "owner",
  member_id: "member-1",
  authorized: true,
};

/**
 * Stub global fetch with a small route table keyed by "METHOD /path".
 * Query strings are ignored when matching.
 */
export interface FetchMockHandle {
  mock: { calls: Array<[RequestInfo | URL, RequestInit | undefined]> };
}

export function stubApi(routes: Record<string, MockHandler>): FetchMockHandle {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
      const raw =
        typeof input === "string"
          ? input
          : input instanceof URL
            ? input.toString()
            : input.url;
      const parsed = new URL(raw);
      const method = (init?.method ?? "GET").toUpperCase();
      const key = `${method} ${parsed.pathname}`;
      const handler = routes[key];
      if (!handler) {
        const missing: MockResult = {
          status: 404,
          body: { detail: `unmocked ${key}` },
        };
        const status = missing.status ?? 404;
        return {
          ok: false,
          status,
          json: async () => missing.body,
        } as Response;
      }
      const result = await handler(init);
      const status = result.status ?? 200;
      const responseHeaders = new Headers(result.headers);
      return {
        ok: status >= 200 && status < 300,
        status,
        headers: responseHeaders,
        json: async () => result.body,
        blob: async () =>
          new Blob(
            [
              typeof result.body === "string"
                ? result.body
                : JSON.stringify(result.body),
            ],
            {
              type: responseHeaders.get("Content-Type") ?? "application/json",
            },
          ),
      } as Response;
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock as unknown as FetchMockHandle;
}

export function jsonBody(init?: RequestInit): unknown {
  if (!init?.body || typeof init.body !== "string") return null;
  return JSON.parse(init.body);
}
