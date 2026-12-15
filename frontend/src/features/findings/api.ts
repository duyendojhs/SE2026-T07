import { parseFinding, parseFindings, parseSession } from "./contract";
import type { Finding, Session, Severity } from "./contract";

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export function createFindingsApi(
  origin: string,
  request: typeof fetch = fetch,
) {
  const base = new URL(origin);
  if (
    !/^https?:$/.test(base.protocol) ||
    base.pathname !== "/" ||
    base.search ||
    base.hash ||
    base.username ||
    base.password
  ) {
    throw new Error("Invalid API origin");
  }
  async function json(
    path: string,
    method: "GET" | "POST" = "GET",
    signal?: AbortSignal,
  ): Promise<unknown> {
    const response = await request(new URL(path, base), {
      method,
      credentials: "include",
      cache: "no-store",
      signal,
    });
    if (!response.ok)
      throw new ApiError(
        response.status,
        `Request failed (${response.status})`,
      );
    try {
      return await response.json();
    } catch {
      throw new Error("Invalid JSON response");
    }
  }
  const path = (slug: string) =>
    `/api/v1/tenants/${encodeURIComponent(slug)}/findings`;
  return {
    session: async (signal?: AbortSignal): Promise<Session> =>
      parseSession(await json("/api/v1/me", "GET", signal)),
    list: async (
      slug: string,
      filters: { status?: string; severity?: Severity },
      signal?: AbortSignal,
    ): Promise<Finding[]> => {
      const query = new URLSearchParams();
      if (filters.status) query.set("status", filters.status);
      if (filters.severity) query.set("severity", filters.severity);
      const suffix = query.size ? `?${query}` : "";
      return parseFindings(await json(`${path(slug)}${suffix}`, "GET", signal));
    },
    detail: async (
      slug: string,
      id: string,
      signal?: AbortSignal,
    ): Promise<Finding> =>
      parseFinding(
        await json(`${path(slug)}/${encodeURIComponent(id)}`, "GET", signal),
      ),
    acknowledge: async (slug: string, id: string): Promise<Finding> =>
      parseFinding(
        await json(
          `${path(slug)}/${encodeURIComponent(id)}/acknowledge`,
          "POST",
        ),
      ),
  };
}

export function configuredFindingsApi() {
  const origin = process.env.NEXT_PUBLIC_FINDINGS_API_ORIGIN;
  if (!origin) throw new Error("Findings API origin is not configured");
  return createFindingsApi(origin);
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "Sign in to view findings.";
    if (error.status === 403)
      return "You do not have access to this workspace.";
    if (error.status === 404) return "Finding not found.";
  }
  return "Findings are unavailable. Please try again.";
}
