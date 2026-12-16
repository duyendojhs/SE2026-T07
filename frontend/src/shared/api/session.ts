"use client";

import { useCallback, useEffect, useState } from "react";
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
  state: SessionState;
}

export function useMe(): SessionResult {
  const [nonce, setNonce] = useState(0);
  const [loaded, setLoaded] = useState<LoadedSession | null>(null);

  useEffect(() => {
    let active = true;
    apiGet<MePayload>("/api/v1/me")
      .then((me) => {
        if (!active) return;
        if (!me.authorized || !me.tenant_slug) {
          setLoaded({ nonce, state: { status: "not-authorized", me } });
          return;
        }
        setLoaded({
          nonce,
          state: {
            status: "ready",
            me: { ...me, tenant_slug: me.tenant_slug },
          },
        });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        if (reason instanceof ApiError && reason.status === 401) {
          setLoaded({ nonce, state: { status: "unauthorized" } });
          return;
        }
        const message =
          reason instanceof ApiError ? reason.message : "Session check failed.";
        setLoaded({ nonce, state: { status: "error", message } });
      });
    return () => {
      active = false;
    };
  }, [nonce]);

  const reload = useCallback(() => setNonce((value) => value + 1), []);
  const state =
    loaded !== null && loaded.nonce === nonce ? loaded.state : LOADING;
  return { state, reload };
}
