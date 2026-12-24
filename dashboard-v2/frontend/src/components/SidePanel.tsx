import { useEffect, useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

/** Detail panel on the right edge. Closes on Esc, on the × button and on a click outside; focus goes back to the card that opened it. */
export function SidePanel({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const panel = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    panel.current?.querySelector<HTMLElement>(".side-panel-close")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close.current();
      if (event.key !== "Tab" || !panel.current) return;
      const items = panel.current.querySelectorAll<HTMLElement>("a[href], button");
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      const outside = !panel.current.contains(active);
      if (event.shiftKey ? active === first || outside : active === last || outside) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      opener?.focus({ preventScroll: true });
    };
  }, []);
  return createPortal(<div className="side-panel-scrim" onClick={onClose}>
    <aside ref={panel} className="side-panel" role="dialog" aria-modal="true" aria-label={label} onClick={(event) => event.stopPropagation()}>
      <button type="button" className="side-panel-close" aria-label="Close" onClick={onClose}>×</button>
      {children}
    </aside>
  </div>, document.body);
}
