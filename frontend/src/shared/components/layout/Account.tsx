"use client";

import { useRef, useState } from "react";
import { apiGet, ApiError, apiUrl } from "@/shared/api/http";
import { useMe } from "@/shared/api/session";

/** True only when /me confirms that the session is gone. */
async function endSession(): Promise<boolean> {
  // The answer is a redirect. Following it would repeat the POST to the
  // frontend, so it is left alone and /me tells whether the cookie is gone.
  try {
    await fetch(apiUrl("/api/v1/auth/logout"), {
      method: "POST",
      credentials: "include",
      redirect: "manual",
    });
  } catch {
    // The cookie may be gone although the answer was lost.
  }
  try {
    await apiGet("/api/v1/me");
    return false;
  } catch (reason: unknown) {
    return reason instanceof ApiError && reason.status === 401;
  }
}

/** The signed-in account. Nothing while it is unknown or signed out. */
export function Account(): React.JSX.Element | null {
  const { state } = useMe();
  const [signingOut, setSigningOut] = useState(false);
  const [failed, setFailed] = useState(false);
  const inFlightRef = useRef(false);
  if (state.status !== "ready" && state.status !== "not-authorized")
    return null;
  const { login, role } = state.me;

  async function signOut(): Promise<void> {
    if (inFlightRef.current) return;
    inFlightRef.current = true;
    setSigningOut(true);
    setFailed(false);
    if (await endSession()) {
      // A new document, so that nothing of the old session stays in memory.
      window.location.replace("/login");
      return;
    }
    inFlightRef.current = false;
    setSigningOut(false);
    setFailed(true);
  }

  return (
    <>
      <div className="ml-auto flex max-w-full items-center gap-3">
        <p className="min-w-0 text-right text-sm leading-tight">
          <span className="sr-only">Signed in as </span>
          <span className="block font-semibold [overflow-wrap:anywhere]">
            {login}
          </span>
          <span className="muted block">{role}</span>
        </p>
        <button
          type="button"
          aria-disabled={signingOut || undefined}
          onClick={() => void signOut()}
          className="shrink-0 rounded border border-[var(--border)] px-3 py-2 text-sm aria-disabled:opacity-50"
        >
          {signingOut ? "Signing out…" : "Sign out"}
        </button>
      </div>
      {failed ? (
        <p role="alert" className="w-full text-right text-sm">
          Could not sign out. You may still be signed in.
        </p>
      ) : null}
    </>
  );
}
