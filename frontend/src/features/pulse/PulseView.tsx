"use client";

import { useEffect, useMemo, useState } from "react";
import { apiGet } from "@/shared/api/http";
import type { ConsentsPayload, PerceptionGapPayload } from "@/shared/api/types";
import { useApi } from "@/shared/api/useApi";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import {
  buildPriorWeekStarts,
  buildPulseTrendWeeks,
  evaluatePulseAggregate,
  PULSE_TREND_WEEKS,
  type PulseTrendWeekInput,
} from "./aggregate";
import { PulseComparisonPanel } from "./PulseComparisonPanel";
import { PulseSurveyForm, type PulseConsentState } from "./PulseSurveyForm";
import { PulseTrendPanel } from "./PulseTrendPanel";

interface LoadedHistory {
  key: string;
  entries: PulseTrendWeekInput[];
}

function PulseContent({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const canSubmit = role === "owner" || role === "member";
  const aggregateApi = useApi<unknown>(
    `/api/v1/tenants/${slug}/pulse/aggregate`,
  );
  const perceptionGapApi = useApi<PerceptionGapPayload>(
    `/api/v1/tenants/${slug}/pulse/perception-gap`,
  );
  const consentsApi = useApi<ConsentsPayload>(
    canSubmit ? `/api/v1/tenants/${slug}/me/consents` : null,
  );
  const [historyNonce, setHistoryNonce] = useState(0);
  const [loadedHistory, setLoadedHistory] = useState<LoadedHistory | null>(
    null,
  );

  const currentEvaluated = useMemo(() => {
    if (aggregateApi.loading || aggregateApi.error) return null;
    const evaluated = evaluatePulseAggregate(aggregateApi.data);
    return evaluated.status === "invalid" ? null : evaluated;
  }, [aggregateApi.data, aggregateApi.error, aggregateApi.loading]);

  const currentWeekStart = currentEvaluated?.weekStart ?? null;
  const priorWeeks = useMemo(
    () =>
      currentWeekStart
        ? buildPriorWeekStarts(currentWeekStart, PULSE_TREND_WEEKS).slice(0, -1)
        : [],
    [currentWeekStart],
  );
  const historyKey = currentWeekStart
    ? `${slug}:${currentWeekStart}:${historyNonce}`
    : null;

  useEffect(() => {
    if (!currentWeekStart || !historyKey || priorWeeks.length === 0) return;
    let active = true;
    Promise.all(
      priorWeeks.map(async (weekStart): Promise<PulseTrendWeekInput> => {
        try {
          const raw = await apiGet<unknown>(
            `/api/v1/tenants/${slug}/pulse/aggregate?week_start=${encodeURIComponent(weekStart)}`,
          );
          return { weekStart, raw };
        } catch {
          return { weekStart, failed: true };
        }
      }),
    ).then((entries) => {
      if (!active) return;
      setLoadedHistory({ key: historyKey, entries });
    });
    return () => {
      active = false;
    };
  }, [currentWeekStart, historyKey, priorWeeks, slug]);

  const historyReady = historyKey !== null && loadedHistory?.key === historyKey;
  const trendLoading =
    aggregateApi.loading || (currentWeekStart !== null && !historyReady);

  const trendWeeks = useMemo(() => {
    if (!currentWeekStart || !historyReady || !loadedHistory) return [];
    return buildPulseTrendWeeks([
      ...loadedHistory.entries,
      { weekStart: currentWeekStart, raw: aggregateApi.data },
    ]);
  }, [aggregateApi.data, currentWeekStart, historyReady, loadedHistory]);

  const handleRefreshAll = (): void => {
    aggregateApi.reload();
    perceptionGapApi.reload();
    setHistoryNonce((value) => value + 1);
  };

  let pulseConsent: PulseConsentState;
  if (!canSubmit) {
    pulseConsent = "not_granted";
  } else if (consentsApi.error) {
    pulseConsent = "error";
  } else if (consentsApi.data) {
    const pulseScope = consentsApi.data.scopes.find(
      (scope) => scope.scope === "pulse",
    );
    pulseConsent = pulseScope?.granted === true ? "granted" : "not_granted";
  } else {
    pulseConsent = "loading";
  }

  return (
    <div className="space-y-6">
      <PulseComparisonPanel
        data={aggregateApi.data}
        loading={aggregateApi.loading}
        error={aggregateApi.error}
        onRetry={handleRefreshAll}
        gapData={perceptionGapApi.data}
        gapLoading={perceptionGapApi.loading}
        gapError={perceptionGapApi.error}
        onRetryGap={perceptionGapApi.reload}
      />
      <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
        <PulseTrendPanel
          weeks={trendWeeks}
          loading={trendLoading}
          onRetry={handleRefreshAll}
        />
        <PulseSurveyForm
          slug={slug}
          role={role}
          pulseConsent={pulseConsent}
          onRetryConsent={consentsApi.reload}
          onSubmitted={handleRefreshAll}
        />
      </div>
    </div>
  );
}

export function PulseView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => {
        const identityKey = JSON.stringify([
          slug,
          me.github_id,
          me.member_id,
          me.login,
          me.role,
        ]);
        return <PulseContent key={identityKey} slug={slug} role={me.role} />;
      }}
    </RequireTenant>
  );
}
