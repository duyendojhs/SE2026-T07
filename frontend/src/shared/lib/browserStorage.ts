/** What the app keeps in the browser. Shown by the cookie dialog and Privacy. */
export const BROWSER_STORAGE = [
  {
    title: "Sign-in cookies",
    status: "Always active",
    text: "One keeps you signed in for up to a day, or until you sign out. Another protects the GitHub sign-in while it runs and lasts at most 10 minutes.",
  },
  {
    title: "Sidebar preference",
    status: "Optional",
    text: "Remembers whether the sidebar is collapsed. It is not a cookie: it stays in this browser and is never sent to us.",
  },
  {
    title: "Analytics & advertising cookies",
    status: "Not used",
    text: "We don’t use cookies to track your activity or show ads.",
  },
] as const;
