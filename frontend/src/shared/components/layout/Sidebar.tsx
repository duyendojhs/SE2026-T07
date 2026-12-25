"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { ChevronDown, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { navigationGroups } from "@/shared/config/navigation";
import { AccountSlot } from "./AccountSlot";

interface Tooltip {
  label: string;
  /** What the control's name does not already say. */
  more?: string;
  id: string;
  control: HTMLElement;
  /** The control's place in the window. */
  box: DOMRect;
}

export function Sidebar({
  collapsed = false,
  onToggle,
  onNavigate,
}: {
  /** Icons only. The names stay as accessible names and tooltips. */
  collapsed?: boolean;
  /** Shows the desktop bottom bar. The mobile drawer has none. */
  onToggle?: () => void;
  onNavigate?: () => void;
}): React.JSX.Element {
  const pathname = usePathname();
  const id = useId();
  const [closed, setClosed] = useState<ReadonlySet<string>>(new Set());
  // Fixed to the window: inside the scrolling sidebar it would be clipped.
  const [tooltip, setTooltip] = useState<Tooltip | null>(null);
  const shown = collapsed ? tooltip : null;

  useEffect(() => {
    if (!shown) return;
    const dismiss = (event: KeyboardEvent): void => {
      if (event.key === "Escape") setTooltip(null);
    };
    window.addEventListener("keydown", dismiss);
    return () => window.removeEventListener("keydown", dismiss);
  }, [shown]);

  const show =
    (label: string, more?: string) => (event: React.SyntheticEvent) => {
      const control = event.currentTarget as HTMLElement;
      setTooltip({
        label,
        more,
        id: `${id}-tooltip`,
        control,
        box: control.getBoundingClientRect(),
      });
    };
  const hide = (): void => setTooltip(null);
  // Moving between a control and its tooltip leaves the tooltip up.
  const leave = (event: React.MouseEvent): void => {
    const to = event.relatedTarget;
    const onTooltip =
      to instanceof Element && to.closest("[data-tooltip]") !== null;
    // A part of the control, such as its icon, is the control.
    const onControl = to instanceof Node && shown?.control.contains(to);
    if (!onTooltip && !onControl) hide();
  };
  const named = (label: string, more?: string) => ({
    onMouseEnter: show(label, more),
    onMouseLeave: leave,
    onFocus: show(label, more),
    onBlur: hide,
    "aria-describedby":
      more && shown?.label === label ? `${id}-tooltip` : undefined,
  });

  const toggleGroup = (title: string): void =>
    setClosed((current) => {
      const next = new Set(current);
      if (!next.delete(title)) next.add(title);
      return next;
    });

  const Toggle = collapsed ? PanelLeftOpen : PanelLeftClose;
  const toggleLabel = collapsed ? "Expand sidebar" : "Collapse sidebar";

  return (
    <div className={`flex flex-col ${onToggle ? "h-full" : "min-h-full"}`}>
      <div
        className={`shell-border flex shrink-0 items-center gap-3 overflow-hidden border-b py-3 ${collapsed ? "justify-center px-2" : onToggle ? "px-4" : "pl-4 pr-16"}`}
      >
        <span
          aria-hidden="true"
          className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-[var(--primary)] text-xs font-bold text-white"
        >
          PC
        </span>
        <span
          className={
            collapsed
              ? "sr-only"
              : // Only the desktop keeps one line, for the width animation.
                `min-w-0 leading-tight ${onToggle ? "whitespace-nowrap" : ""}`
          }
        >
          <span className="block text-sm font-bold">Project Coach</span>
          <span className="muted block text-xs">
            {/* The drawer is wider and has room for the whole sentence. */}
            {onToggle
              ? "Metadata-only insights"
              : "Metadata-only collaboration insights"}
          </span>
        </span>
      </div>
      <nav
        aria-label="Main navigation"
        className={`flex-1 px-2 py-2 ${onToggle ? "min-h-0 overflow-y-auto" : ""}`}
        // A tooltip is fixed to the window and would stay behind.
        onScroll={hide}
      >
        {navigationGroups.map((group, index) => {
          const open = collapsed || !closed.has(group.title);
          const listId = `${id}-${index}`;
          return (
            <div
              key={group.title}
              className={
                collapsed && index > 0 ? "shell-border border-t pt-1" : ""
              }
            >
              {collapsed ? null : (
                <button
                  type="button"
                  aria-expanded={open}
                  aria-controls={listId}
                  onClick={() => toggleGroup(group.title)}
                  className="muted flex min-h-9 w-full items-center justify-between gap-2 rounded-lg px-3 text-left text-xs font-semibold uppercase tracking-wide lg:min-h-8"
                >
                  {group.title}
                  <ChevronDown
                    aria-hidden="true"
                    size={14}
                    className={`shrink-0 transition-transform duration-150 ${open ? "" : "-rotate-90"}`}
                  />
                </button>
              )}
              <ul id={listId} hidden={!open} className="space-y-0.5 pb-1">
                {group.items.map(({ href, label, icon: Icon }) => (
                  <li key={href}>
                    <Link
                      href={href}
                      className={`nav-link ${collapsed ? "nav-link-collapsed" : ""}`}
                      aria-current={
                        pathname === href ||
                        (href !== "/" && pathname.startsWith(`${href}/`))
                          ? "page"
                          : undefined
                      }
                      onClick={onNavigate}
                      {...(collapsed ? named(label) : {})}
                    >
                      <Icon aria-hidden="true" size={16} className="shrink-0" />
                      <span className={collapsed ? "sr-only" : ""}>
                        {label}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </nav>
      {onToggle ? (
        <div
          className={`shell-border flex items-center gap-2 border-t p-2 ${collapsed ? "flex-col" : "justify-end"}`}
        >
          <AccountSlot
            sidebar={{ collapsed, tooltip: named, hideTooltip: hide }}
          />
          <button
            type="button"
            aria-label={toggleLabel}
            aria-keyshortcuts="Control+B"
            title={collapsed ? undefined : `${toggleLabel} (Ctrl+B)`}
            onClick={() => {
              hide();
              onToggle();
            }}
            {...(collapsed ? named(toggleLabel, "Ctrl+B") : {})}
            className="muted shrink-0 rounded-lg p-2 hover:bg-[var(--surface-subtle)]"
          >
            <Toggle aria-hidden="true" size={18} />
          </button>
        </div>
      ) : null}
      {shown ? (
        // It starts where the control ends, so the pointer crosses no gap.
        <div
          // A new box per control: one that moved away from a resting pointer
          // would count as left and close.
          key={shown.label}
          data-tooltip
          onMouseLeave={leave}
          style={{
            top: shown.box.top,
            height: shown.box.height,
            left: shown.box.right,
            paddingLeft: Math.max(0, 62 - shown.box.right),
          }}
          className="fixed z-40 flex items-center"
        >
          <span
            role="tooltip"
            className="whitespace-nowrap rounded-lg bg-[var(--foreground)] px-2 py-1 text-xs font-medium text-white shadow-lg"
          >
            {shown.label}
            {shown.more ? (
              <>
                {" "}
                (<span id={shown.id}>{shown.more}</span>)
              </>
            ) : null}
          </span>
        </div>
      ) : null}
    </div>
  );
}
