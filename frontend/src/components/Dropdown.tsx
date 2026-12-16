import { useEffect, useRef, useState, type ReactNode } from "react";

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

/** Small controlled dropdown (no Bootstrap JS needed; closes on outside click / Esc). */
export function Dropdown({ label, children, title, buttonClass = "btn btn-sm btn-light", menuClass = "", align = "start", disabled, testId }: DropdownProps) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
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
      <button type="button" className={`${buttonClass} dropdown-toggle`} title={title} aria-label={title} aria-expanded={open}
        disabled={disabled} data-testid={testId} onMouseDown={(e) => e.preventDefault()} onClick={() => setOpen((o) => !o)}>
        {label}
      </button>
      {open && (
        <div className={`dropdown-menu show shadow-sm ${align === "end" ? "dropdown-menu-end end-0" : ""} ${menuClass}`}
          style={align === "end" ? { right: 0, left: "auto" } : undefined}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}
