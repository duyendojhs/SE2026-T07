import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import HomePage from "@/app/(workspace)/page";
import InstallPage from "@/app/(workspace)/install/page";
import LoginPage from "@/app/(workspace)/login/page";
import NotAuthorizedPage from "@/app/(workspace)/not-authorized/page";
import NotFound from "@/app/not-found";
import { metadata as page0 } from "@/app/(workspace)/page";
import { metadata as page1 } from "@/app/(workspace)/progress/page";
import { metadata as page2 } from "@/app/(workspace)/findings/page";
import { metadata as page3 } from "@/app/(workspace)/findings/[id]/page";
import { metadata as page4 } from "@/app/(workspace)/coaching/page";
import { metadata as page5 } from "@/app/(workspace)/contribution-map/page";
import { metadata as page6 } from "@/app/(workspace)/collaboration-graph/page";
import { metadata as page7 } from "@/app/(workspace)/weekly-summary/page";
import { metadata as page8 } from "@/app/(workspace)/pulse/page";
import { metadata as page9 } from "@/app/(workspace)/settings/consents/page";
import { metadata as page10 } from "@/app/(workspace)/transparency/page";
import { metadata as page11 } from "@/app/(workspace)/privacy/page";
import { metadata as page12 } from "@/app/(workspace)/login/page";
import { metadata as page13 } from "@/app/(workspace)/install/page";
import { metadata as page14 } from "@/app/(workspace)/not-authorized/page";
import { metadata as page15 } from "@/app/not-found";
import { metadata as root } from "@/app/layout";

it("offers recovery for unknown routes", () => {
  render(<NotFound />);
  expect(
    screen.getByRole("link", { name: "Return to overview" }),
  ).toHaveAttribute("href", "/");
});

it("renders the sign-in page with the GitHub login endpoint", () => {
  render(<LoginPage />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Sign in",
  );
  expect(
    screen.getByRole("link", { name: "Sign in with GitHub" }),
  ).toHaveAttribute(
    "href",
    expect.stringMatching(/\/api\/v1\/auth\/github\/login$/),
  );
});

it("renders the install and not-authorized pages", () => {
  const { unmount } = render(<InstallPage />);
  expect(
    screen.getByRole("link", { name: "Install GitHub App" }),
  ).toHaveAttribute(
    "href",
    expect.stringMatching(/\/api\/v1\/auth\/github\/install$/),
  );
  unmount();
  render(<NotAuthorizedPage />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Not authorized",
  );
  expect(
    screen.getByRole("link", { name: "Install GitHub App" }),
  ).toBeInTheDocument();
});

it("exports a home page component", () => {
  expect(typeof HomePage).toBe("function");
});

it("gives every page its own title", () => {
  expect(root.title).toEqual({
    default: "GitHub Project Coach",
    template: "%s · GitHub Project Coach",
  });
  expect(
    [
      page0,
      page1,
      page2,
      page3,
      page4,
      page5,
      page6,
      page7,
      page8,
      page9,
      page10,
      page11,
      page12,
      page13,
      page14,
      page15,
    ].map((metadata) => metadata.title),
  ).toEqual([
    "Overview",
    "Progress",
    "Findings",
    "Finding detail",
    "Coaching",
    "Contribution map",
    "Collaboration graph",
    "Weekly summary",
    "Weekly pulse",
    "Consents",
    "Transparency",
    "Privacy",
    "Sign in",
    "Install the GitHub App",
    "Not authorized",
    "Page not found",
  ]);
});
