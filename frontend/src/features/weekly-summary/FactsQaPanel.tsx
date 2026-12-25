"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Ban, ShieldAlert, Trash2 } from "lucide-react";
import { apiPost, ApiError } from "@/shared/api/http";
import type { QAResponse } from "@/shared/api/types";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { answerKind, sourceName } from "@/shared/lib/labels";
import { answerBadgeTone } from "./summaryClaims";

/** Verified 1:1 against QA_TOOLS in backend/app/ai/qa.py. */
const SUPPORTED_CHIPS = [
  "Active findings",
  "PRs awaiting review",
  "Median cycle time",
  "Merged PRs last week",
  "Stale PRs",
  "Stale issues",
  "Open WIP PRs",
] as const;

const RANKING_EXAMPLE_QUESTION = "Rank top contributor";

const RATE_LIMIT_QA_COPY =
  "Too many questions right now. Please wait a moment and try again.";

const RANKING_REFUSAL_COPY =
  "No person is scored or ranked. Project Coach only reports team- and module-level activity.";

const REFUSAL_ALTERNATIVES_COPY =
  "Try asking about active findings, PRs awaiting review, cycle time, merged PRs, stale PRs, stale issues, or open WIP PRs.";

const RANKING_QUESTION_RE =
  /\b(?:rank|ranking|top|best|worst|slowest|fastest|most\s+active)\b.*\b(?:contributor|developer|author|person|individual|member|coder|engineer)\b|\b(?:who\s+is\s+the\s+(?:best|worst|top|slowest|fastest))\b/i;

interface QaTurn {
  id: number;
  question: string;
  status: "loading" | "answered" | "error";
  answer?: QAResponse;
  error?: string;
  errorStatus?: number;
  isRankingExample?: boolean;
}

export function FactsQaPanel({ slug }: { slug: string }): React.JSX.Element {
  const [question, setQuestion] = useState("");
  // Conversation stays in React memory for this visit only; never persisted.
  const [turns, setTurns] = useState<QaTurn[]>([]);
  const [loading, setLoading] = useState(false);
  const [clearedNotice, setClearedNotice] = useState(false);
  const inFlightRef = useRef(false);
  const nextIdRef = useRef(1);
  const resultRef = useRef<HTMLDivElement>(null);
  const questionRef = useRef<HTMLParagraphElement>(null);
  const chipsRef = useRef<HTMLDivElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const fieldRef = useRef<HTMLInputElement>(null);
  const policyNoteId = useId();
  const latestTurn = turns.at(-1) ?? null;

  // Brings the running question, then its answer, into view. Focus stays put.
  useEffect(() => {
    const box = resultRef.current;
    const newest = questionRef.current;
    if (!latestTurn || !box || !newest) return;
    // Start the box at the newest turn, then bring the box into view.
    box.scrollTop +=
      newest.getBoundingClientRect().top - box.getBoundingClientRect().top - 4;
    box.scrollIntoView?.({ block: "nearest" });
    // A long result pushes the pressed control off screen: scroll back to it,
    // by no more than needed.
    const focused = document.activeElement;
    if (
      chipsRef.current?.contains(focused) ||
      formRef.current?.contains(focused)
    ) {
      focused?.scrollIntoView?.({ block: "nearest" });
    }
    // Last, so that the newest turn wins where the two cannot both fit.
    newest.scrollIntoView?.({ block: "nearest" });
  }, [latestTurn]);

  // Clearing removes the pressed button: move on to the question field.
  useEffect(() => {
    if (!clearedNotice) return;
    fieldRef.current?.focus({ preventScroll: true });
    fieldRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [clearedNotice]);

  async function submitQuestion(
    text: string,
    options?: { isRankingExample?: boolean },
  ): Promise<void> {
    const trimmed = text.trim();
    if (!trimmed || inFlightRef.current) return;
    inFlightRef.current = true;
    setLoading(true);
    setClearedNotice(false);
    const turnId = nextIdRef.current;
    nextIdRef.current += 1;
    setTurns((previous) => [
      ...previous,
      {
        id: turnId,
        question: trimmed,
        status: "loading",
        isRankingExample: options?.isRankingExample,
      },
    ]);
    try {
      const response = await apiPost<QAResponse>(
        `/api/v1/tenants/${slug}/ask`,
        {
          question: trimmed,
        },
      );
      setTurns((previous) =>
        previous.map((turn) =>
          turn.id === turnId
            ? { ...turn, status: "answered", answer: response }
            : turn,
        ),
      );
    } catch (reason: unknown) {
      const isApiError = reason instanceof ApiError;
      const errorStatus = isApiError ? reason.status : undefined;
      const message =
        errorStatus === 429
          ? RATE_LIMIT_QA_COPY
          : isApiError
            ? reason.message
            : "Request failed unexpectedly.";
      setTurns((previous) =>
        previous.map((turn) =>
          turn.id === turnId
            ? { ...turn, status: "error", error: message, errorStatus }
            : turn,
        ),
      );
    } finally {
      inFlightRef.current = false;
      setLoading(false);
    }
  }

  function handleSubmit(event: FormEvent): void {
    event.preventDefault();
    if (inFlightRef.current) return; // keep what is typed in the field
    if (!question.trim()) {
      fieldRef.current?.focus();
      return;
    }
    setQuestion("");
    void submitQuestion(question);
  }

  function handleChipClick(
    chip: string,
    options?: { isRankingExample?: boolean },
  ): void {
    void submitQuestion(chip, options);
  }

  function handleClearConversation(): void {
    if (loading || turns.length === 0) return;
    setTurns([]);
    setClearedNotice(true);
  }

  return (
    <Card className="flex min-w-0 flex-col">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-base font-semibold">Ask about your team</h2>
          <p className="muted mt-1 text-sm">
            Ask about team metrics or active findings. Individual rankings are
            unavailable.
          </p>
        </div>
        {turns.length > 0 ? (
          <button
            type="button"
            aria-disabled={loading}
            onClick={handleClearConversation}
            className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--foreground)] hover:bg-[var(--surface-subtle)] aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
          >
            <Trash2 aria-hidden="true" size={14} />
            Clear conversation
          </button>
        ) : null}
      </div>

      <div ref={chipsRef} className="mt-3 space-y-2.5">
        <div
          className="flex flex-wrap gap-2"
          role="group"
          aria-label="Suggested questions"
        >
          {SUPPORTED_CHIPS.map((chip) => (
            <button
              key={chip}
              type="button"
              aria-disabled={loading}
              onClick={() => handleChipClick(chip)}
              className="inline-flex min-h-10 scroll-my-4 items-center rounded-full border border-[var(--control-border)] bg-[var(--surface)] px-3 py-1 text-xs font-medium text-[var(--foreground)] transition-colors duration-150 hover:bg-[var(--surface-subtle)] aria-disabled:cursor-not-allowed aria-disabled:opacity-60 sm:min-h-7"
            >
              {chip}
            </button>
          ))}
        </div>

        <div
          className="flex flex-wrap items-center gap-2 border-t border-dashed border-[var(--border)] pt-2.5"
          role="group"
          aria-label="Policy refusal example"
        >
          <button
            type="button"
            aria-disabled={loading}
            aria-describedby={policyNoteId}
            data-policy-example="refusal"
            onClick={() =>
              handleChipClick(RANKING_EXAMPLE_QUESTION, {
                isRankingExample: true,
              })
            }
            className="inline-flex min-h-10 max-w-full scroll-my-4 flex-wrap items-center gap-1.5 rounded-full border border-dashed border-[var(--warning)] bg-[var(--warning-soft)] px-3 py-1 text-left text-xs font-medium text-[var(--warning-text)] transition-opacity duration-150 hover:opacity-90 aria-disabled:cursor-not-allowed aria-disabled:opacity-60 sm:min-h-7"
          >
            <Ban aria-hidden="true" size={14} className="shrink-0" />
            <span>{RANKING_EXAMPLE_QUESTION}</span>
            <span className="rounded bg-[var(--surface)] px-1.5 py-0.5 text-xs font-semibold text-[var(--warning-text)]">
              Won’t answer
            </span>
          </button>
          <p id={policyNoteId} className="muted text-xs">
            Policy example: no person is scored or ranked. Selecting it shows a
            refusal.
          </p>
        </div>
      </div>

      {/* The scroll margin keeps the latest turn off the edge of the screen. */}
      <div
        ref={resultRef}
        role="region"
        aria-label="Conversation"
        tabIndex={turns.length > 0 ? 0 : undefined}
        className="mt-4 max-h-96 scroll-my-4 overflow-y-auto pr-1 xl:max-h-[34rem]"
      >
        {/* Always mounted, so screen readers announce new turns and clearing. */}
        <div role="log" className="space-y-3" data-testid="qa-conversation">
          {turns.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[var(--border)] bg-[var(--background)] px-4 py-6 text-center text-sm">
              <p className="muted">
                {clearedNotice
                  ? "Conversation cleared."
                  : "Pick a question above or ask your own below."}
              </p>
            </div>
          ) : (
            turns.map((turn, index) => {
              const newestRef =
                index === turns.length - 1 ? questionRef : undefined;
              const isRefusal =
                turn.status === "answered" && turn.answer?.status === "refusal";
              const isRankingRefusal =
                isRefusal &&
                (turn.isRankingExample ||
                  RANKING_QUESTION_RE.test(turn.question));

              if (turn.status === "loading") {
                return (
                  <div
                    key={turn.id}
                    data-testid="qa-turn"
                    className="space-y-2"
                  >
                    <p
                      ref={newestRef}
                      className="scroll-mb-24 ml-auto w-fit max-w-[90%] break-words rounded-2xl rounded-tr-sm bg-[var(--primary)] px-3.5 py-2.5 text-sm font-medium text-white [overflow-wrap:anywhere]"
                    >
                      <span className="sr-only">Question: </span>
                      {turn.question}
                    </p>
                    <p className="muted mr-auto w-fit max-w-[90%] break-words rounded-2xl rounded-tl-sm border border-[var(--border)] bg-[var(--surface-subtle)] px-3.5 py-2.5 text-sm [overflow-wrap:anywhere]">
                      Asking: {turn.question}
                    </p>
                  </div>
                );
              }

              if (turn.status === "error") {
                return (
                  <div
                    key={turn.id}
                    data-testid="qa-turn"
                    className="space-y-2"
                  >
                    <p
                      ref={newestRef}
                      className="scroll-mb-24 ml-auto w-fit max-w-[90%] break-words rounded-2xl rounded-tr-sm bg-[var(--primary)] px-3.5 py-2.5 text-sm font-medium text-white [overflow-wrap:anywhere]"
                    >
                      <span className="sr-only">Question: </span>
                      {turn.question}
                    </p>
                    <p
                      data-testid="qa-error"
                      className="mr-auto max-w-[95%] break-words rounded-2xl rounded-tl-sm border border-[var(--danger)] bg-[var(--danger-soft)] p-3.5 text-sm text-[var(--danger-text)] [overflow-wrap:anywhere]"
                    >
                      No answer for “{turn.question}”
                      {/[.?!]$/.test(turn.question) ? "" : "."} {turn.error}
                    </p>
                    <Button
                      type="button"
                      aria-disabled={loading}
                      onClick={() =>
                        void submitQuestion(turn.question, {
                          isRankingExample: turn.isRankingExample,
                        })
                      }
                    >
                      Ask again
                    </Button>
                  </div>
                );
              }

              const answer = turn.answer!;
              const badgeLabel = answerKind(answer.status, answer.provider);
              const badgeTone = answerBadgeTone(answer.status, answer.provider);

              return (
                <div key={turn.id} data-testid="qa-turn" className="space-y-2">
                  <div className="space-y-2" data-testid="qa-answer">
                    <p
                      ref={newestRef}
                      className="scroll-mb-24 ml-auto w-fit max-w-[90%] break-words rounded-2xl rounded-tr-sm bg-[var(--primary)] px-3.5 py-2.5 text-sm font-medium text-white [overflow-wrap:anywhere]"
                    >
                      <span className="sr-only">Question: </span>
                      {turn.question}
                    </p>
                    <div
                      data-refusal={isRefusal ? "true" : undefined}
                      className={`mr-auto max-w-[95%] break-words rounded-2xl rounded-tl-sm border p-3.5 text-sm [overflow-wrap:anywhere] ${
                        isRefusal
                          ? "border-[var(--warning)] bg-[var(--warning-soft)] text-[var(--foreground)]"
                          : "border-[var(--border)] bg-[var(--surface-subtle)] text-[var(--foreground)]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        {isRefusal ? (
                          <ShieldAlert
                            aria-hidden="true"
                            size={15}
                            className="shrink-0 text-[var(--warning-text)]"
                          />
                        ) : null}
                        <Badge
                          tone={badgeTone}
                          data-testid="qa-status"
                          className={
                            isRefusal
                              ? "border border-[var(--warning)] bg-[var(--surface)]"
                              : ""
                          }
                        >
                          {badgeLabel}
                        </Badge>
                      </div>
                      <p className="mt-2 break-words leading-relaxed [overflow-wrap:anywhere]">
                        {answer.text}
                      </p>
                      {isRefusal ? (
                        <div className="mt-2.5 space-y-1 border-t border-[var(--warning)] pt-2.5 text-xs">
                          {isRankingRefusal ? (
                            <p className="font-semibold text-[var(--warning-text)]">
                              {RANKING_REFUSAL_COPY}
                            </p>
                          ) : null}
                          <p className="text-[var(--foreground)]">
                            {REFUSAL_ALTERNATIVES_COPY}
                          </p>
                        </div>
                      ) : null}
                      {answer.citations.length > 0 ? (
                        <ul className="mt-3 space-y-1 border-t border-[var(--border)] pt-3 text-xs">
                          {answer.citations.map((citation) => (
                            <li
                              key={citation.fact_id}
                              className="break-words [overflow-wrap:anywhere]"
                            >
                              <span className="font-semibold tabular-nums">
                                [{citation.fact_id}]
                              </span>{" "}
                              <span className="muted">
                                ({sourceName(citation.source)})
                              </span>{" "}
                              {citation.text}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>

      <form
        ref={formRef}
        onSubmit={handleSubmit}
        className="mt-4 flex flex-wrap gap-2 border-t border-[var(--border)] pt-4"
      >
        <input
          ref={fieldRef}
          type="text"
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about your team…"
          aria-label="Ask a question about team facts"
          className="min-h-10 min-w-0 flex-1 scroll-my-4 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--foreground)] placeholder:text-[var(--muted)] sm:min-h-9"
        />
        <Button
          type="submit"
          aria-disabled={loading}
          variant="primary"
          className="scroll-my-4"
        >
          {loading ? "Asking…" : "Ask"}
        </Button>
      </form>
      <p className="muted mt-2 text-xs">
        This conversation is not saved and is cleared when you reload.
      </p>
    </Card>
  );
}
