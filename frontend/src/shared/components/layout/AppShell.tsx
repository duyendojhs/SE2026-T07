"use client";
import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { Header } from "./Header";
import { Sidebar } from "./Sidebar";
export function AppShell({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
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
  return (
    <div className="min-h-dvh">
      <a
        href="#main-content"
        className="surface sr-only z-50 rounded p-3 focus:not-sr-only focus:fixed focus:left-4 focus:top-4"
      >
        Skip to content
      </a>
      <aside className="surface shell-border fixed inset-y-0 left-0 hidden w-64 overflow-y-auto border-r lg:block">
        <Sidebar />
      </aside>
      <dialog
        ref={dialog}
        id="mobile-navigation"
        aria-label="Navigation menu"
        onCancel={() => setOpen(false)}
        onClick={(event) => {
          if (event.target === event.currentTarget) setOpen(false);
        }}
        className="surface fixed inset-y-0 left-0 m-0 h-dvh max-h-none w-80 max-w-[90vw] border-0 p-0"
      >
        <div className="relative h-full overflow-y-auto">
          <button
            type="button"
            autoFocus
            aria-label="Close navigation"
            onClick={() => setOpen(false)}
            className="absolute right-3 top-3 rounded p-2"
          >
            <X aria-hidden="true" />
          </button>
          <Sidebar onNavigate={() => setOpen(false)} />
        </div>
      </dialog>
      <div className="min-w-0 lg:pl-64">
        <Header
          open={open}
          onOpen={() => setOpen(true)}
          menuButtonRef={trigger}
        />
        <main
          id="main-content"
          tabIndex={-1}
          className="mx-auto max-w-6xl p-6 focus-visible:outline-offset-[-4px] sm:p-10"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
