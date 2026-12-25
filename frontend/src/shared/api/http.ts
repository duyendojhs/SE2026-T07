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

// Server text that is written for the person reading it. Everything else the
// API says is for developers. Source: backend/app/api/findings.py.
const USER_DETAILS = new Set(["This finding is already resolved."]);

const UNREACHABLE =
  "The server could not be reached. Check your connection and try again.";

/** What happened and what to do, for an answer with this status. */
export function failureSentence(status: number): string {
  if (status === 0) return UNREACHABLE;
  if (status === 401) return "Your session has ended. Sign in again.";
  if (status === 403)
    return "You do not have access to this. Ask a team owner for access.";
  if (status === 404)
    return "This could not be found. It may have been removed; reload the page.";
  if (status === 409)
    return "This was changed in the meantime. Reload the page and try again.";
  if (status === 400 || status === 422)
    return "The server did not accept these details. Check them and try again.";
  if (status === 429) return "Too many requests. Wait a minute and try again.";
  if (status >= 500) return "The server had a problem. Try again in a moment.";
  return "That did not work. Try again.";
}

function messageFrom(body: unknown, status: number): string {
  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === "string" && USER_DETAILS.has(detail)) return detail;
  }
  return failureSentence(status);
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
    throw new ApiError(0, UNREACHABLE);
  }
  if (!response.ok) {
    let body: unknown = null;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw new ApiError(response.status, messageFrom(body, response.status));
  }
  // An empty answer has nothing to read.
  if (
    response.status === 204 ||
    response.headers?.get("content-length") === "0"
  ) {
    return undefined as T;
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
