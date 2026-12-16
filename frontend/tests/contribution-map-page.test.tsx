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
  });
});
