"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { apiOrigin, apiPost, ApiError } from "@/shared/api/http";
import type {
  PulseQuestionKey,
  PulseSubmitPayload,
  PulseSubmitResponse,
} from "@/shared/api/types";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { Notice } from "@/shared/components/ui/Notice";
import {
  formatWeekShortLabel,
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
  const headingRef = useRef<HTMLHeadingElement>(null);
  const consentRetryRef = useRef<HTMLButtonElement>(null);
  const pendingConsentFocusRef = useRef(false);

  // The pressed retry button unmounts while consent is checked again.
  useEffect(() => {
    if (!pendingConsentFocusRef.current || pulseConsent === "loading") return;
    pendingConsentFocusRef.current = false;
    if (document.activeElement !== document.body) return;
    (consentRetryRef.current ?? headingRef.current)?.focus();
  }, [pulseConsent]);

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
        message: `Your pulse response for the week of ${formatWeekShortLabel(response.week_start)} has been recorded. Responses are pseudonymous on the server and are never shown individually to the team.`,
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
    <Card className="space-y-4">
      <div className="space-y-1">
        <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold">
          Submit this week&rsquo;s check-in
        </h2>
        <p className="muted text-xs leading-relaxed">
          Optional check-in for the current server-assigned week. Responses are
          pseudonymous on the server — no names or individual answers are shown
          to the team — and are deleted after 90 days or immediately when you
          withdraw pulse consent.
        </p>
      </div>

      {!canSubmit && (
        <Notice role="note">
          Your role can review team aggregates but cannot submit a pulse
          response.
        </Notice>
      )}

      {canSubmit && pulseConsent === "loading" && (
        <p role="status" className="muted text-sm">
          Checking your pulse consent…
        </p>
      )}

      {canSubmit && pulseConsent === "error" && (
        <Notice
          ref={refused ? resultRef : undefined}
          tabIndex={-1}
          role="alert"
          tone="danger"
        >
          <p>
            Could not check your pulse consent right now. The survey is
            unavailable until consent is verified.
          </p>
          <Button
            ref={consentRetryRef}
            type="button"
            onClick={() => {
              pendingConsentFocusRef.current = true;
              onRetryConsent();
            }}
            className="mt-2"
          >
            Retry consent check
          </Button>
        </Notice>
      )}

      {canSubmit && pulseConsent === "not_granted" && (
        <Notice
          ref={refused ? resultRef : undefined}
          tabIndex={-1}
          role="note"
          className="space-y-2"
        >
          <p className="font-semibold">Pulse consent required</p>
          <p>
            The weekly pulse needs your separate consent before you can submit.
            Grant &ldquo;Weekly pulse&rdquo; in consent settings, then return
            here.
          </p>
          <Link
            href="/settings/consents"
            className="inline-flex min-h-6 items-center font-semibold underline"
          >
            Open consent settings
          </Link>
        </Notice>
      )}

      {notice && (
        <Notice
          ref={resultRef}
          tabIndex={-1}
          role="status"
          aria-live="polite"
          tone={notice.tone === "success" ? "success" : "info"}
        >
          {notice.message}
        </Notice>
      )}

      {error && (!refused || consentGranted) && (
        <Notice ref={resultRef} tabIndex={-1} role="alert" tone="danger">
          <p>{error.message}</p>
          {error.requiresSignIn && (
            <a
              href={`${apiOrigin()}/api/v1/auth/github/login`}
              className="mt-2 inline-block font-semibold underline"
            >
              Sign in with GitHub
            </a>
          )}
        </Notice>
      )}

      {canSubmit &&
        consentGranted &&
        submittedWeek === null &&
        !alreadySubmitted && (
          <form
            ref={formRef}
            onSubmit={handleSubmit}
            noValidate
            className="space-y-4"
          >
            <div className="divide-y divide-[var(--border)]">
              {PULSE_QUESTIONS.map((question) => {
                const isMissing = missingKeys.includes(question.key);
                const errorId = `pulse-error-${question.key}`;
                return (
                  <fieldset
                    key={question.key}
                    disabled={busy}
                    aria-invalid={isMissing ? "true" : undefined}
                    aria-describedby={isMissing ? errorId : undefined}
                    className={`py-3 first:pt-1 last:pb-1 ${
                      isMissing
                        ? "my-1 rounded-lg border border-[var(--danger)] px-3"
                        : ""
                    }`}
                  >
                    <legend className="sr-only">{question.title}</legend>
                    <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                      <span
                        aria-hidden="true"
                        className="text-sm font-semibold"
                      >
                        {question.title}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {PULSE_SCALE_OPTIONS.map((option) => {
                          const checked =
                            answers[question.key] === option.value;
                          return (
                            <label
                              key={option.value}
                              className={`relative flex min-h-10 min-w-10 items-center justify-center rounded-lg border text-sm font-medium tabular-nums transition-colors duration-150 has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[var(--primary)] sm:min-h-9 sm:min-w-9 ${
                                checked
                                  ? "border-[var(--primary)] bg-[var(--primary)] font-semibold text-white"
                                  : "border-[var(--control-border)] bg-[var(--surface)] text-[var(--foreground)] hover:bg-[var(--surface-subtle)]"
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
                                className="absolute inset-0 h-full w-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
                              />
                              <span aria-hidden="true">{option.value}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>
                    {isMissing ? (
                      <p
                        id={errorId}
                        className="mt-1.5 text-xs font-medium text-[var(--danger-text)]"
                      >
                        Select a rating from 1 to 5 for {question.title}.
                      </p>
                    ) : null}
                  </fieldset>
                );
              })}
            </div>

            <p className="muted text-xs">
              Scale: 1 Very low · 2 Low · 3 Neutral · 4 High · 5 Very high
            </p>

            <div className="flex flex-wrap items-center gap-3">
              <Button type="submit" disabled={busy} variant="primary">
                {busy ? "Submitting…" : "Submit weekly pulse"}
              </Button>
              <span className="muted text-xs">
                One submission per member per week. Answers are not saved in
                your browser.
              </span>
            </div>
          </form>
        )}
    </Card>
  );
}
