import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ContributionMapPage from "@/app/(workspace)/contribution-map/page";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => vi.unstubAllGlobals());

describe("contribution map page", () => {
  it("renders 4 columns alphabetically without totals or ranking", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: "alice",
              prs_opened: 2,
              reviews: 5,
              issues_closed: 1,
              commits: 9,
            },
            {
              login: "bob",
              prs_opened: 7,
              reviews: 1,
              issues_closed: 4,
              commits: 3,
            },
          ],
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(<ContributionMapPage />);

    await waitFor(() => expect(screen.getByText("alice")).toBeVisible());
    const headers = screen
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent);
    expect(headers).toEqual([
      "Member (A–Z)",
      "PRs opened",
      "Reviews",
      "Issues closed",
      "Commits",
    ]);
    expect(headers).not.toContain("Total");
    expect(headers).not.toContain("Score");
    expect(headers).not.toContain("Rank");
    const rows = screen.getAllByRole("row");
    expect(rows[1]).toHaveTextContent("alice");
    expect(rows[2]).toHaveTextContent("bob");
    expect(screen.getByText("Weak signal")).toBeVisible();
    expect(screen.getByText("Participating members shown: 2")).toBeVisible();
  });

  it("hides the commit column and explains why when commits are unreliable", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: "alice",
              prs_opened: 0,
              reviews: 0,
              issues_closed: 0,
              commits: 0,
            },
          ],
          commits_reliable: false,
          commits_unreliable_reasons: ["commits_without_author_login"],
        },
      }),
    });
    render(<ContributionMapPage />);

    await waitFor(() => expect(screen.getByText("alice")).toBeVisible());
    const headers = screen
      .getAllByRole("columnheader")
      .map((cell) => cell.textContent);
    expect(headers).toEqual([
      "Member (A–Z)",
      "PRs opened",
      "Reviews",
      "Issues closed",
    ]);
    expect(
      screen.getByRole("heading", { name: "Commit counts are hidden" }),
    ).toBeVisible();
    expect(
      screen.getByText(/Some stored commits have no recorded author/),
    ).toBeVisible();
    expect(screen.queryByText(/commits_without_author_login/)).toBeNull();
    expect(screen.getByText("Participating members shown: 1")).toBeVisible();
  });

  it("explains the opt-in requirement when nobody has consented", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [],
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(<ContributionMapPage />);
    await waitFor(() =>
      expect(
        screen.getByText(
          /No members have opted in to the contribution map yet/,
        ),
      ).toBeVisible(),
    );
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Open consent settings" }),
    ).toHaveAttribute("href", "/settings/consents");
    expect(screen.queryByText("Weak signal")).not.toBeInTheDocument();
  });

  it.each([5, 6])("labels %i visible members accurately", async (count) => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: Array.from({ length: count }, (_, index) => ({
            login: `member-${index + 1}`,
            prs_opened: 0,
            reviews: 0,
            issues_closed: 0,
            commits: 0,
          })),
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(<ContributionMapPage />);

    await waitFor(() =>
      expect(screen.getAllByRole("row")).toHaveLength(count + 1),
    );
    if (count < 6) {
      expect(screen.getByText("Weak signal")).toBeVisible();
      expect(
        screen.getByText(`Participating members shown: ${count}`),
      ).toBeVisible();
    } else {
      expect(screen.queryByText("Weak signal")).not.toBeInTheDocument();
      expect(
        screen.queryByText(/Participating members shown/),
      ).not.toBeInTheDocument();
    }
    expect(
      screen.queryByRole("button", { name: /sort|rank|score/i }),
    ).not.toBeInTheDocument();
  });

  it("omits a withdrawn member on a fresh response", async () => {
    let consented = true;
    const fetchHandle = stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: "alice",
              prs_opened: 1,
              reviews: 1,
              issues_closed: 1,
              commits: 1,
            },
            ...(consented
              ? [
                  {
                    login: "bob",
                    prs_opened: 1,
                    reviews: 1,
                    issues_closed: 1,
                    commits: 1,
                  },
                ]
              : []),
          ],
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    const first = render(<ContributionMapPage />);
    await waitFor(() => expect(screen.getByText("bob")).toBeVisible());
    first.unmount();

    consented = false;
    render(<ContributionMapPage />);
    await waitFor(() => expect(screen.getByText("alice")).toBeVisible());
    expect(screen.queryByText("bob")).not.toBeInTheDocument();
    expect(screen.getByText("Participating members shown: 1")).toBeVisible();
    expect(
      fetchHandle.mock.calls.filter(([input]) =>
        String(input).includes("/contribution-map"),
      ),
    ).toHaveLength(2);
  });

  it("exposes an accessible focusable scroll region and table semantics", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: "alice",
              prs_opened: 2,
              reviews: 5,
              issues_closed: 1,
              commits: 9,
            },
            {
              login: "bob",
              prs_opened: 7,
              reviews: 1,
              issues_closed: 4,
              commits: 3,
            },
          ],
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(<ContributionMapPage />);

    const region = await screen.findByRole("region", {
      name: "Contribution map",
    });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toHaveClass("overflow-x-auto");
    expect(region).toHaveClass("rounded");
    expect(region).toHaveClass("focus-visible:outline-offset-2");

    const table = screen.getByRole("table", {
      name: "Contribution map activity counts",
    });
    expect(region).toContainElement(table);
    expect(
      screen.getByText("Contribution map activity counts", {
        selector: "caption",
      }),
    ).toHaveClass("sr-only");

    for (const columnHeader of screen.getAllByRole("columnheader")) {
      expect(columnHeader).toHaveAttribute("scope", "col");
    }

    const rowHeaders = screen.getAllByRole("rowheader");
    expect(rowHeaders.map((cell) => cell.textContent)).toEqual([
      "alice",
      "bob",
    ]);
    for (const rowHeader of rowHeaders) {
      expect(rowHeader).toHaveAttribute("scope", "row");
    }

    expect(screen.getByText("Weak signal")).toBeVisible();
  });

  it("does not steal focus from an outside element on initial load", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: "alice",
              prs_opened: 2,
              reviews: 5,
              issues_closed: 1,
              commits: 9,
            },
          ],
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(
      <div>
        <button type="button">Outside control</button>
        <ContributionMapPage />
      </div>,
    );

    const outsideButton = screen.getByRole("button", {
      name: "Outside control",
    });
    outsideButton.focus();
    expect(outsideButton).toHaveFocus();

    await screen.findByRole("table", {
      name: "Contribution map activity counts",
    });
    expect(outsideButton).toHaveFocus();
  });

  it("announces errors with role=alert and refocuses Retry on double failure", async () => {
    const user = userEvent.setup();
    let calls = 0;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => {
        calls += 1;
        return {
          status: 500,
          body: { detail: `Failure ${calls}` },
        };
      },
    });
    render(<ContributionMapPage />);

    const firstAlert = await screen.findByRole("alert");
    expect(firstAlert).toHaveTextContent(/The server had a problem/);

    await user.click(screen.getByRole("button", { name: "Retry" }));

    const secondAlert = await screen.findByRole("alert");
    expect(secondAlert).toHaveTextContent(/The server had a problem/);
    expect(screen.getByRole("button", { name: "Retry" })).toHaveFocus();
  });

  it("restores focus to the Contribution map region when Retry recovers with members", async () => {
    const user = userEvent.setup();
    let fail = true;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => {
        if (fail) {
          fail = false;
          return { status: 500, body: { detail: "Temporary error" } };
        }
        return {
          body: {
            members: [
              {
                login: "alice",
                prs_opened: 1,
                reviews: 2,
                issues_closed: 3,
                commits: 4,
              },
            ],
            commits_reliable: true,
            commits_unreliable_reasons: [],
          },
        };
      },
    });
    render(<ContributionMapPage />);

    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    const region = await screen.findByRole("region", {
      name: "Contribution map",
    });
    expect(region).toHaveFocus();
  });

  it("restores focus to the empty-state message when Retry recovers with 0 members", async () => {
    const user = userEvent.setup();
    let fail = true;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => {
        if (fail) {
          fail = false;
          return { status: 500, body: { detail: "Temporary error" } };
        }
        return {
          body: {
            members: [],
            commits_reliable: true,
            commits_unreliable_reasons: [],
          },
        };
      },
    });
    render(<ContributionMapPage />);

    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    const emptyMessage = await screen.findByText(
      /No members have opted in to the contribution map yet/,
    );
    expect(emptyMessage).toHaveAttribute("tabindex", "-1");
    expect(emptyMessage).toHaveFocus();
  });

  it("restores focus to the fallback message when Retry recovers with no data", async () => {
    const user = userEvent.setup();
    let fail = true;
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => {
        if (fail) {
          fail = false;
          return { status: 500, body: { detail: "Temporary error" } };
        }
        return { body: null };
      },
    });
    render(<ContributionMapPage />);

    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "Retry" }));

    const fallbackMessage = await screen.findByText("No contribution data.");
    expect(fallbackMessage).toHaveAttribute("tabindex", "-1");
    expect(fallbackMessage).toHaveFocus();
  });

  it("applies wrapping classes to long member logins and unreliable reasons", async () => {
    const longLogin = "very-long-unspaced-member-identifier-".repeat(3);
    const longReason = "commits_without_verifiable_author_login_".repeat(3);
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: longLogin,
              prs_opened: 1,
              reviews: 0,
              issues_closed: 0,
              commits: 0,
            },
          ],
          commits_reliable: false,
          commits_unreliable_reasons: [longReason],
        },
      }),
    });
    render(<ContributionMapPage />);

    const loginCell = await screen.findByRole("rowheader", { name: longLogin });
    expect(loginCell).toHaveClass("break-words");
    expect(loginCell).toHaveClass("[overflow-wrap:anywhere]");

    const reasonText = screen.getByText(new RegExp(longReason));
    expect(reasonText).toHaveClass("break-words");
    expect(reasonText).toHaveClass("[overflow-wrap:anywhere]");
  });

  it("keeps the member column in place while the table scrolls", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: "an-nguyen",
              prs_opened: 1,
              reviews: 2,
              issues_closed: 3,
              commits: 4,
            },
          ],
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(<ContributionMapPage />);

    const rowHeader = await screen.findByRole("rowheader", {
      name: "an-nguyen",
    });
    for (const cell of [
      screen.getByRole("columnheader", { name: "Member (A–Z)" }),
      rowHeader,
    ]) {
      expect(cell).toHaveClass("sticky", "left-0", "bg-[var(--surface)]");
    }
    expect(screen.getByText("an-nguyen")).toHaveClass("w-max");
  });

  it.each([
    [
      [
        "commits_without_author_login",
        "squash_merge_sha_not_in_stored_commits",
      ],
      [
        "Some stored commits have no recorded author, so they cannot be credited to a member.",
        "The merge commits of some merged pull requests are missing from the stored data, so commit counts would be incomplete.",
      ],
    ],
    [
      ["a_new_reason", "another_new_reason"],
      ["a_new_reason", "another_new_reason"],
    ],
  ])("lists one sentence per reason for %j", async (reasons, sentences) => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [],
          commits_reliable: false,
          commits_unreliable_reasons: reasons,
        },
      }),
    });
    render(<ContributionMapPage />);

    const items = await screen.findAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual(sentences);
  });

  it("lines the numbers up on the right under their headings", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [
            {
              login: "alice",
              prs_opened: 2,
              reviews: 5,
              issues_closed: 1,
              commits: 9,
            },
          ],
          commits_reliable: true,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(<ContributionMapPage />);

    await screen.findByRole("table");
    const [member, ...numbers] = screen.getAllByRole("columnheader");
    expect(member).not.toHaveClass("text-right");
    for (const cell of [...numbers, ...screen.getAllByRole("cell")]) {
      expect(cell).toHaveClass("text-right", "tabular-nums");
    }
  });

  it("says under the title what is counted", () => {
    stubApi({ "GET /api/v1/me": () => ({ body: ME_READY }) });
    render(<ContributionMapPage />);
    expect(
      screen.getByText(
        "Pull requests opened, reviews, issues closed and commits on record for members who opted in. Listed A–Z, without totals or rankings.",
      ),
    ).toBeInTheDocument();
  });

  it("says the reason is unknown when none is sent", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: ME_READY }),
      "GET /api/v1/tenants/acme/contribution-map": () => ({
        body: {
          members: [],
          commits_reliable: false,
          commits_unreliable_reasons: [],
        },
      }),
    });
    render(<ContributionMapPage />);
    expect(await screen.findByText("Reason: unknown.")).toBeVisible();
  });
});
