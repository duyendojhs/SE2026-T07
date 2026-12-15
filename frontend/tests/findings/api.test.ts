import { describe, expect, it, vi } from "vitest";
import { ApiError, createFindingsApi } from "@/features/findings/api";

describe("Findings REST adapter", () => {
  it("uses session tenant, combined filters, and credentials", async () => {
    const request = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ tenant_slug: "synthetic-team", role: "member" }),
        ),
      )
      .mockResolvedValueOnce(new Response("[]"));
    const api = createFindingsApi("http://localhost:8787", request);
    const session = await api.session();
    expect(
      await api.list(session.tenant_slug, {
        status: "open",
        severity: "warning",
      }),
    ).toEqual([]);
    const [url, options] = request.mock.calls[1];
    expect(String(url)).toBe(
      "http://localhost:8787/api/v1/tenants/synthetic-team/findings?status=open&severity=warning",
    );
    expect(options.credentials).toBe("include");
    expect(options.cache).toBe("no-store");
  });
  it("posts without a body and preserves authorization failures", async () => {
    const request = vi
      .fn()
      .mockResolvedValue(new Response("{}", { status: 403 }));
    const api = createFindingsApi("http://localhost:8787", request);
    await expect(api.acknowledge("synthetic-team", "1")).rejects.toBeInstanceOf(
      ApiError,
    );
    expect(request.mock.calls[0][1]).toMatchObject({
      method: "POST",
      credentials: "include",
    });
    expect(request.mock.calls[0][1].body).toBeUndefined();
  });
});
