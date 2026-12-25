import { useEffect, useRef, useState } from "react";
import { ApiError, apiGet, apiPost } from "@/shared/api/http";
import type { Finding } from "@/shared/api/types";

/** Text that belongs to the list on screen when it was written. */
interface Said<T> {
  source: Finding[] | null;
  value: T;
}

/** Acknowledging from the list. The server's answer decides what is shown. */
export function useAcknowledge(slug: string, list: Finding[] | null) {
  // What the server answered. It holds for every list that shows the finding.
  const [answered, setAnswered] = useState<Record<string, Finding>>({});
  const [errors, setErrors] = useState<Said<Record<string, string>>>({
    source: null,
    value: {},
  });
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [message, setMessage] = useState<Said<string>>({
    source: null,
    value: "",
  });
  const inFlight = useRef(new Set<string>());
  const active = useRef(true);
  // The list on screen now; an answer may arrive after it has changed.
  const shown = useRef(list);

  useEffect(() => {
    shown.current = list;
  }, [list]);

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);

  // Said only while its list is on screen, so it never hides a new count.
  function say(value: string): void {
    setMessage({ source: shown.current, value });
  }

  function record(id: string, finding?: Finding, error = ""): void {
    if (finding) {
      setAnswered((previous) => ({ ...previous, [id]: finding }));
    }
    const source = shown.current;
    setErrors((previous) => ({
      source,
      value: {
        ...(previous.source === source ? previous.value : {}),
        [id]: error,
      },
    }));
  }

  async function acknowledge(id: string): Promise<Finding | null> {
    if (inFlight.current.has(id)) return null;
    inFlight.current.add(id);
    setBusy((previous) => ({ ...previous, [id]: true }));
    record(id);
    say("Acknowledging finding…");
    const path = `/api/v1/tenants/${slug}/findings/${id}`;
    try {
      const updated = await apiPost<Finding>(`${path}/acknowledge`);
      if (!active.current) return null;
      if (updated?.id !== id || updated.status !== "acknowledged") {
        say("");
        record(id, undefined, "Could not confirm finding acknowledgement.");
        return null;
      }
      record(id, updated);
      say("Finding acknowledged.");
      return updated;
    } catch (reason) {
      if (!active.current) return null;
      say("");
      const error =
        reason instanceof ApiError
          ? reason.message
          : "Could not acknowledge finding.";
      // Resolved in the meantime: show what the server has now.
      const latest =
        reason instanceof ApiError && reason.status === 409
          ? await apiGet<Finding>(path).catch(() => undefined)
          : undefined;
      if (active.current) record(id, latest, error);
      return latest ?? null;
    } finally {
      inFlight.current.delete(id);
      if (active.current) {
        setBusy((previous) => ({ ...previous, [id]: false }));
      }
    }
  }

  return {
    acknowledge,
    busy,
    message: message.source === list ? message.value : "",
    errors: errors.source === list ? errors.value : {},
    // A list that already says resolved or acknowledged is newer.
    latest: (finding: Finding): Finding =>
      (finding.status === "open" && answered[finding.id]) || finding,
  };
}
