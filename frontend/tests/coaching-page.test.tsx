import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import CoachingPage from "@/app/(workspace)/coaching/page";
import { jsonBody, ME_READY, stubApi } from "./mockApi";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));

// Agreement groups depend on today's local date, so pin both clock and zone.
beforeEach(() => {
  vi.stubEnv("TZ", "Asia/Ho_Chi_Minh");
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-12-24T03:00:00Z"));
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

// Keeps matching requests pending until released, and counts them.
function holdRequests(method: string, suffix: string) {
  const answer = globalThis.fetch;
  const held: Array<() => void> = [];
  vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) =>
    (init?.method ?? "GET") === method && String(input).endsWith(suffix)
      ? new Promise<Response>((resolve) =>
          held.push(() => resolve(answer(input, init))),
        )
      : answer(input, init),
  );
  return { held, release: () => act(async () => held.forEach((go) => go())) };
}

// The intervention form also asks for the finding list.
function stubPage(routes: Parameters<typeof stubApi>[0]) {
  return stubApi({
    "GET /api/v1/tenants/acme/findings": () => ({ body: [] }),
    ...routes,
  });
}

// Both forms open on request.
async function openForms(): Promise<void> {
  const user = userEvent.setup();
  await user.click(
    await screen.findByRole("button", { name: "New intervention" }),
  );
  const agreement = screen.queryByRole("button", { name: "New agreement" });
  if (agreement) await user.click(agreement);
}

function stubCoaching(agreements: unknown[], interventions: unknown[] = []) {
  stubPage({
    "GET /api/v1/me": () => ({ body: ME_READY }),
    "GET /api/v1/tenants/acme/agreements/metrics": () => ({
      body: METRICS_CATALOG,
    }),
    "GET /api/v1/tenants/acme/agreements": () => ({ body: agreements }),
    "GET /api/v1/tenants/acme/interventions": () => ({ body: interventions }),
  });
}

const METRICS_CATALOG = [
  {
    metric_key: "target_cycle_hours",
    label: "Target PR cycle time",
    unit: "hours",
    default_comparator: "<=",
    default_target: 48,
    enforced_by: "pulse:perception_gap",
  },
  {
    metric_key: "review_latency_hours",
    label: "Median review latency",
    unit: "hours",
    default_comparator: "<=",
    default_target: 24,
    enforced_by: "rule:review_latency",
  },
];

const INITIAL_AGREEMENTS = [
  {
    id: "ag-1",
    tenant_id: "t-1",
    name: "Fast review SLA",
    metric_key: "review_latency_hours",
    comparator: "<=",
    target: 48,
    active_from: "2026-11-01",
    active_to: null,
    created_by: "m-1",
    enforced_by: "rule:review_latency",
  },
  {
    id: "ag-0",
    tenant_id: "t-1",
    name: "Legacy docs freshness",
    metric_key: "docs_freshness_days",
    comparator: "<=",
    target: 14,
    active_from: "2026-09-01",
    active_to: "2026-10-31",
    created_by: "m-1",
    enforced_by: null,
  },
];

const INITIAL_INTERVENTIONS = [
  {
    id: "int-1",
    tenant_id: "t-1",
    finding_id: "finding-123",
    action: "Rotate daily PR review duty",
    owner_member_id: null,
    planned_at: "2026-11-10T10:00:00+00:00",
    expected_effect: "Cut median cycle time by 20%",
    measured_at: null,
    actual_effect: null,
    notes: null,
  },
  {
    id: "int-2",
    tenant_id: "t-1",
    finding_id: null,
    action: "Pair review large refactors",
    owner_member_id: null,
    planned_at: "2026-12-01T10:00:00+00:00",
    expected_effect: null,
    measured_at: null,
    actual_effect: null,
    notes: null,
  },
];

describe("coaching page", () => {
  it("keeps both forms closed until asked, and closes them again", async () => {
    stubCoaching([]);
    const user = userEvent.setup();
    render(<CoachingPage />);

    const open = await screen.findByRole("button", { name: "New agreement" });
    expect(screen.queryByRole("form")).toBeNull();
    expect(open).toHaveAttribute("aria-expanded", "false");
    await user.click(open);
    expect(await screen.findByLabelText("Agreement name")).toHaveFocus();
    await user.type(screen.getByLabelText("Agreement name"), "Kept");
    await user.click(screen.getByRole("button", { name: "Close form" }));
    expect(screen.queryByRole("form")).toBeNull();
    await user.click(screen.getByRole("button", { name: "New agreement" }));
    expect(screen.getByLabelText("Agreement name")).toHaveValue("Kept");
  });

  it.each([
    ["Create agreement", "Agreement name", "/agreements"],
    ["Record intervention", "Action", "/interventions"],
  ])(
    "sends one request when %s is pressed twice",
    async (submit, field, path) => {
      stubCoaching([]);
      const posts = holdRequests("POST", path);
      const user = userEvent.setup();
      render(<CoachingPage />);
      await openForms();

      await screen.findByLabelText("Metric");
      await user.type(screen.getByLabelText(field), "Review daily");
      const button = screen.getByRole("button", { name: submit });
      await user.click(button);
      await user.click(button);
      expect(posts.held).toHaveLength(1);
    },
  );

  it("sends one request when the effect check is pressed twice", async () => {
    stubCoaching([], INITIAL_INTERVENTIONS.slice(0, 1));
    const checks = holdRequests("GET", "/effect");
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    const button = await screen.findByRole("button", {
      name: "Check 21-day effect",
    });
    await user.click(button);
    await user.click(button);
    expect(checks.held).toHaveLength(1);
  });

  it("drops the loading message once the metric list has arrived", async () => {
    stubCoaching([]);
    const catalog = holdRequests("GET", "/agreements/metrics");
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await user.type(
      await screen.findByLabelText("Agreement name"),
      "Review daily",
    );
    await user.click(screen.getByRole("button", { name: "Create agreement" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The metric list is still loading.",
    );
    await catalog.release();
    await screen.findByLabelText("Metric");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("does not bring the loading message back when the list is retried", async () => {
    let attempts = 0;
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () =>
        ++attempts === 1
          ? { status: 500, body: {} }
          : { body: METRICS_CATALOG },
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
    });
    const catalog = holdRequests("GET", "/agreements/metrics");
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await user.type(
      await screen.findByLabelText("Agreement name"),
      "Review daily",
    );
    await user.click(screen.getByRole("button", { name: "Create agreement" }));
    await catalog.release();
    await screen.findByText("Could not load the metric list.");
    expect(screen.queryByText("The metric list is still loading.")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(screen.queryByText("The metric list is still loading.")).toBeNull();
    await catalog.release();
    await screen.findByLabelText("Metric");
    expect(screen.queryByText("The metric list is still loading.")).toBeNull();
  });

  it.each([
    ["working agreement", "Agreement name", "Create agreement", "agreements"],
    ["intervention", "Action", "Record intervention", "interventions"],
  ])("confirms a saved %s and keeps focus", async (_, field, submit, path) => {
    let posts = 0;
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
      [`POST /api/v1/tenants/acme/${path}`]: () =>
        ++posts === 1 ? { status: 500, body: {} } : { status: 201, body: {} },
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await screen.findByLabelText("Metric");
    await user.type(screen.getByLabelText(field), "Review daily");
    const button = screen.getByRole("button", { name: submit });
    button.focus();
    await user.keyboard("{Enter}");
    await screen.findByRole("alert");
    expect(button).toHaveFocus();

    await user.keyboard("{Enter}");
    const saved = await screen.findByText(/"Review daily" saved\.$/);
    expect(saved).toHaveAttribute("role", "status");
    expect(button).toHaveFocus();
    await user.type(screen.getByLabelText(field), "x");
    expect(saved).toHaveTextContent("");
  });

  it("offers Retry when a list fails and keeps focus", async () => {
    let attempts = 0;
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () =>
        ++attempts < 3 ? { status: 500, body: {} } : { body: [] },
      "GET /api/v1/tenants/acme/interventions": () => ({
        status: 500,
        body: {},
      }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await screen.findByText("Could not load interventions.");
    const retry = () =>
      within(
        screen.getByText("Could not load working agreements.").parentElement!,
      ).getByRole("button", { name: "Retry" });
    await screen.findByText("Could not load working agreements.");
    retry().focus();
    await user.keyboard("{Enter}");
    await waitFor(() => expect(attempts).toBe(2));
    await waitFor(() => expect(retry()).toHaveFocus());

    await user.keyboard("{Enter}");
    await screen.findByText("No working agreements recorded yet.");
    // Focus moves in an effect, which can run after the text appears.
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { name: "Working agreements" }),
      ).toHaveFocus(),
    );
  });

  it("keeps a typed custom metric when the metric list is retried", async () => {
    let attempts = 0;
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () =>
        ++attempts === 1
          ? { status: 500, body: {} }
          : { body: METRICS_CATALOG },
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await screen.findByText("Could not load the metric list.");
    expect(
      screen.getByText("Recorded only, not auto-evaluated."),
    ).toBeVisible();
    await user.type(screen.getByLabelText(/^Custom metric name/), "docs_days");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    const select = await screen.findByLabelText("Metric");
    expect(select).toHaveValue("__custom__");
    await waitFor(() => expect(select).toHaveFocus());
    expect(screen.getByLabelText(/^Custom metric name/)).toHaveValue(
      "docs_days",
    );
  });

  it("shows no metric field while the metric list loads", async () => {
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
    });
    const fetch = globalThis.fetch;
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).endsWith("/agreements/metrics")
        ? new Promise<Response>(() => {})
        : fetch(input, init),
    );
    render(<CoachingPage />);
    await openForms();

    expect(await screen.findByText("Loading metrics…")).toBeVisible();
    expect(screen.queryByLabelText("Metric")).toBeNull();
    expect(screen.queryByLabelText(/^Custom metric name/)).toBeNull();
  });

  it("groups agreements by today's date, not by having an end date", async () => {
    const rule = INITIAL_AGREEMENTS[0];
    stubCoaching([
      { ...rule, id: "a", name: "Next version", active_from: "2027-02-01" },
      { ...rule, id: "b", name: "In force", active_to: "2027-01-31" },
      { ...rule, id: "c", name: "Last day today", active_to: "2026-12-24" },
      { ...rule, id: "d", name: "Ended yesterday", active_to: "2026-12-23" },
    ]);
    render(<CoachingPage />);
    await openForms();

    const active = await screen.findByTestId("active-agreements");
    expect(within(active).getByText("In force")).toBeVisible();
    expect(within(active).getByText("Last day today")).toBeVisible();
    expect(within(active).queryByText(/historical/)).toBeNull();
    const upcoming = screen.getByTestId("upcoming-agreements");
    expect(within(upcoming).getByText("Next version")).toBeVisible();
    expect(within(upcoming).getByText("Starts Feb 1, 2027")).toBeVisible();
    const historical = screen.getByTestId("historical-agreements");
    expect(within(historical).getByText("Ended yesterday")).toBeVisible();
    expect(within(historical).getAllByRole("listitem")).toHaveLength(1);
  });

  it.each([
    ["2026-12-24T03:00:00Z", true],
    ["2027-01-05T03:00:00Z", false],
  ])("labels a measured effect at %s as provisional: %s", async (now, open) => {
    vi.setSystemTime(new Date(now));
    const planned_at = "2026-12-14T03:00:00+00:00";
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({
        body: [{ ...INITIAL_INTERVENTIONS[0], planned_at }],
      }),
      "GET /api/v1/tenants/acme/interventions/int-1/effect": () => ({
        body: {
          intervention_id: "int-1",
          planned_at,
          window_days: 21,
          min_n: 5,
          status: "measured",
          baseline: { n: 6, median_cycle_hours: 41.2 },
          post: { n: 5, median_cycle_hours: 12 },
          delta_median_hours: -29.2,
        },
      }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await user.click(
      await screen.findByRole("button", { name: "Check 21-day effect" }),
    );
    expect(await screen.findByText(/-29\.2 h/)).toBeVisible();
    expect(
      screen.queryByText("Provisional: the 21-day window ends Jan 4, 2027.") !==
        null,
    ).toBe(open);
    if (!open) return;

    // Checking again after the window has ended must not keep the old label.
    vi.setSystemTime(new Date("2027-01-10T03:00:00Z"));
    await user.click(
      screen.getByRole("button", { name: "Check 21-day effect" }),
    );
    await waitFor(() => expect(screen.queryByText(/^Provisional:/)).toBeNull());
    expect(screen.getByText(/-29\.2 h/)).toBeVisible();
  });

  it("uses the local calendar date shortly after midnight", async () => {
    // 02:00 on 25 December in Vietnam, still 24 December in UTC.
    vi.setSystemTime(new Date("2026-12-24T19:00:00Z"));
    stubCoaching([{ ...INITIAL_AGREEMENTS[0], active_from: "2026-12-25" }]);
    render(<CoachingPage />);
    await openForms();

    const active = await screen.findByTestId("active-agreements");
    expect(within(active).getByText("Fast review SLA")).toBeVisible();
    expect(screen.getByLabelText("Active from")).toHaveValue("2026-12-25");
    expect(screen.queryByTestId("upcoming-agreements")).toBeNull();
  });

  it("renders active and historical agreements with enforced_by badges", async () => {
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({
        body: INITIAL_AGREEMENTS,
      }),
      "GET /api/v1/tenants/acme/interventions": () => ({
        body: INITIAL_INTERVENTIONS,
      }),
    });
    render(<CoachingPage />);
    await openForms();

    const active = await screen.findByTestId("active-agreements");
    expect(within(active).getByText("Fast review SLA")).toBeVisible();
    expect(within(active).getByText("Checked automatically")).toBeVisible();
    expect(
      await within(active).findByText("Median review latency at most 48 hours"),
    ).toBeVisible();

    const historical = screen.getByTestId("historical-agreements");
    expect(within(historical).getByText("Legacy docs freshness")).toBeVisible();
    expect(within(historical).getByText("Recorded only")).toBeVisible();
    // A custom metric is not in the catalog, so its key is shown.
    expect(within(historical).getByText(/docs freshness days/)).toBeVisible();
  });

  it("binds metric dropdown defaults and creates an agreement for owners", async () => {
    let createdPayload: unknown = null;
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({
        body: INITIAL_AGREEMENTS,
      }),
      "POST /api/v1/tenants/acme/agreements": (init) => {
        createdPayload = jsonBody(init);
        return {
          status: 201,
          body: {
            id: "ag-2",
            tenant_id: "t-1",
            ...(createdPayload as object),
            active_to: null,
            created_by: "m-1",
            enforced_by: "rule:review_latency",
          },
        };
      },
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    const form = await screen.findByRole("form", {
      name: "Create working agreement",
    });
    const metricSelect = within(form).getByLabelText("Metric");
    await within(metricSelect).findByRole("option", {
      name: /Median review latency/,
    });
    await user.selectOptions(metricSelect, "review_latency_hours");
    expect(within(form).getByLabelText("Target")).toHaveValue(24);
    expect(within(form).getByLabelText("Comparator")).toHaveValue("<=");

    await user.type(
      within(form).getByLabelText("Agreement name"),
      "Tight review SLA",
    );
    await user.click(
      within(form).getByRole("button", { name: "Create agreement" }),
    );

    await waitFor(() => expect(createdPayload).not.toBeNull());
    expect(createdPayload).toMatchObject({
      name: "Tight review SLA",
      metric_key: "review_latency_hours",
      comparator: "<=",
      target: 24,
    });
  });

  it("supports custom metric key marked recorded only", async () => {
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    const form = await screen.findByRole("form", {
      name: "Create working agreement",
    });
    await user.selectOptions(
      within(form).getByLabelText("Metric"),
      "__custom__",
    );
    expect(
      within(form).getByText("Recorded only, not auto-evaluated."),
    ).toBeVisible();
  });

  it("enforces RBAC: member sees read-only agreements hint but can create interventions", async () => {
    let createdIntervention: unknown = null;
    stubPage({
      "GET /api/v1/me": () => ({ body: { ...ME_READY, role: "member" } }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({
        body: INITIAL_AGREEMENTS,
      }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
      "POST /api/v1/tenants/acme/interventions": (init) => {
        createdIntervention = jsonBody(init);
        return {
          status: 201,
          body: {
            id: "int-new",
            tenant_id: "t-1",
            finding_id: null,
            action: "Add PR template checklist",
            owner_member_id: null,
            planned_at: null,
            expected_effect: null,
            measured_at: null,
            actual_effect: null,
            notes: null,
          },
        };
      },
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    expect(
      await screen.findByText(/only workspace owners can create/i),
    ).toBeVisible();
    expect(
      screen.queryByRole("form", { name: "Create working agreement" }),
    ).toBeNull();

    const intForm = screen.getByRole("form", { name: "Record intervention" });
    await user.type(
      within(intForm).getByLabelText("Action"),
      "Add PR template checklist",
    );
    await user.click(
      within(intForm).getByRole("button", { name: "Record intervention" }),
    );

    await waitFor(() => expect(createdIntervention).not.toBeNull());
    expect(createdIntervention).toMatchObject({
      action: "Add PR template checklist",
    });
  });

  it("checks 21-day effect for measured and insufficient_data interventions", async () => {
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({
        body: INITIAL_INTERVENTIONS,
      }),
      "GET /api/v1/tenants/acme/interventions/int-1/effect": () => ({
        body: {
          intervention_id: "int-1",
          planned_at: "2026-11-10T10:00:00+00:00",
          window_days: 21,
          min_n: 5,
          status: "measured",
          baseline: { n: 8, median_cycle_hours: 30.0 },
          post: { n: 9, median_cycle_hours: 20.5 },
          delta_median_hours: -9.5,
        },
      }),
      "GET /api/v1/tenants/acme/interventions/int-2/effect": () => ({
        body: {
          intervention_id: "int-2",
          planned_at: "2026-12-01T10:00:00+00:00",
          window_days: 21,
          min_n: 5,
          status: "insufficient_data",
          baseline: { n: 3, median_cycle_hours: null },
          post: { n: 2, median_cycle_hours: null },
          delta_median_hours: null,
        },
      }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    const list = await screen.findByTestId("interventions-list");
    expect(
      within(list).getByRole("link", { name: "View linked finding" }),
    ).toHaveAttribute("href", "/findings/finding-123");
    const planned = list.querySelector("time")!;
    expect(planned).toHaveAttribute("dateTime", "2026-11-10T10:00:00+00:00");
    expect(planned).toHaveTextContent("Nov 10, 2026, 5:00 PM GMT+7");

    const buttons = within(list).getAllByRole("button", {
      name: "Check 21-day effect",
    });
    await user.click(buttons[0]);
    expect(await screen.findByText(/-9\.5 h/)).toBeVisible();
    expect(screen.getByText(/30\.0 h/)).toBeVisible();
    expect(screen.getByText(/20\.5 h/)).toBeVisible();

    const second = buttons[1].closest("li")!;
    const region = within(second).getByRole("status");
    buttons[1].focus();
    await user.keyboard("{Enter}");
    expect(await screen.findByText(/Insufficient data/)).toBeVisible();
    // The live region was there before the result, so it is announced.
    expect(region).toHaveTextContent(/Insufficient data/);
    expect(buttons[1]).toHaveFocus();
  });
});

describe("replacing an agreement", () => {
  const notice = () => screen.queryByText(/Fast review SLA" /)?.textContent;
  const startOn = (date: string) =>
    fireEvent.change(screen.getByLabelText("Active from"), {
      target: { value: date },
    });

  it("says which open agreement ends, following the metric and date", async () => {
    stubCoaching(INITIAL_AGREEMENTS);
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    const metric = await screen.findByLabelText("Metric");
    await screen.findByTestId("active-agreements");
    startOn("2026-12-24");
    expect(notice()).toBeUndefined();

    await user.selectOptions(metric, "review_latency_hours");
    expect(notice()).toBe(
      'Saving ends "Fast review SLA" (from Nov 1, 2026) on Dec 23, 2026.',
    );
    startOn("2027-01-01");
    expect(notice()).toContain("on Dec 31, 2026.");
    startOn("2026-11-01");
    expect(notice()).toBe(
      '"Fast review SLA" for this metric starts on Nov 1, 2026. Pick a later start date to replace it.',
    );

    await user.selectOptions(metric, "__custom__");
    const key = screen.getByLabelText(/^Custom metric name/);
    await user.type(key, "docs_freshness_days"); // its agreement has an end date
    expect(notice()).toBeUndefined();
    await user.clear(key);
    await user.type(key, " review_latency_hours ");
    expect(notice()).toContain("Pick a later start date");
  });

  it("makes no claim about a year it cannot use", async () => {
    stubCoaching(INITIAL_AGREEMENTS);
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    const metric = await screen.findByLabelText("Metric");
    await screen.findByTestId("active-agreements");
    await user.selectOptions(metric, "review_latency_hours");
    await user.type(screen.getByLabelText("Agreement name"), "Kept");
    startOn("20260-12-24");
    expect(screen.getByLabelText("Active from")).toHaveValue("20260-12-24");
    expect(notice()).toBeUndefined();
    expect(screen.getByLabelText("Agreement name")).toHaveValue("Kept");
  });

  it("says so when the list cannot be checked", async () => {
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({ status: 500, body: {} }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
    });
    const list = holdRequests("GET", "/agreements");
    render(<CoachingPage />);
    await openForms();

    await screen.findByLabelText("Metric");
    screen.getByText("Checking for an agreement this would replace…");
    await list.release();
    await screen.findByText(
      "Could not check whether this replaces an agreement.",
    );
  });

  it("explains a refused start date and reloads the list", async () => {
    let lists = 0;
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => {
        lists += 1;
        return { body: [] };
      },
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
      "POST /api/v1/tenants/acme/agreements": () => ({
        status: 409,
        body: { detail: "new version must start after the current one" },
      }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await screen.findByLabelText("Metric");
    await user.type(screen.getByLabelText("Agreement name"), "Review daily");
    await user.click(screen.getByRole("button", { name: "Create agreement" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This metric already has an agreement that starts on or after this date. Pick a later start date.",
    );
    await waitFor(() => expect(lists).toBe(2));
  });

  it("does not warn about the agreement that was just saved", async () => {
    const saved: unknown[] = [];
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [...saved] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
      "POST /api/v1/tenants/acme/agreements": () => {
        saved.push({
          ...INITIAL_AGREEMENTS[0],
          metric_key: "target_cycle_hours",
          active_from: "2026-12-24",
        });
        return { status: 201, body: {} };
      },
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await screen.findByLabelText("Metric");
    startOn("2026-12-24");
    await user.type(screen.getByLabelText("Agreement name"), "Fast review SLA");
    await user.click(screen.getByRole("button", { name: "Create agreement" }));
    await screen.findByTestId("active-agreements");
    expect(screen.queryByText(/Pick a later start date/)).toBeNull();
    await user.type(screen.getByLabelText("Agreement name"), "x");
    screen.getByText(/Pick a later start date/);
  });
});

describe("linked finding", () => {
  const id = "123e4567-e89b-12d3-a456-426614174000";
  const label = "Linked finding (optional)";
  const finding = (over: object = {}) => ({
    id,
    title: "Stale open pull requests",
    status: "open",
    evidence: { pr_number: 7 },
    ...over,
  });

  function stubLink(one: () => { status?: number; body: unknown }) {
    const sent: unknown[] = [];
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
      [`GET /api/v1/tenants/acme/findings/${id}`]: one,
      "POST /api/v1/tenants/acme/interventions": (init) => {
        sent.push(jsonBody(init));
        return { status: 201, body: {} };
      },
    });
    return sent;
  }
  const visit = (query: string) =>
    window.history.replaceState(null, "", `/coaching${query}`);
  afterEach(() => visit(""));

  it("offers open and acknowledged findings and sends the chosen one", async () => {
    const sent = stubLink(() => ({ body: finding() }));
    const answer = globalThis.fetch;
    const asked: string[] = [];
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input));
      if (!url.pathname.endsWith("/findings")) return answer(input, init);
      asked.push(url.search);
      const status = url.searchParams.get("status") ?? "";
      return Promise.resolve(
        Response.json([finding({ id: status, title: `A ${status} one` })]),
      );
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await screen.findByRole("option", { name: "A open one · PR #7" });
    expect(asked.sort()).toEqual(["?status=acknowledged", "?status=open"]);
    await user.selectOptions(screen.getByLabelText(label), "acknowledged");
    await user.type(screen.getByLabelText("Action"), "Review daily");
    await user.click(
      screen.getByRole("button", { name: "Record intervention" }),
    );
    await screen.findByText(/"Review daily" saved\.$/);
    expect(sent).toMatchObject([{ finding_id: "acknowledged" }]);
    expect(screen.getByLabelText(label)).toHaveValue("");
  });

  it("opens the form with the finding of the link, and forgets it once saved", async () => {
    visit(`?finding=${id}`);
    const sent = stubLink(() => ({ body: finding() }));
    const user = userEvent.setup();
    render(<CoachingPage />);

    const action = await screen.findByLabelText("Action");
    await waitFor(() => expect(action).toHaveFocus());
    expect(screen.getByLabelText(label)).toHaveValue(id);
    expect(screen.queryByText(/none is preselected/)).toBeNull();
    // Said in full under the list, which can cut it off.
    expect(
      screen.getByText("Stale open pull requests · PR #7", { selector: "p" }),
    ).toBeVisible();
    await user.type(action, "Review daily");
    await user.click(
      screen.getByRole("button", { name: "Record intervention" }),
    );
    await screen.findByText(/"Review daily" saved\.$/);
    expect(sent).toMatchObject([{ finding_id: id }]);
    expect(window.location.search).toBe("");
  });

  it.each([
    [`?finding=${id}`, { status: 404, body: {} }, "is not available"],
    ["?finding=../x", { body: finding() }, "is not available"],
    [
      `?finding=${id}`,
      { body: finding({ status: "resolved" }) },
      "is already resolved",
    ],
  ])("says why %s preselects nothing", async (query, answer, why) => {
    visit(query);
    stubLink(() => answer);
    render(<CoachingPage />);

    expect(
      await screen.findByText(
        `The finding from that link ${why}, so none is preselected.`,
      ),
    ).toHaveAttribute("role", "status");
    expect(screen.queryByLabelText("Action")).toBeNull();
    await openForms();
    expect(screen.getByLabelText(label)).toHaveValue("");
  });

  it("retries a link that could not be loaded", async () => {
    visit(`?finding=${id}`);
    let attempts = 0;
    stubLink(() =>
      ++attempts === 1 ? { status: 500, body: {} } : { body: finding() },
    );
    const user = userEvent.setup();
    render(<CoachingPage />);

    await screen.findByText(/Could not load the finding from that link/);
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByLabelText("Action");
    expect(screen.getByLabelText(label)).toHaveValue(id);
  });

  it("keeps focus on Retry when a retry fails again", async () => {
    visit(`?finding=${id}`);
    stubLink(() => ({ status: 500, body: {} }));
    const user = userEvent.setup();
    render(<CoachingPage />);

    const retry = () => screen.findByRole("button", { name: "Retry" });
    (await retry()).focus();
    await user.keyboard("{Enter}");
    await waitFor(async () => expect(await retry()).toHaveFocus());
  });

  it("explains a finding that is gone when saving", async () => {
    visit(`?finding=${id}`);
    stubLink(() => ({ body: finding() }));
    const answer = globalThis.fetch;
    vi.stubGlobal("fetch", (input: RequestInfo | URL, init?: RequestInit) =>
      init?.method === "POST"
        ? Promise.resolve(
            Response.json(
              { detail: "finding not found in tenant" },
              { status: 400 },
            ),
          )
        : answer(input, init),
    );
    const user = userEvent.setup();
    render(<CoachingPage />);

    await user.type(await screen.findByLabelText("Action"), "Review daily");
    await user.click(
      screen.getByRole("button", { name: "Record intervention" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That finding is no longer available. Choose another.",
    );
    expect(screen.getByLabelText("Action")).toHaveValue("Review daily");
  });
});

describe("intervention errors", () => {
  it("gives a readable message for another 422 answer", async () => {
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({ body: [] }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
      "POST /api/v1/tenants/acme/interventions": () => ({
        status: 422,
        body: { detail: [{ loc: ["body", "planned_at"] }] },
      }),
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    await user.type(await screen.findByLabelText("Action"), "Review daily");
    await user.click(
      screen.getByRole("button", { name: "Record intervention" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Some details were not accepted. Check the fields and try again.",
    );
    expect(screen.getByLabelText("Action")).toHaveValue("Review daily");
  });
});

describe("comparators in words", () => {
  it("shows words in the list and the form, and still sends the symbol", async () => {
    const sent: unknown[] = [];
    stubPage({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/agreements/metrics": () => ({
        body: METRICS_CATALOG,
      }),
      "GET /api/v1/tenants/acme/agreements": () => ({
        body: [{ ...INITIAL_AGREEMENTS[1], comparator: ">=", active_to: null }],
      }),
      "GET /api/v1/tenants/acme/interventions": () => ({ body: [] }),
      "POST /api/v1/tenants/acme/agreements": (init) => {
        sent.push(jsonBody(init));
        return { status: 201, body: {} };
      },
    });
    const user = userEvent.setup();
    render(<CoachingPage />);
    await openForms();

    expect(
      await screen.findByText(/docs freshness days” at least 14/),
    ).toBeVisible();
    const comparator = screen.getByLabelText<HTMLSelectElement>("Comparator");
    expect(
      [...comparator.options].map((option) => [option.value, option.text]),
    ).toEqual([
      ["<=", "at most"],
      [">=", "at least"],
      ["<", "less than"],
      [">", "more than"],
      ["==", "exactly"],
    ]);
    await user.selectOptions(comparator, "more than");
    await user.type(screen.getByLabelText("Agreement name"), "Kept");
    await user.click(screen.getByRole("button", { name: "Create agreement" }));
    await screen.findByText(/"Kept" saved\.$/);
    expect(sent).toMatchObject([{ comparator: ">" }]);
  });
});
