import { useEffect, useRef, useState } from "react";
import { ApiError, apiGet, apiPost } from "@/shared/api/http";
import type { Finding } from "@/shared/api/types";

interface Answers {
  /** The list these answers belong to; a new list makes them stale. */
  source: Finding[] | null;
  findings: Record<string, Finding>;
  errors: Record<string, string>;
}

/** Acknowledging from the list. The server's answer decides what is shown. */
export function useAcknowledge(slug: string, list: Finding[] | null) {
  const [answers, setAnswers] = useState<Answers>({
    source: null,
    findings: {},
    errors: {},
  });
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [message, setMessage] = useState("");
  const inFlight = useRef(new Set<string>());
  const active = useRef(true);
  const current = answers.source === list;

  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);

  function record(id: string, finding?: Finding, error = ""): void {
    setAnswers((previous) => {
      const same = previous.source === list;
      const findings = same ? { ...previous.findings } : {};
      if (finding) findings[id] = finding;
      return {
        source: list,
        findings,
        errors: { ...(same ? previous.errors : {}), [id]: error },
      };
    });
  }

  async function acknowledge(id: string): Promise<Finding | null> {
    if (inFlight.current.has(id)) return null;
    inFlight.current.add(id);
    setBusy((previous) => ({ ...previous, [id]: true }));
    record(id);
    setMessage("Acknowledging finding…");
    const path = `/api/v1/tenants/${slug}/findings/${id}`;
    try {
      const updated = await apiPost<Finding>(`${path}/acknowledge`);
      if (!active.current) return null;
      if (updated?.id !== id || updated.status !== "acknowledged") {
        setMessage("");
        record(id, undefined, "Could not confirm finding acknowledgement.");
        return null;
      }
      record(id, updated);
      setMessage("Finding acknowledged.");
      return updated;
    } catch (reason) {
      if (!active.current) return null;
      setMessage("");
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
    message,
    errors: current ? answers.errors : {},
    latest: (finding: Finding): Finding =>
      (current && answers.findings[finding.id]) || finding,
  };
}
