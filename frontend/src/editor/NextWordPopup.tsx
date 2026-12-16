import type { NextWord } from "../api/types";

/** IntelliSense-style list of next-word suggestions shown under the caret. */
export function NextWordPopup({ words, left, top, onPick }: { words: NextWord[]; left: number; top: number; onPick: (w: NextWord) => void }) {
  if (!words.length) return null;
  return (
    <div className="nextword-popup shadow-sm" style={{ left: Math.min(left, window.innerWidth - 220), top: top + 4 }} role="listbox"
      aria-label="Next word suggestions" data-testid="nextword-popup" onMouseDown={(e) => e.preventDefault()}>
      {words.map((w, i) => (
        <button key={w.word + i} className="nextword-item" role="option" aria-selected={i === 0} onClick={() => onPick(w)} title={`Alt+${i + 1}`}>
          <span className="nw-key">{i + 1}</span><span>{w.word}</span>
        </button>
      ))}
      <div className="nw-hint">Alt+number to insert · Esc to dismiss</div>
    </div>
  );
}
