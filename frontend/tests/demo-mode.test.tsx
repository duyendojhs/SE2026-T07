import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import LoginPage from "@/app/login/page";
import { RequireTenant } from "@/shared/components/layout/RequireTenant";
import { ME_READY, stubApi } from "./mockApi";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("demo mode UI", () => {
  it("shows the demo login button on /login when demo_mode is true", async () => {
    const fetchMock = stubApi({
      "GET /api/v1/auth/mode": () => ({ body: { demo_mode: true } }),
      "POST /api/v1/auth/demo": () => ({
        body: { tenant_slug: "demo-team", role: "owner", demo_mode: true },
      }),
    });

    render(<LoginPage />);

    const button = await screen.findByRole("button", {
      name: "Enter Demo Workspace (Synthetic Data)",
    });
    expect(button).toBeVisible();
    expect(fetchMock.mock.calls.length).toBe(1);
  });

  it("hides the demo login button when demo_mode is false or endpoint fails", async () => {
    stubApi({
      "GET /api/v1/auth/mode": () => ({ body: { demo_mode: false } }),
    });

    const { unmount } = render(<LoginPage />);
    await waitFor(() => {
      expect(
        screen.queryByRole("button", {
          name: "Enter Demo Workspace (Synthetic Data)",
        }),
      ).not.toBeInTheDocument();
    });
    unmount();

    stubApi({});
    render(<LoginPage />);
    await waitFor(() => {
      expect(
        screen.queryByRole("button", {
          name: "Enter Demo Workspace (Synthetic Data)",
        }),
      ).not.toBeInTheDocument();
    });
  });

  it("allows entering demo workspace from unauthorized RequireTenant and shows demo banner", async () => {
    let signedIn = false;
    stubApi({
      "GET /api/v1/me": () =>
        signedIn
          ? {
              body: {
                ...ME_READY,
                tenant_slug: "demo-team",
                demo_mode: true,
              },
            }
          : { status: 401, body: { detail: "Unauthorized" } },
      "GET /api/v1/auth/mode": () => ({ body: { demo_mode: true } }),
      "POST /api/v1/auth/demo": () => {
        signedIn = true;
        return {
          body: { tenant_slug: "demo-team", role: "owner", demo_mode: true },
        };
      },
    });

    const user = userEvent.setup();
    render(
      <RequireTenant>
        {({ slug }) => <p>Loaded workspace: {slug}</p>}
      </RequireTenant>,
    );

    const button = await screen.findByRole("button", {
      name: "Enter Demo Workspace (Synthetic Data)",
    });
    await user.click(button);

    expect(
      await screen.findByText("Loaded workspace: demo-team"),
    ).toBeVisible();
    expect(
      screen.getByText("Demo Workspace · Synthetic Data · Consent Pre-Seeded"),
    ).toBeVisible();
  });

  it("hides the demo banner when demo_mode is false", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: { ...ME_READY, demo_mode: false } }),
    });

    render(
      <RequireTenant>
        {({ slug }) => <p>Loaded workspace: {slug}</p>}
      </RequireTenant>,
    );

    expect(await screen.findByText("Loaded workspace: acme")).toBeVisible();
    expect(
      screen.queryByText(
        "Demo Workspace · Synthetic Data · Consent Pre-Seeded",
      ),
    ).not.toBeInTheDocument();
  });
});

describe("workspace states", () => {
  const page = () => (
    <RequireTenant>
      {({ slug }) => <p>Loaded workspace: {slug}</p>}
    </RequireTenant>
  );

  it("draws the demo banner as a notice, not as a data card", async () => {
    stubApi({
      "GET /api/v1/me": () => ({ body: { ...ME_READY, demo_mode: true } }),
    });
    render(page());
    const banner = await screen.findByText(
      "Demo Workspace · Synthetic Data · Consent Pre-Seeded",
    );
    expect(banner.className).toContain("--primary-soft");
  });

  it("turns the loading icon, but not with reduced motion", () => {
    stubApi({ "GET /api/v1/me": () => new Promise(() => {}) });
    const { container } = render(page());
    expect(screen.getByRole("status")).toHaveTextContent("Loading workspace");
    expect(container.querySelector("svg")).toHaveClass(
      "motion-safe:animate-spin",
    );
  });
});
