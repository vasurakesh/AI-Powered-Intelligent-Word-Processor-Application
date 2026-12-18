/**
 * Read aloud with the voices installed on the user's computer (Web Speech synthesis).
 * Only voices with localService = true are offered: network voices (e.g. "Google US English" in Chrome)
 * would send the document text to an online service and do not work on an offline network anyway.
 */
import type { Node as PMNode } from "@tiptap/pm/model";

export interface SpeechChunk {
  text: string;
  /** Document position of each character of `text`. */
  positions: number[];
}

/** Split the document (or the range from..to) into sentences with their document positions. */
export function collectChunks(doc: PMNode, from = 0, to = doc.content.size): SpeechChunk[] {
  const chunks: SpeechChunk[] = [];
  doc.nodesBetween(from, to, (node, pos) => {
    if (!node.isTextblock) return true;
    let text = "";
    const positions: number[] = [];
    node.forEach((child, offset) => {
      const start = pos + 1 + offset;
      if (child.isText) {
        const value = child.text || "";
        for (let i = 0; i < value.length; i += 1) {
          const p = start + i;
          if (p < from || p >= to) continue;
          text += value[i];
          positions.push(p);
        }
      } else if (start >= from && start < to) {
        text += " ";
        positions.push(start);
      }
    });
    const re = /[^.!?…]+(?:[.!?…]+["”’')\]]*|$)\s*/g;
    let m: RegExpExecArray | null;
    while ((m = re.exec(text))) {
      if (!m[0]) { re.lastIndex += 1; continue; }
      const lead = m[0].length - m[0].trimStart().length;
      const body = m[0].trim();
      if (/[\p{L}\p{N}]/u.test(body)) {
        const startIdx = m.index + lead;
        chunks.push({ text: body, positions: positions.slice(startIdx, startIdx + body.length) });
      }
    }
    return false;
  });
  return chunks;
}

export function offlineVoices(): SpeechSynthesisVoice[] {
  if (typeof speechSynthesis === "undefined") return [];
  return speechSynthesis.getVoices().filter((v) => v.localService);
}

export function preferredVoice(voices: SpeechSynthesisVoice[], uri: string | null, lang = "en-IN"): SpeechSynthesisVoice | null {
  return voices.find((v) => v.voiceURI === uri)
    || voices.find((v) => v.lang === lang)
    || voices.find((v) => v.lang.startsWith("en") && v.default)
    || voices.find((v) => v.lang.startsWith("en"))
    || voices[0]
    || null;
}

export interface ReaderEvents {
  onChunk: (index: number, chunk: SpeechChunk) => void;
  onWord: (chunk: SpeechChunk, charIndex: number, length: number) => void;
  onEnd: () => void;
  onError: (message: string) => void;
}

export class Reader {
  index = 0;
  paused = false;
  private stopped = true;
  private token = 0;

  constructor(private chunks: SpeechChunk[], private events: ReaderEvents,
              public voice: SpeechSynthesisVoice | null, public rate = 1) {}

  get length() { return this.chunks.length; }
  get active() { return !this.stopped; }

  play(index = this.index) {
    this.stopped = false;
    this.paused = false;
    this.speak(index);
  }

  private speak(index: number) {
    const token = ++this.token;
    speechSynthesis.cancel();
    if (index >= this.chunks.length) { this.stop(); this.events.onEnd(); return; }
    this.index = index;
    const chunk = this.chunks[index];
    this.events.onChunk(index, chunk);
    const u = new SpeechSynthesisUtterance(chunk.text);
    if (this.voice) { u.voice = this.voice; u.lang = this.voice.lang; }
    u.rate = this.rate;
    u.onboundary = (e) => {
      if (token !== this.token || e.name !== "word") return;
      const rest = chunk.text.slice(e.charIndex);
      const length = e.charLength || (/^[^\s]+/.exec(rest)?.[0].length ?? 0);
      this.events.onWord(chunk, e.charIndex, length);
    };
    u.onend = () => { if (token === this.token && !this.stopped && !this.paused) this.speak(index + 1); };
    u.onerror = (e) => {
      if (token !== this.token || e.error === "interrupted" || e.error === "canceled") return;
      this.stop();
      this.events.onError(e.error === "synthesis-unavailable" || e.error === "voice-unavailable"
        ? "The selected voice is not available on this computer." : "Read aloud stopped because of an error.");
    };
    speechSynthesis.speak(u);
  }

  /** Pause by cancelling the sentence and resuming from its start (speechSynthesis.pause is unreliable in Chrome). */
  pause() {
    if (this.stopped) return;
    this.paused = true;
    this.token += 1;
    speechSynthesis.cancel();
  }

  resume() {
    if (this.stopped) return;
    this.play(this.index);
  }

  next() { if (!this.stopped) this.play(Math.min(this.index + 1, this.chunks.length - 1)); }
  previous() { if (!this.stopped) this.play(Math.max(this.index - 1, 0)); }

  setRate(rate: number) {
    this.rate = rate;
    if (!this.stopped && !this.paused) this.play(this.index);
  }

  setVoice(voice: SpeechSynthesisVoice | null) {
    this.voice = voice;
    if (!this.stopped && !this.paused) this.play(this.index);
  }

  stop() {
    this.stopped = true;
    this.paused = false;
    this.token += 1;
    if (typeof speechSynthesis !== "undefined") speechSynthesis.cancel();
  }
}
