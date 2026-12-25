import { ApiError, apiPost } from "./http";
import type { Finding } from "./types";

function isFinding(value: unknown): value is Finding {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Partial<Finding>;
  return (
    typeof candidate.id === "string" &&
    typeof candidate.status === "string" &&
    typeof candidate.title === "string" &&
    typeof candidate.metrics === "object" &&
    candidate.metrics !== null &&
    Array.isArray(candidate.evidence_links)
  );
}

/** Null when the answer does not show this finding as acknowledged. */
export async function acknowledgeFinding(
  slug: string,
  id: string,
): Promise<Finding | null> {
  const updated = await apiPost<Finding>(
    `/api/v1/tenants/${slug}/findings/${id}/acknowledge`,
  );
  return isFinding(updated) &&
    updated.id === id &&
    updated.status === "acknowledged"
    ? updated
    : null;
}

export function acknowledgeError(reason: unknown): string {
  return reason instanceof ApiError
    ? reason.message
    : "Could not acknowledge finding.";
}
