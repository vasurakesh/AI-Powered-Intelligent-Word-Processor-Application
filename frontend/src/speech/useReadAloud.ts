import type { Editor } from "@tiptap/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { readAloudKey, type ReadAloudRanges } from "../editor/extensions/ReadAloudHighlight";
import { collectChunks, offlineVoices, preferredVoice, Reader, type SpeechChunk } from "./readAloud";

const VOICE_KEY = "wp-read-voice";
const RATE_KEY = "wp-read-rate";

export interface ReadAloudApi {
  supported: boolean;
  active: boolean;
  paused: boolean;
  voices: SpeechSynthesisVoice[];
  voiceUri: string;
  rate: number;
  error: string;
  position: { index: number; total: number };
  toggle: () => void;
  pause: () => void;
  resume: () => void;
  next: () => void;
  previous: () => void;
  stop: () => void;
  setVoice: (uri: string) => void;
  setRate: (rate: number) => void;
  clearError: () => void;
}

function stored(key: string): string | null {
  try { return localStorage.getItem(key); } catch { return null; }
}

export function useReadAloud(editor: Editor | null): ReadAloudApi {
  const supported = typeof window !== "undefined" && "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>(() => (supported ? offlineVoices() : []));
  const [voiceUri, setVoiceUri] = useState(() => stored(VOICE_KEY) || "");
  const [rate, setRateState] = useState(() => Number(stored(RATE_KEY)) || 1);
  const [active, setActive] = useState(false);
  const [paused, setPaused] = useState(false);
  const [error, setError] = useState("");
  const [position, setPosition] = useState({ index: 0, total: 0 });
  const readerRef = useRef<Reader | null>(null);

  useEffect(() => {
    if (!supported) return;
    const update = () => setVoices(offlineVoices());
    update();
    speechSynthesis.addEventListener("voiceschanged", update);
    return () => speechSynthesis.removeEventListener("voiceschanged", update);
  }, [supported]);

  const highlight = useCallback((ranges: ReadAloudRanges) => {
    if (!editor || editor.isDestroyed) return;
    editor.view.dispatch(editor.state.tr.setMeta(readAloudKey, ranges).setMeta("addToHistory", false));
  }, [editor]);

  const scrollToMark = useCallback(() => {
    requestAnimationFrame(() => {
      const el = editor?.view.dom.querySelector(".wp-read-word") || editor?.view.dom.querySelector(".wp-read-sentence");
      el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  }, [editor]);

  const stop = useCallback(() => {
    readerRef.current?.stop();
    readerRef.current = null;
    setActive(false);
    setPaused(false);
    highlight({ sentence: null, word: null });
  }, [highlight]);

  const start = useCallback(() => {
    if (!editor || !supported) return;
    setError("");
    const available = offlineVoices();
    setVoices(available);
    if (!available.length) {
      setError("No offline voices are installed on this computer. Windows and macOS include them; on Linux install espeak-ng and speech-dispatcher.");
      return;
    }
    const { from, to, empty } = editor.state.selection;
    const doc = editor.state.doc;
    // Selected text, else from the cursor to the end (from the top when the cursor is at the very end)
    let chunks: SpeechChunk[] = empty ? collectChunks(doc, from) : collectChunks(doc, from, to);
    if (!chunks.length && empty) chunks = collectChunks(doc);
    if (!chunks.length) { setError("There is no text to read."); return; }
    readerRef.current?.stop();
    const reader = new Reader(chunks, {
      onChunk: (index, chunk) => {
        setPosition({ index, total: chunks.length });
        const sentence = { from: chunk.positions[0], to: chunk.positions[chunk.positions.length - 1] + 1 };
        highlight({ sentence, word: null });
        scrollToMark();
      },
      onWord: (chunk, charIndex, length) => {
        const startPos = chunk.positions[charIndex];
        const endPos = chunk.positions[Math.min(charIndex + Math.max(length, 1), chunk.positions.length) - 1];
        if (startPos === undefined || endPos === undefined) return;
        highlight({
          sentence: { from: chunk.positions[0], to: chunk.positions[chunk.positions.length - 1] + 1 },
          word: { from: startPos, to: endPos + 1 },
        });
        scrollToMark();
      },
      onEnd: () => { readerRef.current = null; setActive(false); setPaused(false); highlight({ sentence: null, word: null }); },
      onError: (message) => { setError(message); stop(); },
    }, preferredVoice(available, voiceUri || null), rate);
    readerRef.current = reader;
    setActive(true);
    setPaused(false);
    reader.play(0);
  }, [editor, supported, voiceUri, rate, highlight, scrollToMark, stop]);

  const toggle = useCallback(() => { if (readerRef.current?.active) stop(); else start(); }, [start, stop]);
  const pause = useCallback(() => { readerRef.current?.pause(); setPaused(true); }, []);
  const resume = useCallback(() => { readerRef.current?.resume(); setPaused(false); }, []);
  const next = useCallback(() => { readerRef.current?.next(); setPaused(false); }, []);
  const previous = useCallback(() => { readerRef.current?.previous(); setPaused(false); }, []);

  const setVoice = useCallback((uri: string) => {
    setVoiceUri(uri);
    try { localStorage.setItem(VOICE_KEY, uri); } catch { /* private mode */ }
    readerRef.current?.setVoice(voices.find((v) => v.voiceURI === uri) || null);
  }, [voices]);

  const setRate = useCallback((value: number) => {
    setRateState(value);
    try { localStorage.setItem(RATE_KEY, String(value)); } catch { /* private mode */ }
    readerRef.current?.setRate(value);
  }, []);

  useEffect(() => () => { readerRef.current?.stop(); }, []);

  const current = preferredVoice(voices, voiceUri || null);
  return {
    supported, active, paused, voices, voiceUri: current?.voiceURI || "", rate, error, position,
    toggle, pause, resume, next, previous, stop, setVoice, setRate, clearError: () => setError(""),
  };
}
