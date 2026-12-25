"use client";

import { useEffect, useState } from "react";
import { ApiError, apiGet, apiPost } from "@/shared/api/http";
import { Button } from "@/shared/components/ui/Button";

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
      <Button type="button" disabled={submitting} onClick={enterDemo}>
        {submitting
          ? "Entering demo workspace…"
          : "Enter Demo Workspace (Synthetic Data)"}
      </Button>
      {error ? (
        <p role="alert" className="mt-2 text-sm text-[var(--danger-text)]">
          {error}
        </p>
      ) : null}
    </div>
  );
}
