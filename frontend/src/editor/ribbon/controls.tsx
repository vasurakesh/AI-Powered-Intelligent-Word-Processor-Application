import { useState, type ReactNode } from "react";
import { Dropdown } from "../../components/Dropdown";

export function RibbonButton({ icon, label, title, onClick, active, disabled, large, testId, children }: {
  icon?: string; label?: string; title: string; onClick: () => void; active?: boolean; disabled?: boolean; large?: boolean;
  testId?: string; children?: ReactNode;
}) {
  return (
    <button type="button" className={`ribbon-btn ${large ? "ribbon-btn-lg" : ""} ${active ? "active" : ""}`} title={title}
      aria-label={title} aria-pressed={active} disabled={disabled} data-testid={testId}
      onMouseDown={(e) => e.preventDefault()} onClick={onClick}>
      {icon && <i className={`bi bi-${icon}`} />}
      {children}
      {label && <span className="ribbon-btn-label">{label}</span>}
    </button>
  );
}

export function RibbonGroup({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="ribbon-group" role="group" aria-label={title}>
      <div className="ribbon-group-body">{children}</div>
      <div className="ribbon-group-title">{title}</div>
    </div>
  );
}

const PALETTE = [
  "#000000", "#434343", "#666666", "#999999", "#cccccc", "#ffffff",
  "#c00000", "#ff0000", "#ffc000", "#ffff00", "#92d050", "#00b050",
  "#00b0f0", "#0070c0", "#002060", "#7030a0", "#e6b8af", "#f4cccc",
  "#fce5cd", "#fff2cc", "#d9ead3", "#d0e0e3", "#c9daf8", "#d9d2e9",
];

export function ColorPicker({ icon, title, value, onPick, onClear, clearLabel = "Automatic", testId }: {
  icon: string; title: string; value?: string | null; onPick: (color: string) => void; onClear: () => void; clearLabel?: string; testId?: string;
}) {
  const [custom, setCustom] = useState(value || "#000000");
  return (
    <Dropdown title={title} testId={testId} buttonClass="ribbon-btn ribbon-color-btn" label={
      <span className="d-inline-flex flex-column align-items-center">
        <i className={`bi bi-${icon}`} />
        <span className="color-bar" style={{ background: value || "transparent" }} />
      </span>}>
      {(close) => (
        <div className="p-2" style={{ width: 196 }}>
          <button className="btn btn-sm btn-light w-100 mb-2" onClick={() => { onClear(); close(); }}>{clearLabel}</button>
          <div className="color-grid">
            {PALETTE.map((c) => (
              <button key={c} className="color-swatch" style={{ background: c }} title={c} aria-label={c}
                onMouseDown={(e) => e.preventDefault()} onClick={() => { onPick(c); close(); }} />
            ))}
          </div>
          <div className="d-flex gap-1 mt-2 align-items-center">
            <input type="color" className="form-control form-control-color form-control-sm" value={custom}
              onChange={(e) => setCustom(e.target.value)} aria-label="Custom colour" />
            <button className="btn btn-sm btn-outline-primary flex-grow-1" onClick={() => { onPick(custom); close(); }}>Custom</button>
          </div>
        </div>
      )}
    </Dropdown>
  );
}
