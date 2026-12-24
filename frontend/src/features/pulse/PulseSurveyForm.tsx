"use client";

import { useEffect, useRef, useState } from "react";
import { apiOrigin, apiPost, ApiError } from "@/shared/api/http";
import type {
  PulseQuestionKey,
  PulseSubmitPayload,
  PulseSubmitResponse,
} from "@/shared/api/types";
import { Panel } from "@/shared/components/ui/Panel";
import {
  isValidIsoDate,
  PULSE_QUESTIONS,
  PULSE_SCALE_OPTIONS,
} from "./aggregate";

type DraftAnswers = Record<PulseQuestionKey, number | null>;

export type PulseConsentState = "granted" | "not_granted" | "loading" | "error";

const EMPTY_ANSWERS: DraftAnswers = {
  satisfaction: null,
  learning: null,
  support: null,
};

function isConfirmedSubmission(
  value: unknown,
): value is { submitted: true; week_start: string } {
  return (
    value !== null &&
    typeof value === "object" &&
    !Array.isArray(value) &&
    (value as Record<string, unknown>).submitted === true &&
    isValidIsoDate((value as Record<string, unknown>).week_start)
  );
}

function isValidRating(value: number | null): value is 1 | 2 | 3 | 4 | 5 {
  return value !== null && Number.isInteger(value) && value >= 1 && value <= 5;
}

export function PulseSurveyForm({
  slug,
  role,
  pulseConsent,
  onRetryConsent,
  onSubmitted,
}: {
  slug: string;
  role: string | null;
  pulseConsent: PulseConsentState;
  onRetryConsent: () => void;
  onSubmitted: () => void;
}): React.JSX.Element {
  const canSubmit = role === "owner" || role === "member";
  const consentGranted = pulseConsent === "granted";

  const [answers, setAnswers] = useState<DraftAnswers>(EMPTY_ANSWERS);
  const [missingKeys, setMissingKeys] = useState<PulseQuestionKey[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{
    message: string;
    requiresSignIn?: boolean;
    refused?: boolean;
  } | null>(null);
  const [notice, setNotice] = useState<{
    message: string;
    tone: "success" | "info";
  } | null>(null);
  const [submittedWeek, setSubmittedWeek] = useState<string | null>(null);
  const [alreadySubmitted, setAlreadySubmitted] = useState(false);

  const busyRef = useRef(false);
  const mountedRef = useRef(true);
  const formRef = useRef<HTMLFormElement | null>(null);
  const resultRef = useRef<HTMLDivElement | null>(null);
  const refused = error?.refused === true;
  const pendingResultFocusRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Focusing the result also scrolls it into view on small screens.
  useEffect(() => {
    if (!pendingResultFocusRef.current || (!notice && !error)) return;
    // After a refusal, wait for the consent recheck to decide what is shown.
    if (pulseConsent === "loading") return;
    pendingResultFocusRef.current = false;
    resultRef.current?.focus();
  }, [error, notice, pulseConsent]);

  const formLocked = !canSubmit || submittedWeek !== null || alreadySubmitted;

  const handleSelect = (key: PulseQuestionKey, value: number): void => {
    if (formLocked || busy) return;
    setAnswers((prev) => ({ ...prev, [key]: value }));
    setMissingKeys((prev) => prev.filter((item) => item !== key));
  };

  const handleSubmit = async (
    event: React.FormEvent<HTMLFormElement>,
  ): Promise<void> => {
    event.preventDefault();
    if (!canSubmit || !consentGranted || formLocked || busyRef.current) return;

    setError(null);
    setNotice(null);

    const missing = PULSE_QUESTIONS.filter(
      (q) => !isValidRating(answers[q.key]),
    ).map((q) => q.key);

    if (missing.length > 0) {
      setMissingKeys(missing);
      setError({
        message: "Please select a rating from 1 to 5 for all three questions.",
      });
      const firstInput = formRef.current?.querySelector<HTMLInputElement>(
        `input[name="pulse-${missing[0]}"]`,
      );
      firstInput?.focus();
      return;
    }

    const payload: PulseSubmitPayload = {
      satisfaction: answers.satisfaction as number,
      learning: answers.learning as number,
      support: answers.support as number,
    };

    pendingResultFocusRef.current = true;
    busyRef.current = true;
    setBusy(true);

    try {
      const response = await apiPost<PulseSubmitResponse>(
        `/api/v1/tenants/${slug}/pulse/responses`,
        payload,
      );
      if (!mountedRef.current) return;
      if (!isConfirmedSubmission(response)) {
        setError({
          message:
            "We could not confirm that your pulse response was recorded. Refresh team results before trying again.",
        });
        return;
      }
      // Clear transient answers immediately after confirmed submission.
      setAnswers(EMPTY_ANSWERS);
      setMissingKeys([]);
      setSubmittedWeek(response.week_start);
      setNotice({
        tone: "success",
        message: `Your pulse response for the week of ${response.week_start} has been recorded. Thank you for sharing.`,
      });
      onSubmitted();
    } catch (reason: unknown) {
      if (!mountedRef.current) return;
      if (reason instanceof ApiError) {
        if (reason.status === 409) {
          setAnswers(EMPTY_ANSWERS);
          setMissingKeys([]);
          setAlreadySubmitted(true);
          setNotice({
            tone: "info",
            message:
              "You have already submitted a pulse response for this week.",
          });
          onSubmitted();
        } else if (reason.status === 401) {
          setError({
            message: "Your session has expired. Sign in again to submit.",
            requiresSignIn: true,
          });
        } else if (reason.status === 403) {
          // Consent may have been withdrawn elsewhere since the page loaded.
          setError({
            message:
              "You do not have permission to submit a pulse response for this workspace.",
            refused: true,
          });
          onRetryConsent();
        } else if (reason.status === 422) {
          setError({
            message: "Select a rating from 1 to 5 for all three questions.",
          });
        } else if (reason.status === 0) {
          setError({
            message:
              "Network error: the backend could not be reached. Your selections are still here so you can retry.",
          });
        } else {
          setError({
            message:
              "Could not submit your pulse response right now. Your selections are still here so you can retry.",
          });
        }
      } else {
        setError({
          message:
            "Submission failed unexpectedly. Your selections are still here so you can retry.",
        });
      }
    } finally {
      busyRef.current = false;
      if (mountedRef.current) {
        setBusy(false);
      }
    }
  };

  return (
    <Panel>
      <div className="space-y-5">
        <div className="space-y-1">
          <h2 className="text-lg font-semibold">Weekly check-in</h2>
          <p className="muted text-sm leading-relaxed">
            Optional 3-question check-in for the current team week (assigned by
            the server). Responses are pseudonymous on the server — no names or
            individual answers are displayed to the team — and are deleted after
            90 days or immediately when you withdraw pulse consent.
          </p>
        </div>

        {!canSubmit && (
          <div
            role="note"
            className="rounded-lg border border-[var(--border)] bg-[var(--primary-soft)] p-4 text-sm"
          >
            Your role can review team aggregates but cannot submit a pulse
            response.
          </div>
        )}

        {canSubmit && pulseConsent === "loading" && (
          <p role="status" className="muted text-sm">
            Checking your pulse consent…
          </p>
        )}

        {canSubmit && pulseConsent === "error" && (
          <div
            ref={refused ? resultRef : undefined}
            tabIndex={-1}
            role="alert"
            className="rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-900"
          >
            <p>
              Could not check your pulse consent right now. The survey is
              unavailable until consent is verified.
            </p>
            <button
              type="button"
              onClick={onRetryConsent}
              className="mt-2 rounded border border-[var(--border)] bg-white px-3 py-1 text-sm"
            >
              Retry consent check
            </button>
          </div>
        )}

        {canSubmit && pulseConsent === "not_granted" && (
          <div
            ref={refused ? resultRef : undefined}
            tabIndex={-1}
            role="note"
            className="space-y-2 rounded-lg border border-[var(--border)] bg-[var(--primary-soft)] p-4 text-sm"
          >
            <p className="font-semibold">Pulse consent required</p>
            <p>
              The weekly pulse needs your separate consent before you can
              submit. Grant &ldquo;Pulse survey (d)&rdquo; in consent settings,
              then return here.
            </p>
            <a
              href="/settings/consents"
              className="inline-block font-semibold underline"
            >
              Open consent settings
            </a>
          </div>
        )}

        {notice && (
          <div
            ref={resultRef}
            tabIndex={-1}
            role="status"
            aria-live="polite"
            className={
              notice.tone === "success"
                ? "rounded-lg border border-emerald-300 bg-emerald-50 p-4 text-sm text-emerald-900"
                : "rounded-lg border border-[var(--border)] bg-[var(--primary-soft)] p-4 text-sm text-[var(--foreground)]"
            }
          >
            {notice.message}
          </div>
        )}

        {error && (!refused || consentGranted) && (
          <div
            ref={resultRef}
            tabIndex={-1}
            role="alert"
            className="rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-900"
          >
            <p>{error.message}</p>
            {error.requiresSignIn && (
              <a
                href={`${apiOrigin()}/api/v1/auth/github/login`}
                className="mt-2 inline-block font-semibold underline"
              >
                Sign in with GitHub
              </a>
            )}
          </div>
        )}

        {canSubmit &&
          consentGranted &&
          submittedWeek === null &&
          !alreadySubmitted && (
            <form
              ref={formRef}
              onSubmit={handleSubmit}
              noValidate
              className="space-y-6"
            >
              {PULSE_QUESTIONS.map((question, index) => {
                const isMissing = missingKeys.includes(question.key);
                const errorId = `pulse-error-${question.key}`;
                return (
                  <fieldset
                    key={question.key}
                    disabled={busy}
                    aria-invalid={isMissing ? "true" : undefined}
                    aria-describedby={isMissing ? errorId : undefined}
                    className={`space-y-3 rounded-lg border p-4 ${
                      isMissing ? "border-red-400" : "border-[var(--border)]"
                    }`}
                  >
                    <legend className="px-1 text-sm font-semibold">
                      {index + 1}. {question.title}
                    </legend>
                    <p className="muted text-sm">{question.prompt}</p>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-5">
                      {PULSE_SCALE_OPTIONS.map((option) => {
                        const checked = answers[question.key] === option.value;
                        return (
                          <label
                            key={option.value}
                            className={`flex items-center gap-2 rounded-lg border px-3 py-3 text-sm transition-colors sm:flex-col sm:items-center sm:justify-center sm:gap-2 sm:py-3.5 sm:text-center ${
                              checked
                                ? "border-[var(--primary)] bg-[var(--primary-soft)] font-semibold text-[var(--primary)]"
                                : "border-[var(--border)] bg-white text-[var(--foreground)] hover:bg-slate-50"
                            } ${busy ? "cursor-not-allowed opacity-60" : "cursor-pointer"}`}
                          >
                            <input
                              type="radio"
                              name={`pulse-${question.key}`}
                              value={option.value}
                              checked={checked}
                              onChange={() =>
                                handleSelect(question.key, option.value)
                              }
                              aria-label={`${question.title}: ${option.label}`}
                              className="h-4 w-4 accent-[var(--primary)]"
                            />
                            <span className="sm:text-base sm:font-semibold">
                              {option.value}
                            </span>
                            <span className="muted text-xs">
                              {option.shortLabel}
                            </span>
                          </label>
                        );
                      })}
                    </div>
                    {isMissing && (
                      <p
                        id={errorId}
                        className="text-xs font-medium text-red-800"
                      >
                        Select a rating from 1 to 5 for {question.title}.
                      </p>
                    )}
                  </fieldset>
                );
              })}

              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded bg-[var(--primary)] px-5 py-2.5 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {busy ? "Submitting…" : "Submit weekly pulse"}
                </button>
                <span className="muted text-xs">
                  One submission per member per week. Answers are not saved in
                  your browser.
                </span>
              </div>
            </form>
          )}
      </div>
    </Panel>
  );
}
