import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import HomePage from "@/app/(workspace)/page";
import NotFound from "@/app/not-found";

it("states unavailable data without offering inactive business controls", () => {
  render(<HomePage />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Overview",
  );
  expect(
    screen.getByText("Repository data is not yet available"),
  ).toBeVisible();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("offers recovery for unknown routes", () => {
  render(<NotFound />);
  expect(
    screen.getByRole("link", { name: "Return to overview" }),
  ).toHaveAttribute("href", "/");
});
