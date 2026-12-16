"use client";

import { useCallback, useEffect, useState } from "react";
import { apiGet, ApiError } from "./http";

export interface ApiState<T> {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => void;
}

interface Loaded<T> {
  path: string;
  nonce: number;
  data: T | null;
  error: string | null;
}

/** GET a tenant path when `path` is non-null; null stays idle. */
export function useApi<T>(path: string | null): ApiState<T> {
  const [nonce, setNonce] = useState(0);
  const [loaded, setLoaded] = useState<Loaded<T> | null>(null);

  useEffect(() => {
    if (path === null) return;
    let active = true;
    apiGet<T>(path)
      .then((payload) => {
        if (!active) return;
        setLoaded({ path, nonce, data: payload, error: null });
      })
      .catch((reason: unknown) => {
        if (!active) return;
        const message =
          reason instanceof ApiError
            ? reason.message
            : "Request failed unexpectedly.";
        setLoaded({ path, nonce, data: null, error: message });
      });
    return () => {
      active = false;
    };
  }, [path, nonce]);

  const reload = useCallback(() => setNonce((value) => value + 1), []);
  const fresh =
    loaded !== null && loaded.path === path && loaded.nonce === nonce;
  return {
    data: fresh ? loaded.data : null,
    error: fresh ? loaded.error : null,
    loading: path !== null && !fresh,
    reload,
  };
}
