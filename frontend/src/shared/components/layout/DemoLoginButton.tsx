"use client";

import { useEffect, useState } from "react";
import { ApiError, apiGet, apiPost } from "@/shared/api/http";

export function DemoLoginButton({
  onSuccess,
}: {
  onSuccess?: () => void;
}): React.JSX.Element | null {
  const [demoMode, setDemoMode] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    apiGet<{ demo_mode?: boolean }>("/api/v1/auth/mode")
      .then((payload) => {
        if (active && payload.demo_mode === true) setDemoMode(true);
      })
      .catch(() => {
        // Default to false silently if endpoint is disabled, mocked, or unreachable.
      });
    return () => {
      active = false;
    };
  }, []);

  if (!demoMode) return null;

  const enterDemo = async (): Promise<void> => {
    setSubmitting(true);
    setError(null);
    try {
      await apiPost("/api/v1/auth/demo");
      if (onSuccess) onSuccess();
      else {
        // Full navigation ensures fresh workspace load with the new session cookie.
        // eslint-disable-next-line @next/next/no-location-assign-relative-destination
        window.location.assign("/");
      }
    } catch (reason: unknown) {
      setError(
        reason instanceof ApiError
          ? reason.message
          : "Could not start demo workspace.",
      );
      setSubmitting(false);
    }
  };

  return (
    <div className="mt-4">
      <button
        type="button"
        disabled={submitting}
        onClick={enterDemo}
        className="rounded border border-[var(--border)] bg-[var(--surface)] px-4 py-2 font-semibold disabled:opacity-60"
      >
        {submitting
          ? "Entering demo workspace…"
          : "Enter Demo Workspace (Synthetic Data)"}
      </button>
      {error ? (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      ) : null}
    </div>
  );
}
