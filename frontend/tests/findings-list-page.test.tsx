import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FindingsListView } from "@/features/findings/FindingsListView";

// As in Next.js: the search parameters follow history.replaceState.
vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  const subscribe = (notify: () => void) => {
    window.addEventListener("addresschange", notify);
    return () => window.removeEventListener("addresschange", notify);
  };
  return {
    useSearchParams: () =>
      new URLSearchParams(
        useSyncExternalStore(subscribe, () => window.location.search),
      ),
  };
});

beforeEach(() => {
  window.history.replaceState(null, "", "/findings");
  const replace = window.history.replaceState.bind(window.history);
  vi.spyOn(window.history, "replaceState").mockImplementation((...args) => {
    replace(...args);
    window.dispatchEvent(new Event("addresschange"));
  });
});

const me = {
  github_id: 1,
  login: "synthetic-member",
  tenant_slug: "another-team",
  role: "member",
  member_id: null,
  authorized: true,
};
const finding = (id: string, title: string) => ({
  id,
  title,
  severity: "warning",
  status: "open",
  rule_id: "stale_pr",
  rule_version: 1,
  detected_at: "2026-12-10T00:00:00Z",
  metrics: {},
  evidence_links: [],
});
const first = finding(
  "11111111-1111-4111-8111-111111111111",
  "First team finding",
);
const second = finding(
  "22222222-2222-4222-8222-222222222222",
  "Second team finding",
);
const filtered = finding(
  "33333333-3333-4333-8333-333333333333",
  "Filtered team finding",
);
type RequestRecord = { url: URL; init?: RequestInit };

function mockRequests(
  findings: (url: URL, count: number) => Promise<Response> | Response,
  session: Response = Response.json(me),
) {
  const requests: RequestRecord[] = [];
  let listCount = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      requests.push({ url, init });
      if (url.pathname === "/api/v1/me")
        return Promise.resolve(session.clone());
      if (url.pathname === "/api/v1/tenants/another-team/findings") {
        return Promise.resolve(findings(url, ++listCount));
      }
      throw new Error(`Unexpected request: ${url.pathname}`);
    }),
  );
  return requests;
}

const lists = (requests: RequestRecord[]) =>
  requests.filter(({ url }) => url.pathname.endsWith("/findings"));
const query = (url: URL) => [...url.searchParams.entries()];
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Findings list filters", () => {
  it("names the module or pull request in each link", async () => {
    const title = "Module touched by one person with no reviews";
    const rows = [
      { evidence: { module: "src/payments", module_author_count: 1 } },
      { evidence: { module: "src/auth" } },
      { evidence: { pr_number: 128 } },
      { evidence: { module: "", pr_number: "128" } },
    ].map((extra, index) => ({ ...finding(`row-${index}`, title), ...extra }));
    mockRequests(() => Response.json(rows));
    render(<FindingsListView />);
    // Four findings of one kind start as three.
    await userEvent.click(
      await screen.findByRole("button", { name: "Show all 4" }),
    );
    screen.getByRole("link", { name: `${title} Module: src/payments` });
    expect(
      screen.getByRole("link", { name: `${title} Module: src/auth` }),
    ).toBeVisible();
    expect(
      screen.getByRole("link", { name: `${title} PR #128` }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: title })).toBeVisible();
  });

  it("uses the session tenant, keeps response order, and starts without query", async () => {
    const requests = mockRequests(() => Response.json([second, first]));
    render(<FindingsListView />);
    await screen.findByRole("link", { name: second.title });
    expect(
      screen
        .getAllByRole("link", { name: /^\w+ team finding/i })
        .map((link) => link.textContent),
    ).toEqual([second.title, first.title]);
    expect(screen.getByRole("link", { name: first.title })).toHaveAttribute(
      "href",
      `/findings/${first.id}`,
    );
    expect(screen.getByLabelText("Severity")).toHaveValue("");
    expect(screen.getByLabelText("Status")).toHaveValue("");
    expect(screen.getByLabelText("Severity")).toHaveAttribute(
      "id",
      "findings-severity",
    );
    expect(screen.getByLabelText("Status")).toHaveAttribute(
      "id",
      "findings-status",
    );
    expect(
      screen.getByRole("button", { name: "Clear filters" }),
    ).toBeDisabled();
    expect(lists(requests)).toHaveLength(1);
    expect(lists(requests)[0].url.pathname).toBe(
      "/api/v1/tenants/another-team/findings",
    );
    expect(lists(requests)[0].url.search).toBe("");
    expect(lists(requests)[0].init?.credentials).toBe("include");
    expect(lists(requests)[0].init?.method).toBe("GET");
  });

  it("maps all options and sends only selected keys, including resolved", async () => {
    const requests = mockRequests((url) =>
      Response.json(url.search ? [filtered] : [first]),
    );
    const user = userEvent.setup();
    render(<FindingsListView />);
    await screen.findByRole("link", { name: first.title });
    expect(
      [...screen.getByLabelText<HTMLSelectElement>("Severity").options].map(
        ({ value }) => value,
      ),
    ).toEqual(["", "critical", "high", "warning", "medium", "low", "info"]);
    expect(
      [...screen.getByLabelText<HTMLSelectElement>("Status").options].map(
        ({ value }) => value,
      ),
    ).toEqual(["", "open", "acknowledged", "resolved"]);
    await user.selectOptions(screen.getByLabelText("Severity"), "warning");
    await screen.findByRole("link", { name: filtered.title });
    expect(
      screen.queryByRole("link", { name: first.title }),
    ).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Status"), "acknowledged");
    await waitFor(() =>
      expect(query(lists(requests).at(-1)!.url)).toEqual([
        ["severity", "warning"],
        ["status", "acknowledged"],
      ]),
    );
    await user.selectOptions(screen.getByLabelText("Severity"), "");
    await waitFor(() =>
      expect(query(lists(requests).at(-1)!.url)).toEqual([
        ["status", "acknowledged"],
      ]),
    );
    await user.selectOptions(screen.getByLabelText("Status"), "resolved");
    await waitFor(() =>
      expect(query(lists(requests).at(-1)!.url)).toEqual([
        ["status", "resolved"],
      ]),
    );
    for (const request of lists(requests))
      expect(new Set(request.url.searchParams.keys()).size).toBe(
        request.url.searchParams.size,
      );
  });

  it("clears both filters in one request and distinguishes empty states", async () => {
    const requests = mockRequests(() => Response.json([]));
    const user = userEvent.setup();
    render(<FindingsListView />);
    expect(
      await screen.findByText("No findings have been detected yet."),
    ).toBeVisible();
    await user.selectOptions(screen.getByLabelText("Severity"), "warning");
    await screen.findByText("No findings match the selected filters.");
    await user.selectOptions(screen.getByLabelText("Status"), "open");
    await waitFor(() =>
      expect(query(lists(requests).at(-1)!.url)).toEqual([
        ["severity", "warning"],
        ["status", "open"],
      ]),
    );
    const before = lists(requests).length;
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(lists(requests)).toHaveLength(before + 1));
    expect(lists(requests).at(-1)!.url.search).toBe("");
    expect(
      screen.getByRole("button", { name: "Clear filters" }),
    ).toBeDisabled();
  });

  it("keeps selections on error and retries the same query", async () => {
    const requests = mockRequests((url, count) =>
      count === 2
        ? Response.json({ detail: "Synthetic failure" }, { status: 503 })
        : Response.json(url.search ? [filtered] : [first]),
    );
    const user = userEvent.setup();
    render(<FindingsListView />);
    await screen.findByRole("link", { name: first.title });
    await user.selectOptions(screen.getByLabelText("Severity"), "warning");
    await screen.findByText("The server had a problem. Try again in a moment.");
    expect(screen.getByLabelText("Severity")).toHaveValue("warning");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByRole("link", { name: filtered.title });
    expect(lists(requests).at(-1)!.url.search).toBe("?severity=warning");
  });

  it("ignores an old response after a newer selection succeeds", async () => {
    let finish: (response: Response) => void = () => {};
    const requests = mockRequests((url, count) =>
      count === 1
        ? new Promise((resolve) => {
            finish = resolve;
          })
        : Response.json(url.search ? [filtered] : [first]),
    );
    const user = userEvent.setup();
    render(<FindingsListView />);
    await waitFor(() => expect(lists(requests)).toHaveLength(1));
    await user.selectOptions(screen.getByLabelText("Severity"), "warning");
    await screen.findByRole("link", { name: filtered.title });
    await act(async () => finish(Response.json([first])));
    expect(
      screen.queryByRole("link", { name: first.title }),
    ).not.toBeInTheDocument();
  });

  it.each([401, 200])(
    "does not request findings for unavailable tenant (%i)",
    async (status) => {
      const session =
        status === 401
          ? Response.json({ detail: "Unauthorized" }, { status })
          : Response.json({ ...me, tenant_slug: null, authorized: false });
      const requests = mockRequests(() => Response.json([first]), session);
      render(<FindingsListView />);
      await screen.findByRole("heading", {
        name: status === 401 ? "Sign in required" : "No workspace authorized",
      });
      expect(lists(requests)).toHaveLength(0);
    },
  );

  it("moves focus to the first filter when Clear filters is activated by click or Enter", async () => {
    mockRequests((url) => Response.json(url.search ? [filtered] : [first]));
    const user = userEvent.setup();
    render(<FindingsListView />);
    const severity = await screen.findByLabelText("Severity");
    const clearButton = screen.getByRole("button", { name: "Clear filters" });

    await user.selectOptions(severity, "warning");
    await screen.findByRole("link", { name: filtered.title });
    await user.click(clearButton);
    expect(clearButton).toBeDisabled();
    expect(screen.getByLabelText("Kind")).toHaveFocus();
    expect(document.activeElement).not.toBe(document.body);
    await screen.findByRole("link", { name: first.title });
    expect(screen.getByLabelText("Kind")).toHaveFocus();

    await user.selectOptions(severity, "high");
    await screen.findByRole("link", { name: filtered.title });
    clearButton.focus();
    expect(clearButton).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(clearButton).toBeDisabled();
    expect(screen.getByLabelText("Kind")).toHaveFocus();
    expect(document.activeElement).not.toBe(document.body);
    await screen.findByRole("link", { name: first.title });
    expect(screen.getByLabelText("Kind")).toHaveFocus();
  });

  it("maintains a single persistent polite status region across all states", async () => {
    const deferred: Array<(response: Response) => void> = [];
    mockRequests(
      () =>
        new Promise((resolve) => {
          deferred.push(resolve);
        }),
    );
    const user = userEvent.setup();
    render(<FindingsListView />);

    await waitFor(() => expect(deferred).toHaveLength(1));
    const initialStatuses = screen.getAllByRole("status");
    expect(initialStatuses).toHaveLength(1);
    const statusNode = initialStatuses[0];
    expect(statusNode).toHaveAttribute("aria-live", "polite");
    expect(statusNode).toHaveTextContent("Loading findings…");

    await act(async () => deferred[0](Response.json([first, second])));
    await screen.findByRole("link", { name: first.title });
    expect(screen.getAllByRole("status")).toEqual([statusNode]);
    expect(statusNode).toHaveTextContent("2 findings.");

    const severity = screen.getByLabelText("Severity");
    await user.selectOptions(severity, "warning");
    await waitFor(() => expect(deferred).toHaveLength(2));
    expect(screen.getAllByRole("status")).toEqual([statusNode]);
    expect(statusNode).toHaveTextContent("Loading findings…");

    await act(async () => deferred[1](Response.json([filtered])));
    await screen.findByRole("link", { name: filtered.title });
    expect(screen.getAllByRole("status")).toEqual([statusNode]);
    expect(statusNode).toHaveTextContent(
      "1 finding matching selected filters.",
    );

    await user.selectOptions(screen.getByLabelText("Status"), "resolved");
    await waitFor(() => expect(deferred).toHaveLength(3));
    await act(async () => deferred[2](Response.json([])));
    expect(
      await screen.findByText("No findings match the selected filters."),
    ).toBeVisible();
    expect(screen.getAllByRole("status")).toEqual([statusNode]);
    expect(statusNode).toHaveTextContent(
      "0 findings match the selected filters.",
    );

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(deferred).toHaveLength(4));
    await act(async () => deferred[3](Response.json([])));
    expect(
      await screen.findByText("No findings have been detected yet."),
    ).toBeVisible();
    expect(screen.getAllByRole("status")).toEqual([statusNode]);
    expect(statusNode).toHaveTextContent("0 findings detected yet.");

    await user.selectOptions(severity, "high");
    await waitFor(() => expect(deferred).toHaveLength(5));
    await act(async () =>
      deferred[4](
        Response.json({ detail: "Synthetic failure" }, { status: 503 }),
      ),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The server had a problem. Try again in a moment.",
    );
    expect(screen.getAllByRole("status")).toEqual([statusNode]);
    expect(statusNode).toHaveTextContent("");
  });

  it("restores focus to Retry on repeated failure and to severity selector on recovery", async () => {
    mockRequests((_url, count) => {
      if (count === 2)
        return Response.json({ detail: "First failure" }, { status: 503 });
      if (count === 3)
        return Response.json({ detail: "Second failure" }, { status: 503 });
      return Response.json(count === 1 ? [first] : [filtered]);
    });
    const user = userEvent.setup();
    render(<FindingsListView />);
    const severity = await screen.findByLabelText("Severity");
    await user.selectOptions(severity, "warning");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      /The server had a problem/,
    );

    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The server had a problem. Try again in a moment.",
    );
    const retryAfterRepeatFail = screen.getByRole("button", { name: "Retry" });
    expect(retryAfterRepeatFail).toHaveFocus();

    await user.click(retryAfterRepeatFail);
    await screen.findByRole("link", { name: filtered.title });
    expect(severity).toHaveFocus();
  });

  it("does not steal focus on initial load or unrelated filter refresh", async () => {
    mockRequests((url) => Response.json(url.search ? [filtered] : [first]));
    const user = userEvent.setup();
    render(
      <div>
        <button type="button">Outside control</button>
        <FindingsListView />
      </div>,
    );
    const outside = screen.getByRole("button", { name: "Outside control" });
    outside.focus();
    expect(outside).toHaveFocus();

    await screen.findByRole("link", { name: first.title });
    expect(outside).toHaveFocus();

    const status = screen.getByLabelText("Status");
    await user.selectOptions(status, "open");
    await screen.findByRole("link", { name: filtered.title });
    expect(status).toHaveFocus();
  });
});

describe("Findings filters in the address", () => {
  it("applies the known values and ignores the others", async () => {
    window.history.replaceState(null, "", "/findings?severity=x&status=open");
    const requests = mockRequests(() => Response.json([first]));
    render(<FindingsListView />);
    const link = await screen.findByRole("link", { name: first.title });
    expect(query(lists(requests)[0].url)).toEqual([["status", "open"]]);
    expect(screen.getByLabelText("Severity")).toHaveValue("");
    expect(screen.getByLabelText("Status")).toHaveValue("open");
    expect(link).toHaveAttribute("href", `/findings/${first.id}?status=open`);
  });

  it("writes a change to the address without a new history entry", async () => {
    mockRequests(() => Response.json([first]));
    const user = userEvent.setup();
    render(<FindingsListView />);
    await screen.findByRole("link", { name: first.title });
    const entries = window.history.length;

    await user.selectOptions(screen.getByLabelText("Severity"), "warning");
    await user.selectOptions(screen.getByLabelText("Status"), "open");
    expect(window.location.search).toBe("?severity=warning&status=open");
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(window.location.search).toBe("");
    expect(window.location.pathname).toBe("/findings");
    expect(window.history.length).toBe(entries);
  });
});

describe("Findings list rows", () => {
  it("shows a readable detection time without the rule version", async () => {
    const exact = "2026-12-21T02:15:42.531904+00:00";
    mockRequests(() =>
      Response.json([
        { ...first, detected_at: exact },
        { ...second, detected_at: "not a date" },
      ]),
    );
    render(<FindingsListView />);
    const time = await screen.findByText("Dec 21, 2026, 2:15 AM UTC");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", exact);
    const [row, undated] = screen.getAllByRole("listitem");
    expect(row).toHaveTextContent("Stale pull requests · Warning severity");
    expect(row).toHaveTextContent("Detected Dec 21, 2026, 2:15 AM UTC");
    expect(within(row).getByText("Open")).toBeVisible();
    expect(undated).not.toHaveTextContent(/Detected|Invalid|@v/);
  });
});

describe("Findings by kind", () => {
  const many = (rule: string, count: number) =>
    Array.from({ length: count }, (_, index) => ({
      ...finding(`${rule}-${index}`, `${rule} number ${index}`),
      rule_id: rule,
      action: "Agree who picks it up.",
      metrics: { pr_changed_lines: 812, n: 1, secret_key: 3 },
    }));

  it("groups by kind with the real number and opens to every finding", async () => {
    mockRequests(() =>
      Response.json([...many("review_too_fast", 5), ...many("stale_pr", 1)]),
    );
    const user = userEvent.setup();
    render(<FindingsListView />);
    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Large pull request approved quickly (5)",
      }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Stale pull requests (1)",
      }),
    ).toBeVisible();
    expect(screen.getAllByRole("listitem")).toHaveLength(4);
    const more = screen.getByRole("button", { name: "Show all 5" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    await user.click(more);
    expect(screen.getAllByRole("listitem")).toHaveLength(6);
    expect(more).toHaveTextContent("Show fewer");
    expect(more).toHaveFocus();
  });

  it("shows the action and named values, never raw keys", async () => {
    mockRequests(() => Response.json(many("review_too_fast", 1)));
    render(<FindingsListView />);
    const row = await screen.findByRole("listitem");
    expect(row).toHaveTextContent("Suggested action: Agree who picks it up.");
    expect(row).toHaveTextContent(
      "Changed lines: 812 · Based on 1 pull request",
    );
    expect(row).not.toHaveTextContent(/secret|pr_changed_lines/);
    expect(
      within(row).getByRole("link", { name: /^Plan intervention/ }),
    ).toHaveAttribute("href", "/coaching?finding=review_too_fast-0");
  });

  it("filters by a known kind with a removable chip", async () => {
    window.history.replaceState(null, "", "/findings?rule=stale_pr");
    const requests = mockRequests(() => Response.json(many("stale_pr", 1)));
    const user = userEvent.setup();
    render(<FindingsListView />);
    const chip = await screen.findByRole("button", {
      name: "Remove filter: Stale pull requests",
    });
    expect(query(lists(requests)[0].url)).toEqual([["rule_id", "stale_pr"]]);
    expect(
      await screen.findByRole("link", { name: "stale_pr number 0" }),
    ).toHaveAttribute("href", "/findings/stale_pr-0?rule=stale_pr");
    await user.click(chip);
    await waitFor(() => expect(window.location.search).toBe(""));
    expect(screen.getByLabelText("Kind")).toHaveFocus();
  });

  it("ignores an unknown kind and says when the list is full", async () => {
    window.history.replaceState(null, "", "/findings?rule=nope");
    const requests = mockRequests(() => Response.json(many("stale_pr", 200)));
    render(<FindingsListView />);
    expect(
      await screen.findByText(/Only the first 200 findings are shown/),
    ).toBeVisible();
    expect(lists(requests)[0].url.search).toBe("");
  });
});

describe("Acknowledging from the list", () => {
  const row = { ...first, evidence: {}, metrics: {} };

  function mockActions(answer: () => Response, latest?: object) {
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input)).pathname;
        calls.push(`${init?.method ?? "GET"} ${path}`);
        if (path === "/api/v1/me") return Response.json(me);
        if (path.endsWith("/acknowledge")) return answer();
        if (path.endsWith(row.id)) return Response.json(latest);
        return Response.json([row]);
      }),
    );
    return calls;
  }
  const button = () =>
    screen.findByRole("button", { name: /^Acknowledge finding/ });

  it("shows the server's status, announces it and keeps focus", async () => {
    const calls = mockActions(() =>
      Response.json({ ...row, status: "acknowledged" }),
    );
    const user = userEvent.setup();
    render(<FindingsListView />);
    await user.click(await button());
    expect(await screen.findByText("Finding acknowledged.")).toHaveAttribute(
      "role",
      "status",
    );
    expect(
      within(screen.getByRole("listitem")).getByText("Acknowledged"),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: /^Acknowledge finding/ }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: row.title })).toHaveFocus();
    expect(calls.filter((call) => call.startsWith("POST"))).toEqual([
      `POST /api/v1/tenants/another-team/findings/${row.id}/acknowledge`,
    ]);
  });

  it("announces the new count after a filter change", async () => {
    mockActions(() => Response.json({ ...row, status: "acknowledged" }));
    const user = userEvent.setup();
    render(<FindingsListView />);
    await user.click(await button());
    await screen.findByText("Finding acknowledged.");
    await user.selectOptions(screen.getByLabelText("Status"), "open");
    expect(
      await screen.findByText("1 finding matching selected filters."),
    ).toBeVisible();
  });

  it("says a refusal and shows that the finding is resolved", async () => {
    mockActions(
      () =>
        Response.json(
          { detail: "This finding is already resolved." },
          { status: 409 },
        ),
      { ...row, status: "resolved" },
    );
    const user = userEvent.setup();
    render(<FindingsListView />);
    await user.click(await button());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This finding is already resolved.",
    );
    expect(
      within(screen.getByRole("listitem")).getByText("Resolved"),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: /^Acknowledge finding/ }),
    ).not.toBeInTheDocument();
  });

  it("does not take an unconfirmed answer as done", async () => {
    mockActions(() => Response.json({ ...row, status: "open" }));
    const user = userEvent.setup();
    render(<FindingsListView />);
    await user.click(await button());
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Could not confirm finding acknowledgement.",
    );
    expect(await button()).toBeVisible();
  });

  it("offers no actions to a viewer", async () => {
    mockRequests(
      () => Response.json([row]),
      Response.json({ ...me, role: "viewer" }),
    );
    render(<FindingsListView />);
    await screen.findByRole("link", { name: row.title });
    expect(
      screen.queryByRole("button", { name: /^Acknowledge finding/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /^Plan intervention/ }),
    ).not.toBeInTheDocument();
  });
});

it("keeps the newer list's answers when an older one arrives late", async () => {
  const a = { ...first, evidence: { pr_number: 1 }, metrics: {} };
  const b = { ...second, evidence: { pr_number: 2 }, metrics: {} };
  let answerA: (response: Response) => void = () => {};
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input)).pathname;
      if (path === "/api/v1/me") return Promise.resolve(Response.json(me));
      if (path.endsWith(`${a.id}/acknowledge`))
        return new Promise<Response>((resolve) => {
          answerA = resolve;
        });
      if (path.endsWith(`${b.id}/acknowledge`))
        return Promise.resolve(Response.json({ ...b, status: "acknowledged" }));
      return Promise.resolve(Response.json([a, b]));
    }),
  );
  const user = userEvent.setup();
  render(<FindingsListView />);
  const acknowledge = (pr: number) =>
    screen.findByRole("button", {
      name: new RegExp(`^Acknowledge finding.*PR #${pr}`),
    });

  await user.click(await acknowledge(1));
  await user.selectOptions(screen.getByLabelText("Severity"), "warning");
  await user.click(await acknowledge(2));
  await screen.findByText("Finding acknowledged.");
  await act(async () =>
    answerA(Response.json({ ...a, status: "acknowledged" })),
  );

  for (const row of screen.getAllByRole("listitem"))
    expect(within(row).getByText("Acknowledged")).toBeVisible();
  expect(screen.getByText("Finding acknowledged.")).toBeVisible();
});

it("names each action after its finding, visible words first", async () => {
  mockRequests(() => Response.json([{ ...first, evidence: { pr_number: 7 } }]));
  render(<FindingsListView />);
  expect(
    await screen.findByRole("button", {
      name: /^Acknowledge finding.*First team finding, PR #7$/,
    }),
  ).toBeVisible();
  expect(
    screen.getByRole("link", {
      name: /^Plan intervention.*First team finding, PR #7$/,
    }),
  ).toBeVisible();
});
