import { useEffect, useRef, type ReactNode } from "react";

interface ModalProps {
  title: string;
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  size?: "sm" | "lg" | "xl";
  icon?: string;
}

/** Accessible Bootstrap-styled modal controlled by React state. */
export function Modal({ title, open, onClose, children, footer, size, icon }: ModalProps) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    document.addEventListener("keydown", onKey, true);
    setTimeout(() => {
      const focusable = ref.current?.querySelector<HTMLElement>("input, select, textarea, button.btn-primary");
      focusable?.focus();
    }, 30);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      previous?.focus?.();
    };
  }, [open, onClose]);
  if (!open) return null;
  return (
    <>
      <div className="modal-backdrop fade show" />
      <div className="modal fade show d-block" role="dialog" aria-modal="true" aria-label={title} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
        <div className={`modal-dialog modal-dialog-centered modal-dialog-scrollable ${size ? `modal-${size}` : ""}`} ref={ref}>
          <div className="modal-content shadow">
            <div className="modal-header py-2">
              <h5 className="modal-title fs-6 fw-semibold">{icon && <i className={`bi bi-${icon} me-2`} />}{title}</h5>
              <button type="button" className="btn-close" aria-label="Close" onClick={onClose} />
            </div>
            <div className="modal-body">{children}</div>
            {footer && <div className="modal-footer py-2">{footer}</div>}
          </div>
        </div>
      </div>
    </>
  );
}

interface ConfirmProps {
  open: boolean;
  title: string;
  message: ReactNode;
  confirmLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDialog({ open, title, message, confirmLabel = "OK", danger, onConfirm, onCancel }: ConfirmProps) {
  return (
    <Modal open={open} title={title} onClose={onCancel} size="sm"
      footer={<>
        <button className="btn btn-outline-secondary btn-sm" onClick={onCancel}>Cancel</button>
        <button className={`btn btn-sm ${danger ? "btn-danger" : "btn-primary"}`} onClick={onConfirm}>{confirmLabel}</button>
      </>}>
      <div className="small">{message}</div>
    </Modal>
  );
}

export function Spinner({ label = "Loading…", small }: { label?: string; small?: boolean }) {
  return (
    <span className="d-inline-flex align-items-center gap-2 text-body-secondary">
      <span className={`spinner-border ${small ? "spinner-border-sm" : ""}`} role="status" aria-hidden="true" />
      <span className={small ? "small" : ""}>{label}</span>
    </span>
  );
}
