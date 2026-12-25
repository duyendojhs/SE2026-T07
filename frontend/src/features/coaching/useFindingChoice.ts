import { useSearchParams } from "next/navigation";
import { useApi } from "@/shared/api/useApi";
import type { Finding } from "@/shared/api/types";
import { findingSubject } from "@/shared/lib/format";

const UUID_PATTERN =
  /^([0-9a-f]{32}|[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12})$/i;

export function findingLabel(finding: Finding): string {
  return [finding.title, findingSubject(finding.evidence)]
    .filter(Boolean)
    .join(" · ");
}

/** Open and acknowledged findings, asked for only while the form shows them. */
export function useFindingList(slug: string, wanted: boolean) {
  const base = `/api/v1/tenants/${slug}/findings?status=`;
  const open = useApi<Finding[]>(wanted ? `${base}open` : null);
  const acknowledged = useApi<Finding[]>(wanted ? `${base}acknowledged` : null);
  return {
    findings: [...(open.data ?? []), ...(acknowledged.data ?? [])],
    loading: open.loading || acknowledged.loading,
    error: open.error ?? acknowledged.error,
    reload(): void {
      open.reload();
      acknowledged.reload();
    },
  };
}

/**
 * The finding named by `?finding=`. Only the ID is taken from the address; the
 * API says whether it exists here and what its status is.
 */
export function useLinkedFinding(slug: string, enabled: boolean) {
  const id = useSearchParams()?.get("finding") ?? null;
  const valid = id !== null && UUID_PATTERN.test(id);
  const { data, error, errorStatus, loading, reload } = useApi<Finding>(
    enabled && valid ? `/api/v1/tenants/${slug}/findings/${id}` : null,
  );
  const found = data && data.status !== "resolved" ? data : null;
  let reason = "";
  let failed = false;
  if (enabled && id !== null) {
    if (!valid || errorStatus === 404 || errorStatus === 422) {
      reason = "The finding from that link is not available";
    } else if (error) {
      reason = "Could not load the finding from that link";
      failed = true;
    } else if (data?.status === "resolved") {
      reason = "The finding from that link is already resolved";
    }
  }
  return {
    finding: enabled ? found : null,
    note: reason ? `${reason}, so none is preselected.` : "",
    failed,
    loading,
    error,
    reload,
  };
}

/** Once used, the link must not choose the finding again after a reload. */
export function forgetLinkedFinding(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("finding")) return;
  url.searchParams.delete("finding");
  window.history.replaceState(null, "", `${url.pathname}${url.search}`);
}
