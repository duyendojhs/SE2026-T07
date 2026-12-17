import { render, screen, waitFor } from "@testing-library/react";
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
      "Member",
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
      "Member",
      "PRs opened",
      "Reviews",
      "Issues closed",
    ]);
    expect(
      screen.getByRole("heading", { name: "Commit counts are hidden" }),
    ).toBeVisible();
    expect(screen.getByText(/commits_without_author_login/)).toBeVisible();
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
});
