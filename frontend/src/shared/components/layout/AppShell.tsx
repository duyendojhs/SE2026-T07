"use client";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { X } from "lucide-react";
import { useBackdropClose } from "@/shared/components/ui/useBackdropClose";
import { SidebarCollapsedContext } from "./CookieSettings";
import { Footer } from "./Footer";
import { Header } from "./Header";
import { HomeGate } from "./HomeGate";
import { SessionProvider } from "./SessionProvider";
import { Sidebar } from "./Sidebar";
import { readPreference, savePreference } from "./sidebarPreference";
const never = (): (() => void) => () => {};

export function AppShell({
  children,
  gateHome = false,
}: {
  children: React.ReactNode;
  /** "/" shows the sign-in page, not this frame, to a signed-out person. */
  gateHome?: boolean;
}): React.JSX.Element {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [collapsed, setCollapsed] = useState(false);
  const backdrop = useBackdropClose(() => setOpen(false));
  // The server draws the sidebar open. On the first render in the browser the
  // stored choice is applied; until then the head script holds the width.
  const inBrowser = useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
  const [restored, setRestored] = useState(false);
  if (inBrowser && !restored) {
    setRestored(true);
    setCollapsed(readPreference().value === "collapsed");
  }
  useLayoutEffect(() => {
    if (restored) document.documentElement.removeAttribute("data-sidebar");
  }, [restored]);
  // A stored value is the permission to keep it up to date.
  useEffect(() => {
    if (restored && readPreference().value !== null) savePreference(collapsed);
  }, [collapsed, restored]);
  useEffect(() => {
    const toggleOnShortcut = (event: KeyboardEvent): void => {
      if (!event.ctrlKey || event.altKey || event.shiftKey || event.metaKey) {
        return;
      }
      if (event.key.toLowerCase() !== "b" || event.repeat) return;
      // Ctrl+B means something else to a person who is typing.
      if (
        event.target instanceof Element &&
        event.target.closest(
          "input, textarea, select, [contenteditable]:not([contenteditable=false])",
        )
      ) {
        return;
      }
      event.preventDefault();
      setCollapsed((value) => !value);
    };
    window.addEventListener("keydown", toggleOnShortcut);
    return () => window.removeEventListener("keydown", toggleOnShortcut);
  }, []);
  useEffect(() => {
    const element = dialog.current;
    if (!open || !element) return;
    const opener = trigger.current;
    const media = window.matchMedia("(min-width: 1024px)");
    const closeOnDesktop = (): void => {
      if (media.matches) setOpen(false);
    };
    if (media.matches) {
      closeOnDesktop();
      document.getElementById("main-content")?.focus();
      return;
    }
    element.showModal();
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    media.addEventListener("change", closeOnDesktop);
    return () => {
      element.close();
      document.body.style.overflow = previous;
      media.removeEventListener("change", closeOnDesktop);
      if (media.matches) document.getElementById("main-content")?.focus();
      else opener?.focus();
    };
  }, [open]);
  const frame = (
    <SidebarCollapsedContext.Provider value={collapsed}>
      <div className="min-h-dvh">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:border focus:border-[var(--control-border)] focus:bg-[var(--surface)] focus:px-3 focus:py-2 focus:shadow-lg"
        >
          Skip to content
        </a>
        <aside
          // Only the menu inside scrolls, so that the account panel can leave
          // the sidebar. Above the page, which comes later in the document.
          className={`app-sidebar surface shell-border fixed inset-y-0 left-0 z-20 hidden border-r transition-[width] duration-200 lg:block ${collapsed ? "w-[58px]" : "w-[244px]"}`}
        >
          <Sidebar
            collapsed={collapsed}
            onToggle={() => setCollapsed((value) => !value)}
          />
        </aside>
        <dialog
          ref={dialog}
          id="mobile-navigation"
          aria-label="Navigation menu"
          onCancel={() => setOpen(false)}
          {...backdrop}
          className="surface fixed inset-y-0 left-0 m-0 h-dvh max-h-none w-80 max-w-[90vw] border-0 p-0 text-[var(--foreground)]"
        >
          <div className="relative h-full overflow-y-auto">
            <button
              type="button"
              autoFocus
              aria-label="Close navigation"
              onClick={() => setOpen(false)}
              className="absolute right-3 top-3 rounded-lg p-2 hover:bg-[var(--surface-subtle)]"
            >
              <X aria-hidden="true" />
            </button>
            <Sidebar onNavigate={() => setOpen(false)} />
          </div>
        </dialog>
        <div
          className={`app-content flex min-h-dvh min-w-0 flex-col transition-[padding] duration-200 ${collapsed ? "lg:pl-[58px]" : "lg:pl-[244px]"}`}
        >
          <Header
            open={open}
            onOpen={() => setOpen(true)}
            menuButtonRef={trigger}
          />
          <main
            id="main-content"
            tabIndex={-1}
            className="mx-auto w-full max-w-[90rem] flex-1 p-4 focus-visible:outline-offset-[-4px] sm:p-6"
          >
            {children}
          </main>
          <Footer />
        </div>
      </div>
    </SidebarCollapsedContext.Provider>
  );
  return (
    <SessionProvider>
      {gateHome ? <HomeGate>{frame}</HomeGate> : frame}
    </SessionProvider>
  );
}
