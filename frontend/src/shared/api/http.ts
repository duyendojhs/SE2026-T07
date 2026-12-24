export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/**
 * Public backend origin: prefers runtime <meta name="gpc-api-origin"> in the
 * browser (or process.env.API_ORIGIN during SSR), then build-time env vars,
 * and finally localhost.
 */
export function apiOrigin(): string {
  const runtimeOrigin =
    typeof document !== "undefined"
      ? document
          .querySelector('meta[name="gpc-api-origin"]')
          ?.getAttribute("content")
          ?.trim()
      : process.env.API_ORIGIN?.trim();
  const configured =
    runtimeOrigin ||
    process.env.NEXT_PUBLIC_API_ORIGIN ||
    process.env.NEXT_PUBLIC_FINDINGS_API_ORIGIN ||
    "http://localhost:8000";
  return configured.replace(/\/+$/, "");
}

export function apiUrl(path: string): string {
  return `${apiOrigin()}${path.startsWith("/") ? path : `/${path}`}`;
}

function detailFrom(body: unknown, fallback: string): string {
  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.length > 0) return detail;
  }
  return fallback;
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(apiUrl(path), {
      ...init,
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiError(0, "Network error: the backend could not be reached.");
  }
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new ApiError(
      response.status,
      detailFrom(body, `Request failed with status ${response.status}`),
    );
  }
  return (await response.json()) as T;
}

export function apiGet<T>(path: string): Promise<T> {
  return apiFetch<T>(path, { method: "GET" });
}

export function apiPost<T>(path: string, body?: unknown): Promise<T> {
  return apiFetch<T>(path, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}
