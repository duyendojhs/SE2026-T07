import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FindingsList } from "@/features/findings/FindingsList";
import { FindingDetail } from "@/features/findings/FindingDetail";
import { ApiError, configuredFindingsApi } from "@/features/findings/api";

vi.mock("@/features/findings/api", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@/features/findings/api")>();
  return { ...actual, configuredFindingsApi: vi.fn() };
});

const finding = {
  id: "11111111-1111-4111-8111-111111111111",
  rule_id: "review_too_fast",
  rule_version: 1,
  severity: "warning",
  confidence: "low",
  priority_score: 65,
  status: "open",
  title: "Team review signal",
  description: "Review the pull request with the team.",
  evidence: {
    pr_changed_lines: 500,
    review_comment_count: 0,
    ignored_login: "private-person",
  },
  metrics: { review_comment_count: 0, review_latency_hours: null },
  evidence_links: ["https://github.com/synthetic/team-repo/pull/12"],
  dedupe_key: "internal-id",
  detected_at: "2026-12-10T12:00:00Z",
  resolved_at: null,
  action: "Re-review this pull request.",
  falsification: "At least one review comment.",
  scope: "team",
} as const;
const session = (role: string) =>
  Promise.resolve({ tenant_slug: "synthetic-team", role });
const api = {
  session: vi.fn(),
  list: vi.fn(),
  detail: vi.fn(),
  acknowledge: vi.fn(),
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(configuredFindingsApi).mockReturnValue(
    api as unknown as ReturnType<typeof configuredFindingsApi>,
  );
  api.session.mockImplementation(() => session("owner"));
  api.list.mockResolvedValue([finding]);
  api.detail.mockResolvedValue(finding);
  api.acknowledge.mockResolvedValue({ ...finding, status: "acknowledged" });
});

describe("Findings list", () => {
  it("shows a linked team finding and sends combined filters", async () => {
    const user = userEvent.setup();
    render(<FindingsList />);
    expect(screen.getByText("Loading findings…")).toBeInTheDocument();
    await screen.findByRole("link", { name: finding.title });
    await user.selectOptions(screen.getByLabelText("Status"), "open");
    await user.selectOptions(screen.getByLabelText("Severity"), "warning");
    await waitFor(() =>
      expect(api.list).toHaveBeenLastCalledWith(
        "synthetic-team",
        { status: "open", severity: "warning" },
        expect.any(AbortSignal),
      ),
    );
    expect(screen.getByRole("link", { name: finding.title })).toHaveAttribute(
      "href",
      `/findings/${finding.id}`,
    );
  });
  it("shows an honest empty state", async () => {
    api.list.mockResolvedValue([]);
    render(<FindingsList />);
    expect(
      await screen.findByText("No findings match these filters."),
    ).toBeVisible();
  });
  it("shows unauthorized and recoverable errors", async () => {
    api.session.mockRejectedValueOnce(new ApiError(401, "Unauthorized"));
    const user = userEvent.setup();
    render(<FindingsList />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Sign in");
    api.list.mockRejectedValueOnce(new Error("offline"));
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(
      await screen.findByRole("link", { name: finding.title }),
    ).toBeVisible();
  });
  it("ignores an older response after filters change", async () => {
    let finishFirst: (value: unknown[]) => void = () => {};
    api.list
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            finishFirst = resolve;
          }),
      )
      .mockResolvedValueOnce([finding]);
    const user = userEvent.setup();
    render(<FindingsList />);
    await waitFor(() => expect(api.list).toHaveBeenCalledTimes(1));
    await user.selectOptions(screen.getByLabelText("Severity"), "warning");
    expect(
      await screen.findByRole("link", { name: finding.title }),
    ).toBeVisible();
    await act(async () =>
      finishFirst([{ ...finding, id: "stale", title: "Stale response" }]),
    );
    expect(screen.queryByText("Stale response")).not.toBeInTheDocument();
  });
  it("refreshes the session after tenant access is denied", async () => {
    const user = userEvent.setup();
    api.session
      .mockResolvedValueOnce({ tenant_slug: "old-tenant", role: "owner" })
      .mockResolvedValueOnce({ tenant_slug: "new-tenant", role: "viewer" });
    api.list.mockRejectedValueOnce(new ApiError(403, "Forbidden"));
    render(<FindingsList />);
    expect(await screen.findByRole("alert")).toHaveTextContent("access");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByRole("link", { name: finding.title });
    expect(api.list).toHaveBeenLastCalledWith(
      "new-tenant",
      expect.anything(),
      expect.any(AbortSignal),
    );
    expect(api.session).toHaveBeenCalledTimes(2);
  });
});

describe("Finding detail", () => {
  it("shows supported facts, zero, null, text and API link without private fields", async () => {
    render(<FindingDetail findingId={finding.id} />);
    expect(
      await screen.findByRole("heading", { name: finding.title }),
    ).toBeVisible();
    expect(screen.getByText("Re-review this pull request.")).toBeVisible();
    expect(screen.getByText("At least one review comment.")).toBeVisible();
    expect(screen.getAllByText("0").length).toBeGreaterThan(0);
    expect(screen.getByText("Not available")).toBeVisible();
    expect(
      screen.getByRole("link", { name: finding.evidence_links[0] }),
    ).toHaveAttribute("href", finding.evidence_links[0]);
    expect(document.body).not.toHaveTextContent("private-person");
    expect(document.body).not.toHaveTextContent("internal-id");
  });
  it("keeps viewer read-only and handles absent proposed fields and links", async () => {
    api.session.mockImplementation(() => session("viewer"));
    api.detail.mockResolvedValue({
      ...finding,
      action: null,
      falsification: null,
      scope: null,
      evidence_links: [],
    });
    render(<FindingDetail findingId={finding.id} />);
    expect(await screen.findByText("Read-only access")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Acknowledge" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText("No recommended action supplied.")).toBeVisible();
    expect(
      screen.getByText(
        "No item-level source link was supplied for this finding.",
      ),
    ).toBeVisible();
  });
  it("acknowledges once and reports a failed response", async () => {
    const user = userEvent.setup();
    api.acknowledge.mockRejectedValueOnce(new Error("offline"));
    render(<FindingDetail findingId={finding.id} />);
    await user.click(
      await screen.findByRole("button", { name: "Acknowledge" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("unavailable");
    await user.click(screen.getByRole("button", { name: "Acknowledge" }));
    expect(await screen.findByRole("status", { name: "" })).toHaveTextContent(
      "Acknowledged",
    );
    expect(api.acknowledge).toHaveBeenCalledTimes(2);
  });
  it("prevents repeated in-flight acknowledgement for a member", async () => {
    let finish: (value: unknown) => void = () => {};
    api.session.mockImplementation(() => session("member"));
    api.acknowledge.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    const user = userEvent.setup();
    render(<FindingDetail findingId={finding.id} />);
    await user.click(
      await screen.findByRole("button", { name: "Acknowledge" }),
    );
    const pending = screen.getByRole("button", { name: "Acknowledging…" });
    expect(pending).toBeDisabled();
    fireEvent.click(pending);
    expect(api.acknowledge).toHaveBeenCalledTimes(1);
    await act(async () => finish({ ...finding, status: "acknowledged" }));
    expect(await screen.findByText("Acknowledged")).toBeVisible();
  });
  it("does not offer a second action for an already acknowledged finding", async () => {
    api.detail.mockResolvedValue({ ...finding, status: "acknowledged" });
    render(<FindingDetail findingId={finding.id} />);
    expect(await screen.findByText("Acknowledged")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Acknowledge" }),
    ).not.toBeInTheDocument();
  });
  it.each([401, 403, 404])("hides A while B returns %i", async (status) => {
    const b = "22222222-2222-4222-8222-222222222222";
    api.detail
      .mockResolvedValueOnce(finding)
      .mockRejectedValueOnce(new ApiError(status, "denied"));
    const view = render(<FindingDetail findingId={finding.id} />);
    await screen.findByRole("heading", { name: finding.title });
    view.rerender(<FindingDetail findingId={b} />);
    expect(
      screen.queryByRole("heading", { name: finding.title }),
    ).not.toBeInTheDocument();
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Acknowledge" }),
    ).not.toBeInTheDocument();
  });
  it("ignores old detail and acknowledgement responses during a slow B load", async () => {
    const b = "22222222-2222-4222-8222-222222222222";
    let finishB: (value: unknown) => void = () => {};
    let finishAck: (value: unknown) => void = () => {};
    api.detail.mockResolvedValueOnce(finding).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishB = resolve;
        }),
    );
    api.acknowledge.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishAck = resolve;
        }),
    );
    const user = userEvent.setup();
    const view = render(<FindingDetail findingId={finding.id} />);
    await user.click(
      await screen.findByRole("button", { name: "Acknowledge" }),
    );
    view.rerender(<FindingDetail findingId={b} />);
    expect(
      screen.queryByRole("heading", { name: finding.title }),
    ).not.toBeInTheDocument();
    await act(async () => finishAck({ ...finding, status: "acknowledged" }));
    expect(screen.queryByText("Acknowledged")).not.toBeInTheDocument();
    await act(async () => finishB({ ...finding, id: b, title: "B finding" }));
    expect(
      await screen.findByRole("heading", { name: "B finding" }),
    ).toBeVisible();
  });
  it("ignores A detail arriving after B", async () => {
    const b = "22222222-2222-4222-8222-222222222222";
    let finishA: (value: unknown) => void = () => {};
    api.detail
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            finishA = resolve;
          }),
      )
      .mockResolvedValueOnce({ ...finding, id: b, title: "B finding" });
    const view = render(<FindingDetail findingId={finding.id} />);
    await waitFor(() => expect(api.detail).toHaveBeenCalledTimes(1));
    view.rerender(<FindingDetail findingId={b} />);
    await screen.findByRole("heading", { name: "B finding" });
    await act(async () => finishA(finding));
    expect(
      screen.queryByRole("heading", { name: finding.title }),
    ).not.toBeInTheDocument();
  });
  it("removes privileged content after acknowledgement access is denied", async () => {
    api.acknowledge.mockRejectedValueOnce(new ApiError(403, "Forbidden"));
    const user = userEvent.setup();
    render(<FindingDetail findingId={finding.id} />);
    await user.click(
      await screen.findByRole("button", { name: "Acknowledge" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("access");
    expect(
      screen.queryByRole("heading", { name: finding.title }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Acknowledge" }),
    ).not.toBeInTheDocument();
  });
  it("does not offer acknowledgement for an unknown backend status", async () => {
    api.detail.mockResolvedValue({ ...finding, status: "resolved" });
    render(<FindingDetail findingId={finding.id} />);
    expect(
      await screen.findByText(
        "Status: resolved. No acknowledgement action is available.",
      ),
    ).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Acknowledge" }),
    ).not.toBeInTheDocument();
  });
  it("does not display boolean or non-finite numeric snapshot values", async () => {
    api.detail.mockResolvedValue({
      ...finding,
      evidence: { review_comment_count: true },
      metrics: { review_comment_count: Infinity },
    });
    render(<FindingDetail findingId={finding.id} />);
    expect(
      (
        await screen.findAllByText(
          "Supported snapshot values have an unsupported format.",
        )
      ).length,
    ).toBe(2);
    expect(document.body).not.toHaveTextContent("Infinity");
  });
});
