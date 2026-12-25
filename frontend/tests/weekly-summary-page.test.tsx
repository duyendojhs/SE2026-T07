import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import WeeklySummaryPage from "@/app/(workspace)/weekly-summary/page";
import { jsonBody, ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

function getTargetElement(href: string | null): HTMLElement | null {
  expect(href).toMatch(/^#summary-fact-/);
  return document.getElementById((href ?? "").slice(1));
}

describe("weekly summary page", () => {
  it("renders template output as bullets with safe same-page citation links for consecutive facts", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "template",
          text: "Weekly summary (template): cycle_time_hours is 1.5 hours (n=8). [F1] prs_awaiting_review is 2 prs (n=2). [F2] Finding stale_pr (warning, open): <untrusted>Stale PR. Check review</untrusted>. [F3]",
          provider: "failing",
          citations: [
            {
              fact_id: "F1",
              text: "cycle_time_hours is 1.5 hours (n=8).",
            },
            {
              fact_id: "F2",
              text: "prs_awaiting_review is 2 prs (n=2).",
            },
            {
              fact_id: "F3",
              text: "Finding stale_pr (warning, open): <untrusted>Stale PR. Check review</untrusted>.",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "Team metrics",
      ),
    );
    expect(screen.queryByText(/Provider:/)).toBeNull();

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(3);
    expect(bullets[0]).toHaveTextContent(
      "cycle_time_hours is 1.5 hours (n=8). [F1]",
    );
    expect(bullets[1]).toHaveTextContent(
      "prs_awaiting_review is 2 prs (n=2). [F2]",
    );
    expect(bullets[2]).toHaveTextContent(
      "Finding stale_pr (warning, open): <untrusted>Stale PR. Check review</untrusted>. [F3]",
    );
    expect(summary.querySelector("untrusted")).toBeNull();

    const links = within(summary).getAllByRole("link");
    expect(links).toHaveLength(3);
    const [link1, link2, link3] = links;
    expect(link1).toHaveTextContent("[F1]");
    expect(link2).toHaveTextContent("[F2]");
    expect(link3).toHaveTextContent("[F3]");

    const target1 = getTargetElement(link1.getAttribute("href"));
    const target2 = getTargetElement(link2.getAttribute("href"));
    const target3 = getTargetElement(link3.getAttribute("href"));
    expect(target1).toHaveTextContent("cycle_time_hours is 1.5 hours (n=8).");
    expect(target2).toHaveTextContent("prs_awaiting_review is 2 prs (n=2).");
    expect(target3).toHaveTextContent("Finding stale_pr");
    expect(new Set([target1?.id, target2?.id, target3?.id]).size).toBe(3);

    for (const link of links) {
      expect(link.getAttribute("href")).not.toMatch(/^https?:/i);
    }
  });

  it("renders LLM output with inline punctuation and repeated citations pointing to one target", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Weekly summary: Cycle time is 1.5 hours [F1]. Median cycle time remains 1.5 hours [F1]. prs_awaiting_review is 3 prs (n=3) [F2].",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "cycle_time_hours is 1.5 hours (n=8).",
            },
            {
              fact_id: "F2",
              text: "prs_awaiting_review is 3 prs (n=3).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );
    expect(screen.queryByText(/Provider:/)).toBeNull();

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(3);
    expect(bullets[0]).toHaveTextContent("Cycle time is 1.5 hours [F1].");
    expect(bullets[1]).toHaveTextContent(
      "Median cycle time remains 1.5 hours [F1].",
    );
    expect(bullets[2]).toHaveTextContent(
      "prs_awaiting_review is 3 prs (n=3) [F2].",
    );

    const f1Links = within(summary).getAllByRole("link", { name: /\[F1\]/ });
    expect(f1Links).toHaveLength(2);
    expect(f1Links[0].getAttribute("href")).toBe(
      f1Links[1].getAttribute("href"),
    );
    const f1Target = getTargetElement(f1Links[0].getAttribute("href"));
    expect(f1Target).toHaveTextContent("cycle_time_hours is 1.5 hours (n=8).");

    const f2Link = within(summary).getByRole("link", { name: /\[F2\]/ });
    const f2Target = getTargetElement(f2Link.getAttribute("href"));
    expect(f2Target).toHaveTextContent("prs_awaiting_review is 3 prs (n=3).");
    expect(f2Target?.id).not.toBe(f1Target?.id);

    const citations = within(screen.getByTestId("citations-list")).getAllByRole(
      "listitem",
    );
    expect(citations).toHaveLength(2);
  });

  it("omits unsupported numeric claims without borrowing unknown or next-sentence citations", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Weekly summary: Open PRs is 9. Cycle time is 1.5 hours. [F1] Merged 7 PRs [F99]. Dropped 4 issues. prs_awaiting_review is 2 prs (n=2) [F2].",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "cycle_time_hours is 1.5 hours (n=8).",
            },
            {
              fact_id: "F2",
              text: "prs_awaiting_review is 2 prs (n=2).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(2);
    expect(bullets[0]).toHaveTextContent("Cycle time is 1.5 hours. [F1]");
    expect(bullets[1]).toHaveTextContent(
      "prs_awaiting_review is 2 prs (n=2) [F2].",
    );
    expect(summary).not.toHaveTextContent("Open PRs is 9");
    expect(summary).not.toHaveTextContent("Merged 7 PRs");
    expect(summary).not.toHaveTextContent("Dropped 4 issues");
    expect(summary).not.toHaveTextContent("[F99]");
    expect(within(summary).queryByRole("link", { name: /F99/ })).toBeNull();
  });

  it("shows neutral unavailable copy while retaining status when no supported claims remain", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Weekly summary: Cycle time is 1.5 hours [F99]. Open PRs is 3.",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "cycle_time_hours is 1.5 hours (n=8).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );
    expect(screen.queryByText(/Provider:/)).toBeNull();
    expect(screen.getByTestId("summary-text")).toHaveTextContent(
      "No supported summary claims are available.",
    );
    expect(screen.getByTestId("summary-text")).not.toHaveTextContent("1.5");
    expect(screen.getByTestId("summary-text")).not.toHaveTextContent("3");
  });

  it("separates semicolon-delimited claims and preserves untrusted title punctuation", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Open PRs: 8; cycle time: 1.5 hours [F1]. Finding stale_pr (warning, open): <untrusted>Stale PR; check review</untrusted>. [F2]",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "Cycle time is 1.5 hours (n=8).",
            },
            {
              fact_id: "F2",
              text: "Finding stale_pr (warning, open): <untrusted>Stale PR; check review</untrusted>.",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(2);
    expect(bullets[0]).toHaveTextContent("cycle time: 1.5 hours [F1].");
    expect(summary).not.toHaveTextContent("Open PRs: 8");
    expect(bullets[1]).toHaveTextContent(
      "Finding stale_pr (warning, open): <untrusted>Stale PR; check review</untrusted>. [F2]",
    );

    const f1Link = within(bullets[0]).getByRole("link", { name: /\[F1\]/ });
    expect(getTargetElement(f1Link.getAttribute("href"))).toHaveTextContent(
      "Cycle time is 1.5 hours (n=8).",
    );
    const f2Link = within(bullets[1]).getByRole("link", { name: /\[F2\]/ });
    expect(getTargetElement(f2Link.getAttribute("href"))).toHaveTextContent(
      "Finding stale_pr (warning, open): <untrusted>Stale PR; check review</untrusted>.",
    );
  });

  it("separates semicolon-delimited claims without a following space", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Open PRs: 8;cycle time: 1.5 hours [F1].",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "Cycle time is 1.5 hours (n=8).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(1);
    expect(bullets[0]).toHaveTextContent("cycle time: 1.5 hours [F1].");
    expect(summary).not.toHaveTextContent("Open PRs: 8");

    const links = within(summary).getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(getTargetElement(links[0].getAttribute("href"))).toHaveTextContent(
      "Cycle time is 1.5 hours (n=8).",
    );
  });

  it("attaches a citation-only next line to the previous sentence without creating a standalone bullet", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Cycle time is 1.5 hours.\n[F1]",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "Cycle time is 1.5 hours (n=8).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(1);
    expect(bullets[0]).toHaveTextContent("Cycle time is 1.5 hours. [F1]");
    expect(bullets[0].textContent?.trim()).not.toBe("[F1]");

    const f1Link = within(bullets[0]).getByRole("link", { name: /\[F1\]/ });
    expect(getTargetElement(f1Link.getAttribute("href"))).toHaveTextContent(
      "Cycle time is 1.5 hours (n=8).",
    );
  });

  it("shows unavailable copy without a narrative list when a blank line separates a citation-only line", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Cycle time is 1.5 hours.\n\n[F1]",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "Cycle time is 1.5 hours (n=8).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );

    const summary = screen.getByTestId("summary-text");
    expect(summary).toHaveTextContent(
      "No supported summary claims are available.",
    );
    expect(within(summary).queryByRole("list")).toBeNull();
    expect(within(summary).queryByRole("listitem")).toBeNull();
    expect(within(summary).queryByRole("link")).toBeNull();
  });

  it("discards a leading orphan citation-only line before a cited sentence", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "[F1]\nCycle time is 1.5 hours [F1].",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "Cycle time is 1.5 hours (n=8).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(1);
    expect(bullets[0]).toHaveTextContent("Cycle time is 1.5 hours [F1].");

    const links = within(summary).getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(getTargetElement(links[0].getAttribute("href"))).toHaveTextContent(
      "Cycle time is 1.5 hours (n=8).",
    );
  });

  it("keeps a next-line sentence citation with the new sentence", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Cycle time is 1.5 hours.\nOpen PRs is 2 [F2].",
          provider: "recording",
          citations: [
            {
              fact_id: "F1",
              text: "Cycle time is 1.5 hours (n=8).",
            },
            {
              fact_id: "F2",
              text: "prs_awaiting_review is 2 prs (n=2).",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "AI-assisted",
      ),
    );

    const summary = screen.getByTestId("summary-text");
    const bullets = within(summary).getAllByRole("listitem");
    expect(bullets).toHaveLength(1);
    expect(bullets[0]).toHaveTextContent("Open PRs is 2 [F2].");
    expect(summary).not.toHaveTextContent("Cycle time is 1.5 hours");

    const f2Link = within(bullets[0]).getByRole("link", { name: /\[F2\]/ });
    expect(getTargetElement(f2Link.getAttribute("href"))).toHaveTextContent(
      "prs_awaiting_review is 2 prs (n=2).",
    );
  });

  it("shows a refusal without citations", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "Weekly summary refused: not enough data in facts.",
          provider: "none",
          citations: [],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "Not answered",
      ),
    );
    expect(screen.getByTestId("summary-text")).toHaveTextContent(
      "not enough data",
    );
    expect(
      screen.getByText("No facts were cited in this summary."),
    ).toBeVisible();
    expect(screen.queryByText(/Provider:/)).toBeNull();
  });

  it("shows a loading failure and reloads on retry", async () => {
    let attempts = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => {
        attempts += 1;
        if (attempts === 1) {
          return { status: 500, body: { detail: "provider exploded" } };
        }
        return {
          body: {
            status: "template",
            text: "Weekly summary (template): Cycle time is 1.5 hours. [F1]",
            provider: "mock",
            citations: [
              { fact_id: "F1", text: "Cycle time is 1.5 hours (n=8)." },
            ],
          },
        };
      },
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await waitFor(() =>
      expect(
        screen.getByText("The server had a problem. Try again in a moment."),
      ).toBeVisible(),
    );
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(screen.getByTestId("summary-status")).toHaveTextContent(
        "Team metrics",
      ),
    );
    expect(attempts).toBe(2);
  });

  it("announces summary error, restores Retry focus across failure/recovery, and wraps long tokens", async () => {
    let attempts = 0;
    const longProvider = "provider-" + "P".repeat(64);
    const longClaim = "A".repeat(64);
    const longFact = "https://github.com/org/repo/pull/123 " + "Z".repeat(64);
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => {
        attempts += 1;
        if (attempts <= 2) {
          return { status: 500, body: { detail: "Summary outage" } };
        }
        return {
          body: {
            status: "llm",
            text: `Weekly summary (llm): ${longClaim} [F1]`,
            provider: longProvider,
            citations: [{ fact_id: "F1", text: longFact }],
          },
        };
      },
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The server had a problem. Try again in a moment.",
    );
    const retry = screen.getByRole("button", { name: "Retry" });
    expect(retry).toHaveClass("border-[var(--control-border)]");
    retry.focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByRole("button", { name: "Retry" })).toHaveFocus();

    await user.keyboard("{Enter}");
    const statusBadge = await screen.findByTestId("summary-status");
    expect(statusBadge.closest("div[tabindex='-1']")).toHaveFocus();
    // The provider's name is not shown at all.
    expect(screen.queryByText(new RegExp(longProvider))).toBeNull();
    expect(
      within(screen.getByTestId("summary-text")).getByRole("listitem"),
    ).toHaveClass("break-words", "[overflow-wrap:anywhere]");
    expect(
      within(screen.getByTestId("citations-list")).getByRole("listitem"),
    ).toHaveClass("break-words", "[overflow-wrap:anywhere]");
  });

  it("submits starter chip and custom questions in Facts Q&A and renders citations or refusal", async () => {
    const questions: string[] = [];
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "template",
          text: "Weekly summary (template): Cycle time is 1.5 hours. [F1]",
          provider: "mock",
          citations: [
            { fact_id: "F1", text: "Cycle time is 1.5 hours (n=8)." },
          ],
        },
      }),
      "POST /api/v1/tenants/acme/ask": (init) => {
        const body = jsonBody(init) as { question: string };
        questions.push(body.question);
        if (body.question === "Active findings") {
          return {
            body: {
              status: "template",
              text: "There is 1 active finding. [F1]",
              provider: "mock",
              tool: "active_findings",
              as_of: "2026-12-24T00:00:00Z",
              citations: [
                {
                  fact_id: "F1",
                  text: "Finding stale_pr (warning, open): PR #12 stale.",
                  source: "finding:stale_pr",
                },
              ],
            },
          };
        }
        return {
          body: {
            status: "refusal",
            text: "I can answer only the allowlisted team metrics and active-findings questions.",
            provider: "none",
            tool: null,
            as_of: "2026-12-24T00:00:00Z",
            citations: [],
          },
        };
      },
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.click(screen.getByRole("button", { name: "Active findings" }));

    const firstAnswer = await screen.findByTestId("qa-answer");
    expect(within(firstAnswer).getByTestId("qa-status")).toHaveTextContent(
      "Team metrics",
    );
    expect(within(firstAnswer).queryByText(/Provider:/)).toBeNull();
    expect(
      within(firstAnswer).getByText(/\(Finding: Stale pull requests\)/),
    ).toBeVisible();
    expect(
      within(firstAnswer).getByText(/Finding stale_pr \(warning, open\)/),
    ).toBeVisible();

    const input = screen.getByLabelText("Ask a question about team facts");
    await user.clear(input);
    await user.type(input, "Who is the slowest developer?");
    await user.click(screen.getByRole("button", { name: "Ask" }));

    await waitFor(() =>
      expect(screen.getAllByTestId("qa-answer")).toHaveLength(2),
    );
    const secondAnswer = screen.getAllByTestId("qa-answer")[1];
    expect(within(secondAnswer).getByTestId("qa-status")).toHaveTextContent(
      "Not answered",
    );
    expect(secondAnswer).toHaveTextContent("allowlisted team metrics");
    expect(secondAnswer).toHaveTextContent("No person is scored or ranked.");
    expect(secondAnswer).toHaveTextContent("Try asking about active findings");
    expect(secondAnswer.querySelector('[data-refusal="true"]')).not.toBeNull();
    expect(questions).toEqual([
      "Active findings",
      "Who is the slowest developer?",
    ]);
  });

  it("groups delivery and risk claims into separate sections and hides empty sections", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "template",
          text: "Weekly summary: The median pull request cycle time is 1.5 hours, based on 8 merged pull requests. [F1] Open finding, warning severity: Stale pull requests. [F2]",
          provider: "template",
          citations: [
            {
              fact_id: "F1",
              text: "The median pull request cycle time is 1.5 hours, based on 8 merged pull requests.",
            },
            {
              fact_id: "F2",
              text: "Open finding, warning severity: Stale pull requests.",
            },
          ],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    const summary = await screen.findByTestId("summary-text");
    const delivery = within(summary).getByRole("region", {
      name: "Team measures",
    });
    const risks = within(summary).getByRole("region", {
      name: "Risks and findings to address",
    });
    expect(delivery).toHaveTextContent("median pull request cycle time");
    expect(risks).toHaveTextContent("Stale pull requests");
    expect(screen.queryByText(/Weekly summary \(template\)/)).toBeNull();
  });

  it("opens, focuses, and dismisses interactive citation highlights via click, Escape, and second press", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "template",
          text: "The median pull request cycle time is 1.5 hours. [F1] Review concentration is 0.4. [F2]",
          provider: "template",
          citations: [
            { fact_id: "F1", text: "Median cycle time is 1.5 hours." },
            { fact_id: "F2", text: "Review concentration is 0.4." },
          ],
        },
      }),
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    const f1Link = await screen.findByRole("link", { name: "Citation [F1]" });
    const f1Row = getTargetElement(f1Link.getAttribute("href"))!;

    await user.click(f1Link);
    expect(f1Row).toHaveAttribute("data-highlighted", "true");
    expect(f1Row).toHaveFocus();
    expect(f1Link).toHaveAttribute("aria-current", "location");

    await user.keyboard("{Escape}");
    expect(f1Row).not.toHaveAttribute("data-highlighted");
    expect(f1Link).toHaveFocus();

    await user.click(f1Link);
    expect(f1Row).toHaveAttribute("data-highlighted", "true");
    await user.click(f1Link);
    expect(f1Row).not.toHaveAttribute("data-highlighted");
    expect(f1Link).toHaveFocus();

    await user.click(f1Link);
    await user.click(screen.getByRole("button", { name: "Clear highlight" }));
    expect(f1Row).not.toHaveAttribute("data-highlighted");
    expect(f1Link).toHaveFocus();
  });

  it("shows a friendly rate-limit message on 429 summary errors and keeps Retry", async () => {
    let attempts = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => {
        attempts += 1;
        if (attempts === 1) {
          return { status: 429, body: { detail: "rate_limited" } };
        }
        return {
          body: {
            status: "template",
            text: "Review concentration is 0.4. [F1]",
            provider: "template",
            citations: [
              { fact_id: "F1", text: "Review concentration is 0.4." },
            ],
          },
        };
      },
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many requests right now. Please wait a moment and try again.",
    );
    expect(screen.queryByText("rate_limited")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId("summary-status")).toHaveTextContent(
      "Team metrics",
    );
    expect(attempts).toBe(2);
  });

  it("uses truthful badge tones for mock, AI-assisted, and refusal summaries", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "llm",
          text: "Reviews were steady [F1].",
          provider: "mock",
          citations: [{ fact_id: "F1", text: "Reviews were steady." }],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    const badge = await screen.findByTestId("summary-status");
    expect(badge).toHaveTextContent("Team metrics");
    expect(badge).toHaveClass("bg-[var(--primary-soft)]");
  });
});

describe("Ask team facts", () => {
  const field = () => screen.getByLabelText("Ask a question about team facts");
  const chip = (name: string) => screen.getByRole("button", { name });

  // Every ask stays pending until it is settled, and is counted.
  function holdAsks() {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "None.",
          provider: "none",
          citations: [],
        },
      }),
    });
    const other = globalThis.fetch;
    const asked: Array<(status?: number) => Promise<void>> = [];
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => {
      if (!String(input).endsWith("/ask")) return other(input, init);
      const { question } = jsonBody(init) as { question: string };
      return new Promise<Response>((resolve) =>
        asked.push((status = 200) =>
          act(async () =>
            resolve(
              new Response(
                JSON.stringify(
                  status === 200
                    ? {
                        status: "template",
                        text: `Facts for ${question}.`,
                        provider: "mock",
                        citations: [],
                      }
                    : { detail: "Ask outage" },
                ),
                { status },
              ),
            ),
          ),
        ),
      );
    });
    return asked;
  }

  it("names the question that was sent, not the text now in the field", async () => {
    const asked = holdAsks();
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.click(chip("Stale PRs"));
    await user.clear(field());
    await user.type(field(), "something else");
    await asked[0]();

    const answer = screen.getByTestId("qa-answer");
    expect(answer).toHaveTextContent("Question: Stale PRs");
    expect(answer).not.toHaveTextContent("something else");
    expect(field()).toHaveValue("something else");
  });

  it("announces the running question and the answer, keeping focus", async () => {
    const asked = holdAsks();
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    chip("Stale PRs").focus();
    await user.keyboard("{Enter}");
    const live = screen.getByText("Asking: Stale PRs").closest("[role=log]");
    expect(live).not.toBeNull();
    expect(chip("Stale PRs")).toHaveFocus();
    expect(scrolled).toHaveBeenCalled();

    scrolled.mockClear();
    await asked[0]();
    expect(screen.getByTestId("qa-answer").closest("[role=log]")).toBe(live);
    expect(chip("Stale PRs")).toHaveFocus();
    expect(scrolled).toHaveBeenCalled();
    delete (Element.prototype as Partial<Element>).scrollIntoView;
  });

  it.each([
    ["a starter question", true],
    ["something outside the panel", false],
  ])(
    "brings %s back into view after the result only if it is in the panel",
    async (_name, inPanel) => {
      const asked = holdAsks();
      const scrolled: Element[] = [];
      Element.prototype.scrollIntoView = function (this: Element) {
        scrolled.push(this);
      };
      const user = userEvent.setup();
      render(<WeeklySummaryPage />);

      await screen.findByRole("heading", { name: "Ask about your team" });
      await user.click(chip("Stale PRs"));
      const outside = document.createElement("button");
      document.body.append(outside);
      const focused = inPanel ? chip("Stale PRs") : outside;
      focused.focus();
      scrolled.length = 0;
      await asked[0]();

      const result = screen.getByTestId("qa-answer").closest("[role=log]")!;
      const box = result.parentElement;
      // Last comes the newest question, so it wins over the pressed button.
      const newest = screen.getByText("Question:").parentElement;
      expect(scrolled).toEqual(
        inPanel ? [box, focused, newest] : [box, newest],
      );
      expect(focused).toHaveFocus();
      outside.remove();
      delete (Element.prototype as Partial<Element>).scrollIntoView;
    },
  );

  it("sends nothing on a second press while a question runs", async () => {
    const asked = holdAsks();
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.type(field(), "My question");
    const ask = screen.getByRole("button", { name: "Ask" });
    await user.click(ask);
    await user.click(ask);
    await user.click(chip("Stale PRs"));
    expect(field()).toHaveValue("");
    await user.type(field(), "Next one{Enter}");
    expect(asked).toHaveLength(1);
    expect(field()).toHaveValue("Next one");

    await user.clear(field());
    ask.focus();
    await asked[0]();
    expect(ask).toHaveFocus();
    await user.click(ask); // an empty field sends nothing
    expect(asked).toHaveLength(1);
  });

  it("keeps earlier answers in the conversation while a new question runs and says which one failed", async () => {
    const asked = holdAsks();
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.click(chip("Active findings"));
    await asked[0]();
    await user.click(chip("Median cycle time"));
    expect(screen.getByText("Facts for Active findings.")).toBeVisible();
    screen.getByText("Asking: Median cycle time");

    await asked[1](500);
    expect(screen.getByTestId("qa-error")).toHaveTextContent(
      "No answer for “Median cycle time”. The server had a problem.",
    );
    expect(screen.queryByText("Asking: Median cycle time")).toBeNull();
    expect(screen.getByText("Facts for Active findings.")).toBeVisible();
    expect(field()).toHaveValue("");
  });

  it("leaves what is typed alone when a suggested question is asked", async () => {
    holdAsks();
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.type(field(), "half a question");
    await user.click(chip("Stale PRs"));
    expect(field()).toHaveValue("half a question");
  });

  it("keeps Ask readable when the field is empty and goes to the field", async () => {
    const asked = holdAsks();
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    const ask = screen.getByRole("button", { name: "Ask" });
    expect(ask).toHaveAttribute("aria-disabled", "false");
    await user.click(ask);
    expect(field()).toHaveFocus();
    expect(asked).toHaveLength(0);
    expect(field()).toHaveAttribute("placeholder", "Ask about your team…");
  });

  it("sends a failed question again without typing it", async () => {
    const asked = holdAsks();
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.type(field(), "My question{Enter}");
    await asked[0](500);
    await user.type(field(), "another");
    await user.click(screen.getByRole("button", { name: "Ask again" }));
    expect(screen.getByText("Asking: My question")).toBeVisible();
    await asked[1]();
    expect(screen.getByText("Facts for My question.")).toBeVisible();
    expect(field()).toHaveValue("another");
  });

  it("adds no second stop after a question that ends with its own mark", async () => {
    const asked = holdAsks();
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.type(field(), "What changed?{Enter}");
    await asked[0](500);
    expect(screen.getByTestId("qa-error").textContent).toBe(
      "No answer for “What changed?” The server had a problem. Try again in a moment.",
    );
  });

  it("shows only backend-supported starter questions and marks Rank top contributor as a refusal example", async () => {
    const asked: string[] = [];
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "None.",
          provider: "none",
          citations: [],
        },
      }),
      "POST /api/v1/tenants/acme/ask": (init) => {
        const body = jsonBody(init) as { question: string };
        asked.push(body.question);
        return {
          body: {
            status: "refusal",
            text: "I can only answer questions about the team's measures and active findings.",
            provider: "none",
            tool: null,
            as_of: "2026-12-25T00:00:00Z",
            citations: [],
          },
        };
      },
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    const suggestedGroup = await screen.findByRole("group", {
      name: "Suggested questions",
    });
    expect(
      within(suggestedGroup)
        .getAllByRole("button")
        .map((button) => button.textContent?.trim()),
    ).toEqual([
      "Active findings",
      "PRs awaiting review",
      "Median cycle time",
      "Merged PRs last week",
      "Stale PRs",
      "Stale issues",
      "Open WIP PRs",
    ]);
    expect(screen.queryByText("When will v1.2 finish?")).toBeNull();
    expect(screen.queryByText("Active working agreements?")).toBeNull();
    expect(screen.queryByText("Perception gap summary?")).toBeNull();

    const refusalGroup = screen.getByRole("group", {
      name: "Policy refusal example",
    });
    const rankChip = within(refusalGroup).getByRole("button", {
      name: /Rank top contributor/,
    });
    expect(rankChip).toHaveAttribute("data-policy-example", "refusal");
    expect(rankChip).toHaveTextContent("Won’t answer");
    expect(rankChip).toHaveAttribute("aria-describedby");

    await user.click(rankChip);
    const answer = await screen.findByTestId("qa-answer");
    expect(asked).toEqual(["Rank top contributor"]);
    expect(within(answer).getByTestId("qa-status")).toHaveTextContent(
      "Not answered",
    );
    expect(answer).toHaveTextContent("No person is scored or ranked.");
    expect(answer).toHaveTextContent("Try asking about active findings");
  });

  it("keeps the conversation in memory only and clears it on request", async () => {
    const localSet = vi.spyOn(Storage.prototype, "setItem");
    const startUrl = window.location.href;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "None.",
          provider: "none",
          citations: [],
        },
      }),
      "POST /api/v1/tenants/acme/ask": () => ({
        body: {
          status: "template",
          text: "Two stale pull requests [F1].",
          provider: "template",
          tool: "stale_pr_count",
          as_of: "2026-12-25T00:00:00Z",
          citations: [],
        },
      }),
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.click(chip("Stale PRs"));
    await screen.findByTestId("qa-answer");
    expect(localSet).not.toHaveBeenCalled();
    expect(window.location.href).toBe(startUrl);
    expect(document.cookie).toBe("");

    await user.click(
      screen.getByRole("button", { name: "Clear conversation" }),
    );
    expect(screen.queryByTestId("qa-answer")).toBeNull();
    expect(screen.getByText("Conversation cleared.")).toBeVisible();
    localSet.mockRestore();
  });

  it("shows a friendly rate-limit message on 429 Q&A responses", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "None.",
          provider: "none",
          citations: [],
        },
      }),
      "POST /api/v1/tenants/acme/ask": () => ({
        status: 429,
        body: { detail: "rate_limited" },
      }),
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.click(chip("Stale PRs"));
    const alert = await screen.findByTestId("qa-error");
    expect(alert).toHaveTextContent(
      "Too many questions right now. Please wait a moment and try again.",
    );
    expect(alert).not.toHaveTextContent("rate_limited");
  });

  // The built-in mock writes no AI text, yet its summary arrives as "llm".
  it.each([
    ["mock", "Team metrics"],
    ["openai", "AI-assisted"],
  ])(
    "marks an llm summary and answer from %s as %s",
    async (provider, kind) => {
      const written = {
        status: "llm",
        text: "Reviews were steady [F1].",
        provider,
        citations: [{ fact_id: "F1", text: "Reviews were steady." }],
      };
      stubApi({
        "GET /api/v1/me": () => ({ body: ME_READY }),
        "GET /api/v1/tenants/acme/weekly-summary": () => ({ body: written }),
        "POST /api/v1/tenants/acme/ask": () => ({
          body: {
            ...written,
            tool: null,
            as_of: "2026-12-24T00:00:00Z",
            citations: [{ ...written.citations[0], source: "findings:active" }],
          },
        }),
      });
      const user = userEvent.setup();
      render(<WeeklySummaryPage />);

      expect(await screen.findByTestId("summary-status")).toHaveTextContent(
        kind,
      );
      await user.click(screen.getByRole("button", { name: "Active findings" }));
      expect(await screen.findByTestId("qa-status")).toHaveTextContent(kind);
    },
  );

  it("keeps metrics, zero or not, out of the risks and lists only findings", async () => {
    const facts = [
      "There are 0 stale pull requests, based on 12 pull requests on record.",
      "There are 3 stale issues, based on 9 issues on record.",
      "Open finding, warning severity: Stale pull requests.",
      "Acknowledged finding, high severity: Slow first reviews.",
      "Finding with unknown status, low severity: Other finding type.",
    ].map((text, index) => ({ fact_id: `F${index + 1}`, text }));
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "template",
          text: facts.map((f) => `${f.text} [${f.fact_id}]`).join("\n"),
          provider: "mock",
          citations: facts,
        },
      }),
    });
    render(<WeeklySummaryPage />);

    const summary = await screen.findByTestId("summary-text");
    const measures = within(summary).getByRole("region", {
      name: "Team measures",
    });
    const risks = within(summary).getByRole("region", {
      name: "Risks and findings to address",
    });
    expect(within(measures).getAllByRole("listitem")).toHaveLength(2);
    expect(within(risks).getAllByRole("listitem")).toHaveLength(3);
    expect(risks).not.toHaveTextContent("0 stale");
    expect(risks).not.toHaveTextContent("3 stale");
  });

  it("says once that the conversation is not saved, and promises no more", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "template",
          text: "Reviews were steady [F1].",
          provider: "mock",
          citations: [{ fact_id: "F1", text: "Reviews were steady." }],
        },
      }),
    });
    render(<WeeklySummaryPage />);

    await screen.findByTestId("summary-text");
    expect(
      screen.getAllByText(/cleared when you reload|cleared on reload/),
    ).toHaveLength(1);
    expect(document.body).not.toHaveTextContent(/stay in this browser tab/);
    expect(document.body).not.toHaveTextContent(/never names a person/);
  });

  it("announces each new turn in a log, and an error only once", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "None.",
          provider: "none",
          citations: [],
        },
      }),
      "POST /api/v1/tenants/acme/ask": () => ({
        status: 500,
        body: { detail: "boom" },
      }),
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    const log = await screen.findByRole("log");
    expect(log).not.toHaveAttribute("aria-atomic", "true");
    await user.click(screen.getByRole("button", { name: "Stale PRs" }));
    expect(await within(log).findByTestId("qa-error")).toHaveTextContent(
      "No answer for “Stale PRs”.",
    );
    expect(within(log).queryByRole("alert")).toBeNull();
  });

  it("moves focus to the question field after clearing by keyboard", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/weekly-summary": () => ({
        body: {
          status: "refusal",
          text: "None.",
          provider: "none",
          citations: [],
        },
      }),
      "POST /api/v1/tenants/acme/ask": () => ({
        status: 500,
        body: { detail: "boom" },
      }),
    });
    const user = userEvent.setup();
    render(<WeeklySummaryPage />);

    await screen.findByRole("heading", { name: "Ask about your team" });
    await user.click(screen.getByRole("button", { name: "Stale PRs" }));
    await screen.findByTestId("qa-error");
    screen.getByRole("button", { name: "Clear conversation" }).focus();
    await user.keyboard("{Enter}");

    expect(screen.getByText("Conversation cleared.")).toBeVisible();
    expect(
      screen.getByLabelText("Ask a question about team facts"),
    ).toHaveFocus();
  });
});

it("leaves the shape of the status badge to the shared Badge", async () => {
  stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/weekly-summary": () => ({
      body: {
        status: "template",
        text: "Weekly summary (template): Cycle time is 1.5 hours. [F1]",
        provider: "mock",
        citations: [{ fact_id: "F1", text: "Cycle time is 1.5 hours (n=8)." }],
      },
    }),
  });
  render(<WeeklySummaryPage />);
  const badge = await screen.findByTestId("summary-status");
  expect(badge).toHaveClass("rounded-md");
  expect(badge).not.toHaveClass("rounded-full");
});
