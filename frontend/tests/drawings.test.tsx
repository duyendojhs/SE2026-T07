import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import InstallPage from "@/app/(workspace)/install/page";
import NotFound from "@/app/not-found";

describe("page drawings", () => {
  it("joins a repository to the product mark on the install page", () => {
    render(<InstallPage />);

    const drawing = screen.getByTestId("connect-drawing");
    expect(drawing).toHaveAttribute("aria-hidden", "true");
    expect(drawing).toHaveTextContent("");
    expect(drawing).toContainElement(screen.getByTestId("product-mark"));
  });

  it("says whose page is missing, above its drawing", () => {
    render(<NotFound />);

    const drawing = screen.getByTestId("lost-drawing");
    expect(drawing).toHaveAttribute("aria-hidden", "true");
    const name = screen.getByText("Project Coach");
    expect(
      name.compareDocumentPosition(drawing) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(screen.getByTestId("product-mark")).toBeVisible();
  });
});
