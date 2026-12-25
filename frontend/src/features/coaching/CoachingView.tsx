"use client";

import Link from "next/link";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type RefObject,
  useId,
} from "react";
import { apiGet, apiPost, ApiError } from "@/shared/api/http";
import { useApi, type ApiState } from "@/shared/api/useApi";
import type {
  AgreementItem,
  AgreementMetricOption,
  InterventionEffectPayload,
  InterventionItem,
} from "@/shared/api/types";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { Panel } from "@/shared/components/ui/Panel";
import { Button } from "@/shared/components/ui/Button";
import { Badge } from "@/shared/components/ui/Badge";
import { customMetricName } from "@/shared/lib/labels";
import type { Finding } from "@/shared/api/types";
import {
  findingLabel,
  forgetLinkedFinding,
  useFindingList,
  useLinkedFinding,
} from "./useFindingChoice";

// The request sends the symbol; people read the words.
const COMPARATORS: Record<string, string> = {
  "<=": "at most",
  ">=": "at least",
  "<": "less than",
  ">": "more than",
  "==": "exactly",
};
const CUSTOM_METRIC_VALUE = "__custom__";
const METRICS_LOADING_ERROR = "The metric list is still loading.";
const FIELD =
  "mt-1 w-full min-w-0 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] px-3 py-2 text-sm";
const FORM =
  "mt-4 space-y-3 rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] p-4";
const ITEM =
  "rounded-lg border border-[var(--border)] bg-[var(--surface-subtle)] p-4";

// The browser's local calendar date; toISOString() would give the UTC one.
function localIsoDate(date: Date = new Date()): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

type Period = "active" | "upcoming" | "historical";

const PERIOD_HEADINGS: Record<Period, string> = {
  active: "Active",
  upcoming: "Upcoming",
  historical: "Historical",
};

function dayBefore(date: string): string {
  const day = new Date(`${date}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() - 1);
  return day.toISOString().slice(0, 10);
}

function agreementPeriod(agreement: AgreementItem, today: string): Period {
  if (agreement.active_from > today) return "upcoming";
  if (agreement.active_to !== null && agreement.active_to < today)
    return "historical";
  return "active";
}

/** A calendar date such as "Nov 1, 2026", as stored, without a time zone. */
function readableDay(date: string): string {
  const day = new Date(`${date}T00:00:00Z`);
  if (Number.isNaN(day.getTime())) return date;
  return new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(day);
}

function formatHours(value: number | null | undefined): string {
  if (value === null || value === undefined) return "n/a";
  return `${value.toFixed(1)} h`;
}

function errorMessage(reason: unknown): string {
  if (!(reason instanceof ApiError)) return "Request failed unexpectedly.";
  // A validation answer lists fields, so there is no sentence to show from it.
  return reason.status === 422
    ? "Some details were not accepted. Check the fields and try again."
    : reason.message;
}

function localTimestamp(value: string): string {
  if (Number.isNaN(Date.parse(value))) return value;
  return new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(new Date(value));
}

// Retry unmounts its own button; put focus somewhere sensible when it settles.
function useRetry(
  { loading, error, reload }: ApiState<unknown>,
  successRef: RefObject<HTMLElement>,
): { retryRef: RefObject<HTMLButtonElement>; retry: () => void } {
  const retryRef = useRef<HTMLButtonElement>(null);
  const pendingRef = useRef(false);
  useEffect(() => {
    if (!pendingRef.current || loading) return;
    pendingRef.current = false;
    if (document.activeElement !== document.body) return;
    (error ? retryRef.current : successRef.current)?.focus();
  }, [loading, error, successRef]);
  function retry(): void {
    pendingRef.current = true;
    reload();
  }
  return { retryRef, retry };
}

function LoadError({
  message,
  buttonRef,
  onRetry,
}: {
  message: string;
  buttonRef: RefObject<HTMLButtonElement>;
  onRetry: () => void;
}): React.JSX.Element {
  return (
    <div className="mt-4">
      <p role="alert" className="text-sm text-[var(--danger-text)]">
        {message}
      </p>
      <Button ref={buttonRef} type="button" onClick={onRetry} className="mt-2">
        Retry
      </Button>
    </div>
  );
}

function CardHeader({
  title,
  headingRef,
  action,
  open,
  toggleRef,
  onToggle,
  children,
}: {
  title: string;
  headingRef: RefObject<HTMLHeadingElement>;
  /** Null for a role that cannot add anything. */
  action: string | null;
  open: boolean;
  toggleRef: RefObject<HTMLButtonElement>;
  onToggle: () => void;
  children: React.ReactNode;
}): React.JSX.Element {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0 flex-1">
        <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
          {title}
        </h2>
        <p className="muted mt-1 text-sm">{children}</p>
      </div>
      {action ? (
        <Button
          ref={toggleRef}
          type="button"
          aria-expanded={open}
          onClick={onToggle}
        >
          {open ? "Close form" : action}
        </Button>
      ) : null}
    </div>
  );
}

function EnforcedBadge({
  enforcedBy,
}: {
  enforcedBy: string | null;
}): React.JSX.Element {
  if (enforcedBy) {
    return <Badge tone="success">Checked automatically</Badge>;
  }
  return <Badge tone="neutral">Recorded only</Badge>;
}

function EffectSummary({
  effect,
  checkedAt,
}: {
  effect: InterventionEffectPayload;
  checkedAt: number;
}): React.JSX.Element {
  if (effect.status === "not_scheduled") {
    return (
      <p className="muted mt-2 text-sm" data-testid="effect-result">
        Not scheduled. Record a new intervention with a planned date to compare
        the {effect.window_days}-day before/after windows.
      </p>
    );
  }
  if (effect.status === "insufficient_data") {
    return (
      <p
        className="mt-2 text-sm text-[var(--warning-text)]"
        data-testid="effect-result"
      >
        Insufficient data: each {effect.window_days}-day window needs at least{" "}
        {effect.min_n} merged pull requests. Before: {effect.baseline?.n ?? 0},
        after: {effect.post?.n ?? 0}.
      </p>
    );
  }
  const delta = effect.delta_median_hours ?? 0;
  const signedDelta = `${delta > 0 ? "+" : ""}${delta.toFixed(1)} h`;
  // The backend reports "measured" as soon as both sides have enough PRs.
  const windowEnd = effect.planned_at
    ? new Date(Date.parse(effect.planned_at) + effect.window_days * 86_400_000)
    : null;
  return (
    <div
      className="mt-2 rounded border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-sm"
      data-testid="effect-result"
    >
      <p className="font-medium">
        {effect.window_days}-day median cycle time: before{" "}
        {formatHours(effect.baseline?.median_cycle_hours)} (
        {effect.baseline?.n ?? 0} merged pull requests) → after{" "}
        {formatHours(effect.post?.median_cycle_hours)} ({effect.post?.n ?? 0}{" "}
        merged pull requests)
      </p>
      <p className="muted mt-1">
        Change:{" "}
        <span className="font-semibold text-[var(--foreground)]">
          {signedDelta}
        </span>
      </p>
      {windowEnd && checkedAt < windowEnd.getTime() ? (
        <p className="mt-1 text-[var(--warning-text)]">
          Provisional: the {effect.window_days}-day window ends{" "}
          {readableDay(localIsoDate(windowEnd))}.
        </p>
      ) : null}
    </div>
  );
}

function AgreementRow({
  agreement,
  period,
  metric,
}: {
  agreement: AgreementItem;
  period: Period;
  metric: AgreementMetricOption | undefined;
}): React.JSX.Element {
  return (
    <li className={ITEM}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-semibold break-words [overflow-wrap:anywhere]">
            {agreement.name}
          </p>
          <p className="muted mt-1 text-sm break-words [overflow-wrap:anywhere]">
            {metric
              ? `${metric.label} ${COMPARATORS[agreement.comparator] ?? agreement.comparator} ${agreement.target} ${metric.unit}`
              : `${customMetricName(agreement.metric_key)} ${COMPARATORS[agreement.comparator] ?? agreement.comparator} ${agreement.target}`}
          </p>
          <p className="muted mt-1 text-xs">
            {period === "upcoming"
              ? `Starts ${readableDay(agreement.active_from)}${agreement.active_to ? `, ends ${readableDay(agreement.active_to)}` : ""}`
              : agreement.active_to
                ? `Active ${readableDay(agreement.active_from)} to ${readableDay(agreement.active_to)}`
                : `Active since ${readableDay(agreement.active_from)}`}
            {period === "historical" ? " (historical)" : ""}
          </p>
        </div>
        <EnforcedBadge enforcedBy={agreement.enforced_by} />
      </div>
    </li>
  );
}

function AgreementsSection({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const isOwner = role === "owner";
  const agreementsApi = useApi<AgreementItem[]>(
    `/api/v1/tenants/${slug}/agreements`,
  );
  const metricsApi = useApi<AgreementMetricOption[]>(
    `/api/v1/tenants/${slug}/agreements/metrics`,
  );

  const headingRef = useRef<HTMLHeadingElement>(null);
  const metricRef = useRef<HTMLSelectElement>(null);
  const { retryRef: listRetryRef, retry: retryList } = useRetry(
    agreementsApi,
    headingRef,
  );
  const { retryRef: metricsRetryRef, retry: retryMetrics } = useRetry(
    metricsApi,
    metricRef,
  );

  const [name, setName] = useState("");
  const [selectedMetric, setSelectedMetric] = useState("");
  const [customMetricKey, setCustomMetricKey] = useState("");
  const [comparator, setComparator] = useState<string>("<=");
  const [target, setTarget] = useState("48");
  const [activeFrom, setActiveFrom] = useState(() => localIsoDate());
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [saved, setSaved] = useState("");
  const inFlightRef = useRef(false);
  const [formOpen, setFormOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const nameRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (formOpen) nameRef.current?.focus();
  }, [formOpen]);

  const catalog = metricsApi.data ?? [];
  const effectiveSelection =
    selectedMetric ||
    (catalog.length > 0 ? catalog[0].metric_key : CUSTOM_METRIC_VALUE);
  const selectedOption = catalog.find(
    (item) => item.metric_key === effectiveSelection,
  );
  const isCustom = effectiveSelection === CUSTOM_METRIC_VALUE;
  // Until the catalog answers, only a metric the user already chose is shown.
  const showCustomKey = isCustom && !(metricsApi.loading && !selectedMetric);

  function handleMetricChange(nextKey: string): void {
    setSelectedMetric(nextKey);
    const option = catalog.find((item) => item.metric_key === nextKey);
    if (option) {
      setComparator(option.default_comparator);
      setTarget(String(option.default_target));
    }
  }

  const metricKey = isCustom ? customMetricKey.trim() : effectiveSelection;

  // Mirrors create_agreement: only an agreement with the same metric key and no
  // end date is closed, and only by a later start date.
  function replacementNotice(): string {
    // Right after a save the form still shows the metric that was just saved.
    if (!metricKey || metricKey === CUSTOM_METRIC_VALUE || saved) return "";
    if (agreementsApi.loading)
      return "Checking for an agreement this would replace…";
    if (agreementsApi.error)
      return "Could not check whether this replaces an agreement.";
    const open = agreementsApi.data?.find(
      (item) => item.metric_key === metricKey && item.active_to === null,
    );
    // A typed year can run past four digits, which neither Date here nor the
    // string comparison below can handle. Say nothing about such a date; the
    // API refuses it. A `max` would make Chromium turn 20260 into 0260.
    if (!open || !/^\d{4}-\d{2}-\d{2}$/.test(activeFrom)) return "";
    return activeFrom > open.active_from
      ? `Saving ends "${open.name}" (from ${readableDay(open.active_from)}) on ${readableDay(dayBefore(activeFrom))}.`
      : `"${open.name}" for this metric starts on ${readableDay(open.active_from)}. Pick a later start date to replace it.`;
  }

  async function handleSubmit(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (metricsApi.loading && !selectedMetric) {
      setSubmitError(METRICS_LOADING_ERROR);
      return;
    }
    const parsedTarget = Number(target);
    if (inFlightRef.current) return;
    setSaved("");
    if (!name.trim() || !metricKey || Number.isNaN(parsedTarget)) {
      setSubmitError("Enter a name, a metric, and a numeric target.");
      return;
    }
    inFlightRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      await apiPost<AgreementItem>(`/api/v1/tenants/${slug}/agreements`, {
        name: name.trim(),
        metric_key: metricKey,
        comparator,
        target: parsedTarget,
        active_from: activeFrom,
      });
      setSaved(`Agreement "${name.trim()}" saved.`);
      setName("");
      if (isCustom) setCustomMetricKey("");
      agreementsApi.reload();
    } catch (reason: unknown) {
      if (reason instanceof ApiError && reason.status === 409) {
        setSubmitError(
          "This metric already has an agreement that starts on or after this date. Pick a later start date.",
        );
        agreementsApi.reload(); // the list on screen was out of date
      } else {
        setSubmitError(errorMessage(reason));
      }
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  }

  // This one error stops being true when the catalog request settles. Dropping
  // it, not just hiding it, keeps a later retry from bringing it back.
  if (submitError === METRICS_LOADING_ERROR && !metricsApi.loading) {
    setSubmitError(null);
  }

  const agreements = agreementsApi.data ?? [];
  const today = localIsoDate();
  const groups = (["active", "upcoming", "historical"] as const).map(
    (period) => ({
      period,
      items: agreements.filter((a) => agreementPeriod(a, today) === period),
    }),
  );

  return (
    <Panel>
      <CardHeader
        title="Working agreements"
        headingRef={headingRef}
        action={isOwner ? "New agreement" : null}
        open={formOpen}
        toggleRef={toggleRef}
        onToggle={() => {
          setSaved("");
          setFormOpen((value) => !value);
        }}
      >
        Team-level targets, each for a period of dates.
      </CardHeader>

      {isOwner && formOpen ? (
        <form
          onSubmit={handleSubmit}
          onChange={() => {
            setSaved("");
            // A later successful retry must not switch what is being filled in.
            if (metricsApi.error) setSelectedMetric(CUSTOM_METRIC_VALUE);
          }}
          className={FORM}
          aria-label="Create working agreement"
        >
          <div className="space-y-3">
            <label className="block text-sm">
              <span className="font-medium">Agreement name</span>
              <input
                ref={nameRef}
                type="text"
                required
                maxLength={200}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Review PRs within 48 hours"
                className={FIELD}
              />
            </label>
            {metricsApi.loading ? (
              <p role="status" className="muted self-end py-2 text-sm">
                Loading metrics…
              </p>
            ) : metricsApi.error ? (
              <LoadError
                message="Could not load the metric list."
                buttonRef={metricsRetryRef}
                onRetry={retryMetrics}
              />
            ) : (
              <label className="block text-sm">
                <span className="font-medium">Metric</span>
                <select
                  ref={metricRef}
                  value={effectiveSelection}
                  onChange={(e) => handleMetricChange(e.target.value)}
                  className={FIELD}
                >
                  {catalog.map((item) => (
                    <option key={item.metric_key} value={item.metric_key}>
                      {item.label} ({item.unit})
                    </option>
                  ))}
                  <option value={CUSTOM_METRIC_VALUE}>
                    Custom metric (recorded only)
                  </option>
                </select>
              </label>
            )}
          </div>

          {showCustomKey ? (
            <label className="block text-sm">
              <span className="font-medium">Custom metric name</span>
              <input
                type="text"
                required
                maxLength={100}
                value={customMetricKey}
                onChange={(e) => setCustomMetricKey(e.target.value)}
                placeholder="e.g. documentation age in days"
                className={FIELD}
              />
              <span className="muted mt-1 block text-xs">
                Recorded only, not auto-evaluated.
              </span>
            </label>
          ) : selectedOption ? (
            <p className="muted text-xs">
              Unit: {selectedOption.unit} ·{" "}
              {selectedOption.enforced_by
                ? "Checked automatically"
                : "Recorded only, not auto-evaluated."}
            </p>
          ) : null}

          <div className="grid grid-cols-2 gap-3">
            <label className="block text-sm">
              <span className="font-medium">Comparator</span>
              <select
                value={comparator}
                onChange={(e) => setComparator(e.target.value)}
                className={FIELD}
              >
                {Object.entries(COMPARATORS).map(([symbol, words]) => (
                  <option key={symbol} value={symbol}>
                    {words}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-sm">
              <span className="font-medium">Target</span>
              <input
                type="number"
                step="any"
                required
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                className={FIELD}
              />
            </label>
            <label className="col-span-2 block text-sm">
              <span className="font-medium">Active from</span>
              <input
                type="date"
                required
                value={activeFrom}
                aria-describedby="replacement-notice"
                onChange={(e) => setActiveFrom(e.target.value)}
                className={FIELD}
              />
            </label>
          </div>
          <p
            id="replacement-notice"
            aria-live="polite"
            className="text-sm text-[var(--warning-text)] break-words [overflow-wrap:anywhere]"
          >
            {replacementNotice()}
          </p>

          {submitError ? (
            <p role="alert" className="text-sm text-[var(--danger-text)]">
              {submitError}
            </p>
          ) : null}

          <Button type="submit" aria-disabled={submitting} variant="primary">
            {submitting ? "Saving…" : "Create agreement"}
          </Button>
          <p role="status" className="text-sm text-[var(--success-text)]">
            {saved}
          </p>
        </form>
      ) : null}
      {isOwner ? null : (
        <p className="muted mt-3 text-sm">
          Read-only view: only workspace owners can create or update working
          agreements.
        </p>
      )}

      {agreementsApi.loading ? (
        <p role="status" className="muted mt-4 text-sm">
          Loading agreements…
        </p>
      ) : agreementsApi.error ? (
        <LoadError
          message="Could not load working agreements."
          buttonRef={listRetryRef}
          onRetry={retryList}
        />
      ) : agreements.length === 0 ? (
        <p className="muted mt-4 text-sm">
          No working agreements recorded yet.
        </p>
      ) : (
        <div className="mt-5 space-y-5">
          {groups.map(({ period, items }) =>
            period !== "active" && items.length === 0 ? null : (
              <div key={period}>
                <h3 className="text-sm font-semibold uppercase tracking-wide text-[var(--muted)]">
                  {PERIOD_HEADINGS[period]}
                </h3>
                {items.length === 0 ? (
                  <p className="muted mt-2 text-sm">No active agreements.</p>
                ) : (
                  <ul
                    className="mt-2 space-y-2"
                    data-testid={`${period}-agreements`}
                  >
                    {items.map((agreement) => (
                      <AgreementRow
                        key={agreement.id}
                        agreement={agreement}
                        period={period}
                        metric={catalog.find(
                          (item) => item.metric_key === agreement.metric_key,
                        )}
                      />
                    ))}
                  </ul>
                )}
              </div>
            ),
          )}
        </div>
      )}
    </Panel>
  );
}

function InterventionsSection({
  slug,
  role,
}: {
  slug: string;
  role: string | null;
}): React.JSX.Element {
  const canCreate = role === "owner" || role === "member";
  const interventionsApi = useApi<InterventionItem[]>(
    `/api/v1/tenants/${slug}/interventions`,
  );

  const headingRef = useRef<HTMLHeadingElement>(null);
  const { retryRef, retry } = useRetry(interventionsApi, headingRef);

  const [action, setAction] = useState("");
  const [chosen, setChosen] = useState<Finding | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const actionRef = useRef<HTMLInputElement>(null);
  const linked = useLinkedFinding(slug, canCreate);
  const list = useFindingList(slug, canCreate && formOpen);
  const usedLinkRef = useRef(false);
  const findingRef = useRef<HTMLSelectElement>(null);
  const [expectedEffect, setExpectedEffect] = useState("");
  const [plannedAt, setPlannedAt] = useState("");
  const [plannedError, setPlannedError] = useState("");
  const plannedRef = useRef<HTMLInputElement>(null);
  const plannedErrorId = useId();
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [saved, setSaved] = useState("");
  const inFlightRef = useRef(false);

  const [effects, setEffects] = useState<
    Record<string, { payload: InterventionEffectPayload; checkedAt: number }>
  >({});
  const [effectLoading, setEffectLoading] = useState<Record<string, boolean>>(
    {},
  );
  const [effectErrors, setEffectErrors] = useState<Record<string, string>>({});
  const checkingRef = useRef(new Set<string>());

  const listRetry = useRetry({ ...list, data: null }, findingRef);
  const linkRetry = useRetry({ ...linked, data: null }, headingRef);

  // Coming from a finding opens the form with it, once.
  useEffect(() => {
    if (!linked.finding || usedLinkRef.current) return;
    usedLinkRef.current = true;
    setChosen(linked.finding);
    setFormOpen(true);
  }, [linked.finding]);

  useEffect(() => {
    if (formOpen) actionRef.current?.focus();
  }, [formOpen]);

  // The chosen finding stays selectable while the list loads or lacks it.
  const choices =
    chosen && !list.findings.some((item) => item.id === chosen.id)
      ? [chosen, ...list.findings]
      : list.findings;

  async function handleSubmit(event: FormEvent): Promise<void> {
    event.preventDefault();
    if (inFlightRef.current) return;
    setSaved("");
    if (!action.trim()) {
      setSubmitError("Describe the team intervention action.");
      return;
    }
    // The picker accepts years that no timestamp can hold.
    if (plannedAt && Number.isNaN(Date.parse(plannedAt))) {
      setPlannedError("Enter a date with a four-digit year.");
      plannedRef.current?.focus();
      return;
    }
    inFlightRef.current = true;
    setSubmitting(true);
    setSubmitError(null);
    try {
      await apiPost<InterventionItem>(`/api/v1/tenants/${slug}/interventions`, {
        action: action.trim(),
        finding_id: chosen?.id ?? null,
        expected_effect: expectedEffect.trim() || null,
        planned_at: plannedAt ? new Date(plannedAt).toISOString() : null,
      });
      setSaved(`Intervention "${action.trim()}" saved.`);
      setAction("");
      setChosen(null);
      forgetLinkedFinding();
      setExpectedEffect("");
      setPlannedAt("");
      interventionsApi.reload();
    } catch (reason: unknown) {
      // The API answers 400 when the finding is gone from this workspace.
      if (chosen && reason instanceof ApiError && reason.status === 400) {
        setSubmitError("That finding is no longer available. Choose another.");
        list.reload();
      } else {
        setSubmitError(errorMessage(reason));
      }
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
    }
  }

  async function checkEffect(id: string): Promise<void> {
    if (checkingRef.current.has(id)) return;
    checkingRef.current.add(id);
    setEffectLoading((prev) => ({ ...prev, [id]: true }));
    setEffectErrors((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    try {
      const payload = await apiGet<InterventionEffectPayload>(
        `/api/v1/tenants/${slug}/interventions/${id}/effect`,
      );
      // Each check keeps its own time, so a later one can end "Provisional".
      const result = { payload, checkedAt: Date.now() };
      setEffects((prev) => ({ ...prev, [id]: result }));
    } catch (reason: unknown) {
      setEffectErrors((prev) => ({ ...prev, [id]: errorMessage(reason) }));
    } finally {
      checkingRef.current.delete(id);
      setEffectLoading((prev) => ({ ...prev, [id]: false }));
    }
  }

  const interventions = interventionsApi.data ?? [];

  return (
    <Panel>
      <CardHeader
        title="Interventions"
        headingRef={headingRef}
        action={canCreate ? "New intervention" : null}
        open={formOpen}
        toggleRef={toggleRef}
        onToggle={() => {
          setSaved("");
          setFormOpen((value) => !value);
        }}
      >
        Team experiments, compared by median cycle time 21 days before and
        after.
      </CardHeader>

      {linked.note ? (
        <div className="mt-3 text-sm">
          <p role="status">{linked.note}</p>
          {linked.failed ? (
            <Button
              ref={linkRetry.retryRef}
              type="button"
              onClick={linkRetry.retry}
              className="mt-2"
            >
              Retry
            </Button>
          ) : null}
        </div>
      ) : null}

      {canCreate && formOpen ? (
        <form
          onSubmit={handleSubmit}
          onChange={() => setSaved("")}
          className={FORM}
          aria-label="Record intervention"
        >
          <label className="block text-sm">
            <span className="font-medium">Action</span>
            <input
              ref={actionRef}
              type="text"
              required
              maxLength={500}
              value={action}
              onChange={(e) => setAction(e.target.value)}
              placeholder="e.g. Rotate daily PR review duty across reviewers"
              className={FIELD}
            />
          </label>
          <label className="block text-sm">
            <span className="font-medium">Linked finding (optional)</span>
            <select
              ref={findingRef}
              value={chosen?.id ?? ""}
              onChange={(e) =>
                setChosen(
                  choices.find((item) => item.id === e.target.value) ?? null,
                )
              }
              className={FIELD}
            >
              <option value="">No linked finding</option>
              {choices.map((item) => (
                <option key={item.id} value={item.id}>
                  {findingLabel(item)}
                </option>
              ))}
            </select>
          </label>
          {/* A narrow list cuts off the module or pull request. */}
          {chosen ? (
            <p className="muted text-xs break-words [overflow-wrap:anywhere]">
              {findingLabel(chosen)}
            </p>
          ) : null}
          {list.loading ? (
            <p role="status" className="muted text-sm">
              Loading findings…
            </p>
          ) : list.error ? (
            <div className="text-sm">
              <p role="alert" className="text-[var(--danger-text)]">
                Could not load the finding list.
              </p>
              <Button
                ref={listRetry.retryRef}
                type="button"
                onClick={listRetry.retry}
                className="mt-2"
              >
                Retry
              </Button>
            </div>
          ) : null}
          <label className="block text-sm">
            <span className="font-medium">Planned at (optional)</span>
            <input
              ref={plannedRef}
              type="datetime-local"
              value={plannedAt}
              onChange={(e) => {
                setPlannedAt(e.target.value);
                setPlannedError("");
              }}
              aria-invalid={plannedError ? true : undefined}
              aria-describedby={plannedError ? plannedErrorId : undefined}
              className={FIELD}
            />
          </label>
          {plannedError ? (
            <p
              id={plannedErrorId}
              role="alert"
              className="text-sm text-[var(--danger-text)]"
            >
              {plannedError}
            </p>
          ) : null}
          <label className="block text-sm">
            <span className="font-medium">Expected effect (optional)</span>
            <input
              type="text"
              maxLength={500}
              value={expectedEffect}
              onChange={(e) => setExpectedEffect(e.target.value)}
              placeholder="e.g. Lower median cycle time by 20%"
              className={FIELD}
            />
          </label>
          {submitError ? (
            <p role="alert" className="text-sm text-[var(--danger-text)]">
              {submitError}
            </p>
          ) : null}
          <Button type="submit" aria-disabled={submitting} variant="primary">
            {submitting ? "Saving…" : "Record intervention"}
          </Button>
          <p role="status" className="text-sm text-[var(--success-text)]">
            {saved}
          </p>
        </form>
      ) : null}
      {canCreate ? null : (
        <p className="muted mt-3 text-sm">
          Read-only view: only workspace owners and members can record
          interventions.
        </p>
      )}

      {interventionsApi.loading ? (
        <p role="status" className="muted mt-4 text-sm">
          Loading interventions…
        </p>
      ) : interventionsApi.error ? (
        <LoadError
          message="Could not load interventions."
          buttonRef={retryRef}
          onRetry={retry}
        />
      ) : interventions.length === 0 ? (
        <p className="muted mt-4 text-sm">No interventions recorded yet.</p>
      ) : (
        <ul className="mt-5 space-y-3" data-testid="interventions-list">
          {interventions.map((item) => {
            const effect = effects[item.id];
            const isLoading = effectLoading[item.id] ?? false;
            const effectError = effectErrors[item.id];
            return (
              <li key={item.id} className={ITEM}>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold break-words [overflow-wrap:anywhere]">
                      {item.action}
                    </p>
                    {item.expected_effect ? (
                      <p className="muted mt-1 text-sm break-words [overflow-wrap:anywhere]">
                        Expected: {item.expected_effect}
                      </p>
                    ) : null}
                    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                      {item.finding_id ? (
                        <Link
                          href={`/findings/${encodeURIComponent(item.finding_id)}`}
                          className="inline-block rounded bg-[var(--primary-soft)] px-2 py-1 font-medium text-[var(--primary)] underline"
                        >
                          View linked finding
                        </Link>
                      ) : null}
                      <span className="muted">
                        Planned:{" "}
                        {item.planned_at ? (
                          <time dateTime={item.planned_at}>
                            {localTimestamp(item.planned_at)}
                          </time>
                        ) : (
                          "Not scheduled"
                        )}
                      </span>
                    </div>
                  </div>
                  <Button
                    type="button"
                    onClick={() => checkEffect(item.id)}
                    aria-disabled={isLoading}
                  >
                    {isLoading ? "Checking…" : "Check 21-day effect"}
                  </Button>
                </div>
                {effectError ? (
                  <p
                    role="alert"
                    className="mt-2 text-sm text-[var(--danger-text)]"
                  >
                    {effectError}
                  </p>
                ) : null}
                <div role="status">
                  {effect ? (
                    <EffectSummary
                      effect={effect.payload}
                      checkedAt={effect.checkedAt}
                    />
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Panel>
  );
}

export function CoachingView(): React.JSX.Element {
  return (
    <RequireTenant>
      {({ slug, me }) => (
        <div className="grid items-start gap-5 lg:grid-cols-2">
          <AgreementsSection slug={slug} role={me.role} />
          <InterventionsSection slug={slug} role={me.role} />
        </div>
      )}
    </RequireTenant>
  );
}
