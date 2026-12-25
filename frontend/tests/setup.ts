import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
const media = new EventTarget();
let desktop = false;
export function setDesktop(value: boolean): void {
  desktop = value;
  media.dispatchEvent(new Event("change"));
}
beforeEach(() => {
  desktop = false;
  document.body.style.overflow = "";
});
afterEach(() => {
  cleanup();
  document.body.style.overflow = "";
});
// State tests only; native modal behavior requires separate browser verification.
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
Object.defineProperty(window, "matchMedia", {
  value: vi.fn(() => ({
    get matches() {
      return desktop;
    },
    addEventListener: media.addEventListener.bind(media),
    removeEventListener: media.removeEventListener.bind(media),
  })),
});
// The contents list watches its sections; jsdom cannot.
if (!("IntersectionObserver" in window)) {
  Object.defineProperty(window, "IntersectionObserver", {
    configurable: true,
    writable: true,
    value: class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    },
  });
}
