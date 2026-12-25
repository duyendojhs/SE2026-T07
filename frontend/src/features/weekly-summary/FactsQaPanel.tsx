"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { apiPost, ApiError } from "@/shared/api/http";
import type { QAResponse } from "@/shared/api/types";
import { Panel } from "@/shared/components/ui/Panel";
import { Button } from "@/shared/components/ui/Button";

const STARTER_CHIPS = [
  "Active findings",
  "PRs awaiting review",
  "Median cycle time",
  "Stale PRs",
] as const;

export function FactsQaPanel({ slug }: { slug: string }): React.JSX.Element {
  const [question, setQuestion] = useState("");
  // What was last sent. The field stays editable, so it may differ from it.
  const [sent, setSent] = useState("");
  const [answer, setAnswer] = useState<QAResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const inFlightRef = useRef(false);
  const resultRef = useRef<HTMLDivElement>(null);

  const chipsRef = useRef<HTMLDivElement>(null);
  const formRef = useRef<HTMLFormElement>(null);

  // Brings the running question, then its answer, into view. Focus stays put.
  useEffect(() => {
    if (!sent) return;
    resultRef.current?.scrollIntoView?.({ block: "nearest" });
    // A long result pushes the pressed control off screen: scroll back to it,
    // by no more than needed.
    const focused = document.activeElement;
    if (
      chipsRef.current?.contains(focused) ||
      formRef.current?.contains(focused)
    ) {
      focused?.scrollIntoView?.({ block: "nearest" });
    }
  }, [sent, loading]);

  async function submitQuestion(text: string): Promise<void> {
    const trimmed = text.trim();
    if (!trimmed || inFlightRef.current) return;
    inFlightRef.current = true;
    setLoading(true);
    setSent(trimmed);
    setAnswer(null);
    setError(null);
    try {
      const response = await apiPost<QAResponse>(
        `/api/v1/tenants/${slug}/ask`,
        {
          question: trimmed,
        },
      );
      setAnswer(response);
    } catch (reason: unknown) {
      setError(
        reason instanceof ApiError
          ? reason.message
          : "Request failed unexpectedly.",
      );
    } finally {
      inFlightRef.current = false;
      setLoading(false);
    }
  }

  function handleSubmit(event: FormEvent): void {
    event.preventDefault();
    void submitQuestion(question);
  }

  function handleChipClick(chip: string): void {
    if (inFlightRef.current) return; // keep what is typed in the field
    setQuestion(chip);
    void submitQuestion(chip);
  }

  return (
    <Panel>
      <h2 className="text-base font-semibold">Ask team facts</h2>
      <p className="muted mt-1 text-sm">
        Allowlisted questions grounded only in code-computed team metrics and
        active findings.
      </p>

      <div
        ref={chipsRef}
        className="mt-3 flex flex-wrap gap-2"
        aria-label="Starter questions"
      >
        {STARTER_CHIPS.map((chip) => (
          <button
            key={chip}
            type="button"
            aria-disabled={loading}
            onClick={() => handleChipClick(chip)}
            className="scroll-my-4 rounded-full border border-[var(--control-border)] bg-[var(--surface)] px-3 py-1 text-xs font-medium hover:bg-[var(--surface-subtle)] aria-disabled:opacity-60"
          >
            {chip}
          </button>
        ))}
      </div>

      <form
        ref={formRef}
        onSubmit={handleSubmit}
        className="mt-3 flex flex-wrap gap-2"
      >
        <input
          type="text"
          maxLength={500}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about active findings, PRs awaiting review, cycle time, or stale PRs…"
          aria-label="Ask a question about team facts"
          className="min-w-0 flex-1 scroll-my-4 rounded-lg border border-[var(--control-border)] bg-[var(--surface)] px-3 py-2 text-sm"
        />
        <Button
          type="submit"
          aria-disabled={loading || !question.trim()}
          variant="primary"
          className="scroll-my-4"
        >
          {loading ? "Asking…" : "Ask"}
        </Button>
      </form>

      {/* The scroll margin keeps the result off the edge of the screen. */}
      <div ref={resultRef} className="scroll-my-4">
        {/* Always mounted, so screen readers hear what appears in it. */}
        <div role="status">
          {loading ? (
            <p className="muted mt-3 break-words text-sm [overflow-wrap:anywhere]">
              Asking: {sent}
            </p>
          ) : null}

          {answer ? (
            <div
              className={`mt-4 rounded border p-4 ${
                answer.status === "refusal"
                  ? "border-[var(--control-border)] bg-[var(--surface-subtle)] text-[var(--foreground)]"
                  : "border-[var(--border)] bg-[var(--surface-subtle)]"
              }`}
              data-testid="qa-answer"
            >
              <p className="mb-2 break-words text-sm font-semibold [overflow-wrap:anywhere]">
                Question: {sent}
              </p>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span
                  className={`rounded px-2 py-0.5 font-semibold ${
                    answer.status === "refusal"
                      ? "bg-[var(--border)] text-[var(--foreground)]"
                      : answer.status === "llm"
                        ? "bg-[var(--success-soft)] text-[var(--success-text)]"
                        : "bg-[var(--primary-soft)] text-[var(--primary)]"
                  }`}
                  data-testid="qa-status"
                >
                  {answer.status === "refusal"
                    ? "Refusal"
                    : answer.status === "llm"
                      ? "LLM"
                      : "Template"}
                </span>
                <span className="muted">Provider: {answer.provider}</span>
              </div>
              <p className="mt-2 break-words text-sm leading-relaxed [overflow-wrap:anywhere]">
                {answer.text}
              </p>
              {answer.citations.length > 0 ? (
                <ul className="mt-3 space-y-1 border-t border-[var(--border)] pt-3 text-xs">
                  {answer.citations.map((citation) => (
                    <li key={citation.fact_id} className="break-words">
                      <span className="font-semibold">
                        [{citation.fact_id}]
                      </span>{" "}
                      <span className="muted">({citation.source})</span>{" "}
                      {citation.text}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
        </div>
        {error ? (
          <p
            role="alert"
            className="mt-3 break-words text-sm text-[var(--danger-text)] [overflow-wrap:anywhere]"
          >
            No answer for: {sent}. {error}
          </p>
        ) : null}
      </div>
    </Panel>
  );
}
