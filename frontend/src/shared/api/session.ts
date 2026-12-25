"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { apiGet, ApiError } from "./http";
import type { MePayload } from "./types";

export type SessionState =
  | { status: "loading" }
  | { status: "unauthorized" }
  | { status: "not-authorized"; me: MePayload }
  | { status: "ready"; me: MePayload & { tenant_slug: string } }
  | { status: "error"; message: string };

export interface SessionResult {
  state: SessionState;
  reload: () => void;
}

const LOADING: SessionState = { status: "loading" };

interface LoadedSession {
  nonce: number;
  visit: string;
  state: SessionState;
}

/** The session the application frame holds for everything inside it. */
export const SessionContext = createContext<SessionResult | null>(null);

/** The shared session, or an own one outside the application frame. */
export function useMe(): SessionResult {
  const shared = useContext(SessionContext);
  const own = useSessionRequest("", shared === null);
  return shared ?? own;
}

/**
 * Asks /me again when `visit` changes. A workspace that was ready stays on
 * screen until the answer is here.
 */
export function useSessionRequest(
  visit: string,
  enabled = true,
): SessionResult {
  const [nonce, setNonce] = useState(0);
  const [loaded, setLoaded] = useState<LoadedSession | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    apiGet<MePayload>("/api/v1/me")
      .then((me) => {
        if (!active) return;
        if (!me.authorized || !me.tenant_slug) {
          setLoaded({ nonce, visit, state: { status: "not-authorized", me } });
          return;
        }
        setLoaded({
          nonce,
          visit,
          state: {
            status: "ready",
            me: { ...me, tenant_slug: me.tenant_slug },
          },
        });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        if (reason instanceof ApiError && reason.status === 401) {
          setLoaded({ nonce, visit, state: { status: "unauthorized" } });
          return;
        }
        // The API's own words ("Database unavailable") help nobody here.
        const message =
          reason instanceof ApiError && reason.status === 0
            ? "The server could not be reached. Check your connection, then retry."
            : "Your workspace could not be opened. Retry in a moment; if it keeps failing, tell your workspace owner.";
        setLoaded({ nonce, visit, state: { status: "error", message } });
      });
    return () => {
      active = false;
    };
  }, [nonce, visit, enabled]);

  const reload = useCallback(() => setNonce((value) => value + 1), []);
  const state =
    loaded !== null &&
    loaded.nonce === nonce &&
    (loaded.visit === visit || loaded.state.status === "ready")
      ? loaded.state
      : LOADING;
  return { state, reload };
}
