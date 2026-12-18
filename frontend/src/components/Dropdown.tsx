import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";

interface DropdownProps {
  label: ReactNode;
  children: (close: () => void) => ReactNode;
  title?: string;
  buttonClass?: string;
  menuClass?: string;
  align?: "start" | "end";
  disabled?: boolean;
  testId?: string;
}

/**
 * Small controlled dropdown (no Bootstrap JS needed; closes on outside click / Esc).
 * The menu is positioned against the viewport (position: fixed) so it is never cut off by a scrolling
 * container such as the ribbon, which clipped the Tone and Translate menus.
 */
export function Dropdown({ label, children, title, buttonClass = "btn btn-sm btn-light", menuClass = "", align = "start", disabled, testId }: DropdownProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<CSSProperties>({});
  useLayoutEffect(() => {
    if (!open || !buttonRef.current) return;
    const place = () => {
      const r = buttonRef.current!.getBoundingClientRect();
      const menuHeight = menuRef.current?.offsetHeight ?? 0;
      const below = window.innerHeight - r.bottom;
      // Open upwards only when there is clearly more room above.
      const up = menuHeight > below - 8 && r.top > below;
      const vertical: CSSProperties = up ? { bottom: window.innerHeight - r.top + 2 } : { top: r.bottom + 2 };
      const horizontal: CSSProperties = align === "end" ? { right: Math.max(4, window.innerWidth - r.right), left: "auto" } : { left: Math.max(4, r.left) };
      setPosition({ position: "fixed", margin: 0, ...vertical, ...horizontal,
        maxHeight: Math.max(160, (up ? r.top : below) - 16) });
    };
    place();
    const onScroll = (e: Event) => {
      if (menuRef.current && e.target instanceof Node && menuRef.current.contains(e.target)) return;
      setOpen(false);
    };
    window.addEventListener("resize", place);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [open, align]);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);
  return (
    <div className="dropdown d-inline-block" ref={ref}>
      <button ref={buttonRef} type="button" className={`${buttonClass} dropdown-toggle`} title={title} aria-label={title} aria-expanded={open}
        disabled={disabled} data-testid={testId} onMouseDown={(e) => e.preventDefault()} onClick={() => setOpen((o) => !o)}>
        {label}
      </button>
      {open && (
        <div ref={menuRef} className={`dropdown-menu show shadow-sm ${menuClass}`} style={position}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}
