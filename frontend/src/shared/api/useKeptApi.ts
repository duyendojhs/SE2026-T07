"use client";

import { useState } from "react";
import { useApi } from "./useApi";

/**
 * useApi drops its data while it reloads. This keeps the last answer, so a
 * reload or another time window does not replace what the reader is looking at.
 * Key the component by tenant: the kept answer belongs to one.
 */
export function useKeptApi<T>(path: string) {
  const { data, error, loading, reload } = useApi<T>(path);
  const [lastData, setLastData] = useState<T | null>(null);
  const [lastError, setLastError] = useState<string | null>(null);
  if (data !== null && data !== lastData) setLastData(data);
  if (!loading && error !== lastError) setLastError(error);
  const shown = data ?? lastData;
  return {
    data: shown,
    error: loading ? lastError : error,
    loading: loading && shown === null,
    reloading: loading,
    reload,
  };
}
