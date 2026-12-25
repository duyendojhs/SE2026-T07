import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FindingDetailView } from "@/features/finding-detail/FindingDetailView";
import { ME_READY, stubApi } from "./mockApi";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function jsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response;
}

const finding = {
  id: "f-1",
  rule_id: "stale_pr",
  rule_version: 1,
  severity: "warning",
  confidence: "medium",
  priority_score: 90,
  status: "open",
  title: "Stale open pull requests",
  description: "Two PRs have been open for more than seven days.",
  scope: "team",
  action: "Ask the team to review the oldest PR first.",
  falsification:
    "If both PRs are merged or closed today, the finding no longer applies.",
  evidence: { pr_numbers: [12, 13] },
  metrics: { n: 4, weak_signal: true, oldest_days: 9 },
  evidence_links: ["https://github.com/acme/repo/pull/12"],
  dedupe_key: "stale_pr@v1:team:open",
  detected_at: "2026-12-10T11:00:00+00:00",
  resolved_at: null,
};

describe("finding detail page", () => {
  it.each([
    [
      { module: "src/payments", module_author_count: 1 },
      "Module: src/payments",
    ],
    [{ pr_number: 128 }, "PR #128"],
  ])("names what the finding is about", async (evidence, label) => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: { ...finding, evidence },
      }),
    });
    render(<FindingDetailView findingId="f-1" />);

    expect(await screen.findByText(label)).toHaveClass(
      "[overflow-wrap:anywhere]",
    );
    expect(screen.queryByText(/module_author_count/)).not.toBeInTheDocument();
  });

  it("shows explainability fields and acknowledges the finding", async () => {
    let status = "open";
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: { ...finding, status },
      }),
      "POST /api/v1/tenants/acme/findings/f-1/acknowledge": () => {
        status = "acknowledged";
        return { body: { ...finding, status } };
      },
    });
    const user = userEvent.setup();
    render(<FindingDetailView findingId="f-1" />);

    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Stale open pull requests" }),
      ).toBeVisible(),
    );
    expect(
      screen.getByText(/Ask the team to review the oldest PR/),
    ).toBeVisible();
    expect(
      screen.getByText(
        "No open pull request has been without activity for 14 days or more.",
      ),
    ).toBeVisible();
    expect(
      screen.getByText("Based on 4 pull requests on record"),
    ).toBeVisible();
    expect(screen.getByText("Weak signal")).toBeVisible();
    expect(screen.getByRole("link", { name: /pull\/12/ })).toHaveAttribute(
      "href",
      "https://github.com/acme/repo/pull/12",
    );
    await user.click(
      screen.getByRole("button", { name: "Acknowledge finding" }),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "Acknowledge finding" }),
      ).not.toBeInTheDocument(),
    );
    expect(screen.getByText("Acknowledged")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Finding acknowledged.",
    );
  });

  it("wraps long tokens and stacks metric definition pairs cleanly", async () => {
    const longTitle = "X".repeat(64);
    const longRule = "long_unbreakable_rule_identifier_for_mobile_reflow";
    const longScope = "repo:organization-name/very-long-repository-identifier";
    const longKey = "long_data_field_with_no_spaces_for_mobile";
    const longUrl =
      "https://github.com/organization-name/very-long-repository-identifier/pull/1234567890";
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-long": () => ({
        body: {
          ...finding,
          id: "f-long",
          title: longTitle,
          rule_id: longRule,
          scope: longScope,
          metrics: {
            n: 3,
            [longKey]: { nested_key: "value_without_spaces_1234567890" },
          },
          evidence_links: [longUrl],
        },
      }),
    });
    render(<FindingDetailView findingId="f-long" />);

    const heading = await screen.findByRole("heading", { name: longTitle });
    expect(heading).toHaveClass("break-words", "[overflow-wrap:anywhere]");

    // An unlisted field gets a neutral name; its raw key and value stay hidden.
    expect(screen.queryByText(new RegExp(longKey))).toBeNull();
    const dt = screen.getByText("Other measure");
    const dl = dt.closest("dl");
    expect(dl).toHaveClass("grid-cols-1");
    expect(dl).not.toHaveClass("grid-cols-2");
    expect(dt).toHaveClass(
      "min-w-0",
      "break-words",
      "[overflow-wrap:anywhere]",
    );
    expect(dt.nextElementSibling).toHaveClass(
      "min-w-0",
      "break-words",
      "[overflow-wrap:anywhere]",
    );

    const evidenceLink = screen.getByRole("link", { name: /1234567890/ });
    expect(evidenceLink).toHaveClass("break-all");
    expect(evidenceLink).toHaveAttribute("rel", "noopener noreferrer");
    expect(evidenceLink).toHaveTextContent("(opens in a new tab)");
  });

  it("says when a finding was resolved instead of offering acknowledge", async () => {
    vi.stubEnv("TZ", "Asia/Ho_Chi_Minh");
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: {
          ...finding,
          status: "resolved",
          resolved_at: "2026-12-12T05:00:00+00:00",
        },
      }),
    });
    render(<FindingDetailView findingId="f-1" />);

    expect(
      await screen.findByText("This finding was resolved on Dec 12, 2026."),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: /Acknowledg/i }),
    ).not.toBeInTheDocument();
  });

  it("reloads and keeps focus when the finding was resolved meanwhile", async () => {
    let status = "open";
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: { ...finding, status },
      }),
      "POST /api/v1/tenants/acme/findings/f-1/acknowledge": () => {
        status = "resolved";
        return {
          status: 409,
          body: { detail: "This finding is already resolved." },
        };
      },
    });
    const user = userEvent.setup();
    render(<FindingDetailView findingId="f-1" />);
    const button = await screen.findByRole("button", {
      name: "Acknowledge finding",
    });
    button.focus();
    await user.keyboard("{Enter}");

    expect(await screen.findByText("Resolved")).toBeVisible();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "This finding is already resolved.",
    );
    expect(button).not.toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Stale open pull requests" }),
    ).toHaveFocus();
  });

  it("keeps focus off BODY during Enter acknowledge and prevents double submit", async () => {
    const postDeferred = deferred<Response>();
    const refreshDeferred = deferred<Response>();
    let getCount = 0;
    let postCount = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = (init?.method ?? "GET").toUpperCase();
        if (url.endsWith("/api/v1/me")) {
          return Promise.resolve(jsonResponse(ME_READY));
        }
        if (method === "POST" && url.endsWith("/acknowledge")) {
          postCount += 1;
          return postDeferred.promise;
        }
        getCount += 1;
        if (getCount === 1) {
          return Promise.resolve(jsonResponse(finding));
        }
        return refreshDeferred.promise;
      }),
    );

    const user = userEvent.setup();
    render(<FindingDetailView findingId="f-1" />);

    const button = await screen.findByRole("button", {
      name: "Acknowledge finding",
    });
    button.focus();
    expect(button).toHaveFocus();

    await user.keyboard("{Enter}");
    expect(button).toHaveFocus();
    expect(button).toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveTextContent("Acknowledging…");
    expect(screen.getByRole("status")).toHaveTextContent(
      "Acknowledging finding…",
    );

    // Rapid second activation while POST is in flight must not submit again.
    await user.click(button);
    expect(postCount).toBe(1);

    await act(async () => {
      postDeferred.resolve(
        jsonResponse({ ...finding, status: "acknowledged" }),
      );
      await Promise.resolve();
    });

    // View must not unmount back to "Loading finding..." while GET refreshes.
    const heading = screen.getByRole("heading", {
      name: "Stale open pull requests",
    });
    expect(
      screen.queryByRole("button", { name: /Acknowledg/i }),
    ).not.toBeInTheDocument();
    expect(screen.getByText("Acknowledged")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Finding acknowledged.",
    );
    expect(heading).toHaveFocus();

    // Unrelated focus move before refreshed GET completes must not be stolen.
    const backLink = screen.getByRole("link", { name: "Back to findings" });
    backLink.focus();
    await act(async () => {
      refreshDeferred.resolve(
        jsonResponse({ ...finding, status: "acknowledged" }),
      );
      await Promise.resolve();
    });
    expect(backLink).toHaveFocus();
  });

  it("retains button focus on failed POST and recovers on retry", async () => {
    let attempts = 0;
    let status = "open";
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: { ...finding, status },
      }),
      "POST /api/v1/tenants/acme/findings/f-1/acknowledge": () => {
        attempts += 1;
        if (attempts === 1) {
          return {
            status: 500,
            body: { detail: "Temporary database outage" },
          };
        }
        status = "acknowledged";
        return { body: { ...finding, status } };
      },
    });
    const user = userEvent.setup();
    render(<FindingDetailView findingId="f-1" />);

    const button = await screen.findByRole("button", {
      name: "Acknowledge finding",
    });
    button.focus();
    await user.keyboard("{Enter}");

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/The server had a problem/);
    expect(button).toHaveFocus();
    expect(button).not.toHaveAttribute("aria-disabled", "true");
    expect(button).toHaveAttribute("aria-describedby", alert.id);

    await user.keyboard("{Enter}");
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: /Acknowledg/i }),
      ).not.toBeInTheDocument(),
    );
    expect(
      screen.getByRole("heading", { name: "Stale open pull requests" }),
    ).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Finding acknowledged.",
    );
  });

  it.each([
    [404, "finding not found"],
    [422, [{ msg: "Input should be a valid UUID" }]],
  ])("explains a finding that cannot exist (%i)", async (status, detail) => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        status,
        body: { detail },
      }),
    });
    render(<FindingDetailView findingId="f-1" />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This finding does not exist or is no longer available.",
    );
    expect(
      screen.getByRole("link", { name: "Back to findings" }),
    ).toHaveAttribute("href", "/findings");
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
  });

  it("keeps Retry and offers a way back on other errors", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        status: 500,
        body: { detail: "Service unavailable" },
      }),
    });
    render(<FindingDetailView findingId="f-1" />);

    expect(await screen.findByRole("button", { name: "Retry" })).toBeVisible();
    expect(
      screen.getByRole("link", { name: "Back to findings" }),
    ).toBeVisible();
  });

  it("shows the action once when the description repeats it", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: { ...finding, description: finding.action },
      }),
    });
    render(<FindingDetailView findingId="f-1" />);

    await screen.findByRole("heading", { name: "Stale open pull requests" });
    expect(screen.getAllByText(finding.action)).toHaveLength(1);
  });

  it("announces initial GET errors and restores focus across Retry", async () => {
    let getCount = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => {
        getCount += 1;
        if (getCount <= 2) {
          return { status: 500, body: { detail: "Service unavailable" } };
        }
        return { body: finding };
      },
    });
    const user = userEvent.setup();
    render(<FindingDetailView findingId="f-1" />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The server had a problem. Try again in a moment.",
    );
    const retry = screen.getByRole("button", { name: "Retry" });
    retry.focus();
    await user.keyboard("{Enter}");

    await waitFor(() => expect(getCount).toBe(2));
    const retryAgain = await screen.findByRole("button", { name: "Retry" });
    expect(retryAgain).toHaveFocus();

    await user.keyboard("{Enter}");
    const heading = await screen.findByRole("heading", {
      name: "Stale open pull requests",
    });
    expect(heading).toHaveFocus();
  });

  it("does not steal focus on initial load and respects viewer/member roles", async () => {
    const getDeferred = deferred<Response>();
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/me")) {
          return Promise.resolve(jsonResponse({ ...ME_READY, role: "viewer" }));
        }
        return getDeferred.promise;
      }),
    );

    const { unmount } = render(
      <div>
        <button type="button">Outside control</button>
        <FindingDetailView findingId="f-1" />
      </div>,
    );
    const outside = screen.getByRole("button", { name: "Outside control" });
    outside.focus();

    await act(async () => {
      getDeferred.resolve(jsonResponse({ ...finding, evidence_links: [] }));
      await Promise.resolve();
    });

    expect(
      await screen.findByRole("heading", { name: "Stale open pull requests" }),
    ).toBeVisible();
    expect(outside).toHaveFocus();
    expect(screen.getByText("No direct links.")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Acknowledge finding" }),
    ).not.toBeInTheDocument();
    unmount();

    stubApi({
      "GET /api/v1/me": () => ({ body: { ...ME_READY, role: "member" } }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({ body: finding }),
    });
    render(<FindingDetailView findingId="f-1" />);
    expect(
      await screen.findByRole("button", { name: "Acknowledge finding" }),
    ).toBeVisible();
  });

  it("resets local acknowledge state when switching findings", async () => {
    const secondFinding = {
      ...finding,
      id: "f-2",
      title: "Second open finding",
      status: "open",
    };
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({ body: finding }),
      "GET /api/v1/tenants/acme/findings/f-2": () => ({ body: secondFinding }),
      "POST /api/v1/tenants/acme/findings/f-1/acknowledge": () => ({
        body: { ...finding, status: "acknowledged" },
      }),
    });
    const user = userEvent.setup();
    const { rerender } = render(<FindingDetailView findingId="f-1" />);
    await user.click(
      await screen.findByRole("button", { name: "Acknowledge finding" }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Finding acknowledged.",
    );

    rerender(<FindingDetailView findingId="f-2" />);
    expect(
      await screen.findByRole("heading", { name: "Second open finding" }),
    ).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Acknowledge finding" }),
    ).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("");
  });
});

it("returns to the list with the filters it was opened from", async () => {
  window.history.replaceState(
    null,
    "",
    "/findings/f-1?rule=stale_pr&status=open&other=1",
  );
  stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/findings/f-1": () => ({ body: finding }),
  });
  render(<FindingDetailView findingId="f-1" />);
  expect(
    await screen.findByRole("link", { name: "Back to findings" }),
  ).toHaveAttribute("href", "/findings?rule=stale_pr&status=open");
  window.history.replaceState(null, "", "/");
});

it("explains the finding in order, with its two actions", async () => {
  stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/findings/f-1": () => ({ body: finding }),
  });
  render(<FindingDetailView findingId="f-1" />);
  await screen.findByRole("heading", { name: finding.title });

  expect(
    screen.getAllByRole("heading").map((heading) => heading.textContent),
  ).toEqual([
    finding.title,
    "Why it matters",
    "What to do",
    "Evidence and limits",
    "Measured values",
    "Evidence links",
    "When this no longer applies",
    "How sure this is",
  ]);
  expect(
    screen.getByText(/no recorded recent activity can fall behind/),
  ).toBeVisible();
  expect(screen.getByText("Medium confidence")).toBeVisible();
  expect(
    screen.getByRole("link", { name: "Plan intervention" }),
  ).toHaveAttribute("href", "/coaching?finding=f-1");
});

it.each([
  ["a viewer", "viewer", "open"],
  ["a resolved finding", "owner", "resolved"],
])("offers no actions for %s", async (_case, role, status) => {
  stubApi({
    "GET /api/v1/me": () => ({ body: { ...ME_READY, role } }),
    "GET /api/v1/tenants/acme/findings/f-1": () => ({
      body: { ...finding, status },
    }),
  });
  render(<FindingDetailView findingId="f-1" />);
  await screen.findByRole("heading", { name: finding.title });
  expect(
    screen.queryByRole("link", { name: "Plan intervention" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /Acknowledg/i }),
  ).not.toBeInTheDocument();
});

it.each([
  ["module_coverage_risk", /one recorded author and no recorded review/],
  ["review_concentration", /Most recorded reviews come from few people/],
  ["review_latency", /At least half of the reviewed pull requests/],
  ["review_too_fast", /approved within minutes and without comments/],
  ["stale_issue", /Open issues with no recorded recent activity/],
  ["stale_pr", /Open pull requests with no recorded recent activity/],
  ["wip_limit", /More pull requests are open than the limit/],
])(
  "states what %s records, and any effect only as possible",
  async (rule_id, records) => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/findings/f-1": () => ({
        body: { ...finding, rule_id },
      }),
    });
    render(<FindingDetailView findingId="f-1" />);
    const sentence = await screen.findByText(records);
    expect(sentence).toBeVisible();
    expect(sentence.textContent).toMatch(/\b(can|may)\b/);
  },
);

it("does not take an answer for another finding as done", async () => {
  stubApi({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/findings/f-1": () => ({ body: finding }),
    "POST /api/v1/tenants/acme/findings/f-1/acknowledge": () => ({
      body: { ...finding, id: "f-2", status: "acknowledged" },
    }),
  });
  const user = userEvent.setup();
  render(<FindingDetailView findingId="f-1" />);
  await user.click(
    await screen.findByRole("button", { name: "Acknowledge finding" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Could not confirm finding acknowledgement.",
  );
});
