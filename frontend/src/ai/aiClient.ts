import { aiApi } from "../api/endpoints";
import type { AIIssue, AssistOperation, AssistResult, Prediction, ProofreadResult } from "../api/types";

/**
 * Real-time AI transport.
 *
 * Uses a single WebSocket (Django Channels) when available and falls back to
 * REST otherwise. Requests are grouped in "channels": a newer request on the
 * same channel cancels the previous one (client side and server side), so the
 * editor never applies stale suggestions and the server stops wasted work.
 */

export class CancelledError extends Error {
  constructor() {
    super("cancelled");
    this.name = "CancelledError";
  }
}

export class AIRequestError extends Error {
  code: string;
  constructor(message: string, code = "ai_error") {
    super(message);
    this.code = code;
  }
}

interface Pending {
  resolve: (data: unknown) => void;
  reject: (error: unknown) => void;
  channel: string;
  timer: ReturnType<typeof setTimeout>;
  abort?: AbortController;
  /** Sends the same request over REST; used when the socket drops while the request is in flight. */
  rest: (signal: AbortSignal) => Promise<unknown>;
  /** Receives streamed partial results (assistant answers as the model writes them). */
  onPartial?: (data: unknown) => void;
}

type BusyListener = (busy: number) => void;
type StatusListener = (status: "connected" | "connecting" | "offline") => void;

let counter = 0;

export class AIClient {
  private ws: WebSocket | null = null;
  private pending = new Map<string, Pending>();
  private channels = new Map<string, string>(); // channel -> request id
  private busyListeners = new Set<BusyListener>();
  private statusListeners = new Set<StatusListener>();
  private reconnectDelay = 1000;
  private closed = false;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  status: "connected" | "connecting" | "offline" = "offline";

  constructor(private url = defaultSocketUrl()) {}

  connect() {
    this.closed = false;
    if (typeof WebSocket === "undefined") return;
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) return;
    this.setStatus("connecting");
    try {
      this.ws = new WebSocket(this.url);
    } catch {
      this.scheduleReconnect();
      return;
    }
    this.ws.onopen = () => {
      this.reconnectDelay = 1000;
      this.setStatus("connected");
    };
    this.ws.onmessage = (event) => this.handleMessage(event.data);
    this.ws.onclose = () => {
      this.setStatus("offline");
      // Requests in flight over the socket are sent again over REST, so a dropped connection (server
      // restart, proxy timeout) does not surface as an error. Their overall timeout keeps running.
      for (const [id, p] of this.pending) {
        if (!p.abort) this.sendRest(id, p);
      }
      this.scheduleReconnect();
    };
    this.ws.onerror = () => this.ws?.close();
  }

  disconnect() {
    this.closed = true;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.ws?.close();
    this.ws = null;
  }

  onBusy(listener: BusyListener) {
    this.busyListeners.add(listener);
    return () => { this.busyListeners.delete(listener); };
  }

  onStatus(listener: StatusListener) {
    this.statusListeners.add(listener);
    listener(this.status);
    return () => { this.statusListeners.delete(listener); };
  }

  private setStatus(status: AIClient["status"]) {
    this.status = status;
    this.statusListeners.forEach((l) => l(status));
  }

  private scheduleReconnect() {
    if (this.closed) return;
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = setTimeout(() => this.connect(), this.reconnectDelay);
    this.reconnectDelay = Math.min(this.reconnectDelay * 2, 30_000);
  }

  private emitBusy() {
    const n = this.pending.size;
    this.busyListeners.forEach((l) => l(n));
  }

  private handleMessage(raw: string) {
    let msg: { id?: string; ok?: boolean; data?: unknown; error?: string; code?: string; partial?: boolean };
    try {
      msg = JSON.parse(raw);
    } catch {
      return;
    }
    if (!msg.id) return;
    const p = this.pending.get(msg.id);
    if (!p) return; // cancelled or stale
    if (msg.partial) {
      p.onPartial?.(msg.data);
      return;
    }
    clearTimeout(p.timer);
    this.pending.delete(msg.id);
    if (this.channels.get(p.channel) === msg.id) this.channels.delete(p.channel);
    if (msg.ok) p.resolve(msg.data);
    else p.reject(new AIRequestError(msg.error || "AI request failed", msg.code));
    this.emitBusy();
  }

  /** Cancel the in-flight request on a channel (e.g. when the user keeps typing). */
  cancel(channel: string) {
    const id = this.channels.get(channel);
    if (!id) return;
    const p = this.pending.get(id);
    if (p) {
      clearTimeout(p.timer);
      p.abort?.abort();
      p.reject(new CancelledError());
      this.pending.delete(id);
    }
    this.channels.delete(channel);
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "cancel", payload: { channel } }));
    }
    this.emitBusy();
  }

  private request<T>(type: "analyze" | "proofread" | "predict" | "assist", payload: Record<string, unknown>, channel: string,
                     timeoutMs: number, rest: (signal: AbortSignal) => Promise<T>, onPartial?: (data: unknown) => void): Promise<T> {
    this.cancel(channel);
    const id = `r${++counter}`;
    const useSocket = this.ws !== null && this.ws.readyState === WebSocket.OPEN;
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        const p = this.pending.get(id);
        if (p) {
          p.abort?.abort();
          this.pending.delete(id);
          if (this.channels.get(channel) === id) this.channels.delete(channel);
          this.emitBusy();
          reject(new AIRequestError("The AI service did not respond in time.", "timeout"));
        }
      }, timeoutMs);
      const entry: Pending = { resolve: resolve as (d: unknown) => void, reject, channel, timer, rest, onPartial };
      this.pending.set(id, entry);
      this.channels.set(channel, id);
      this.emitBusy();
      if (useSocket) {
        this.ws!.send(JSON.stringify({ id, type, payload: { ...payload, channel } }));
      } else {
        this.sendRest(id, entry);
      }
    });
  }

  private sendRest(id: string, entry: Pending) {
    const abort = new AbortController();
    entry.abort = abort;
    const finish = () => {
      clearTimeout(entry.timer);
      this.pending.delete(id);
      if (this.channels.get(entry.channel) === id) this.channels.delete(entry.channel);
      this.emitBusy();
    };
    entry.rest(abort.signal)
      .then((data) => {
        if (this.pending.get(id) !== entry) return;
        finish();
        entry.resolve(data);
      })
      .catch((err) => {
        if (this.pending.get(id) !== entry) return;
        finish();
        const data = err?.response?.data;
        entry.reject(new AIRequestError(data?.detail || err?.message || "AI request failed", data?.code || "ai_error"));
      });
  }

  analyze(blocks: { id: string; text: string; kind: string; complete: boolean }[], context: string, documentId?: string) {
    return this.request<{ results: { id: string; issues: AIIssue[] }[] }>(
      "analyze", { blocks, context, document_id: documentId }, "analyze", 60_000,
      (signal) => aiApi.analyze(blocks, context, documentId, signal),
    );
  }

  /** Local-LLM proofreading of whole blocks (slower second pass; results are cached per sentence on the server). */
  proofread(blocks: { id: string; text: string }[], documentId?: string) {
    return this.request<{ results: ProofreadResult[] }>(
      "proofread", { blocks, document_id: documentId }, "proofread", 300_000,
      (signal) => aiApi.proofread(blocks, documentId, signal),
    );
  }

  predict(before: string, after: string, context: string, documentId?: string) {
    return this.request<Prediction>(
      "predict", { before, after, context, document_id: documentId }, "predict", 30_000,
      (signal) => aiApi.predict({ before, after, context, document_id: documentId }, signal),
    );
  }

  /** Assistant operation. With ``onText``, the answer is streamed: it receives the text so far as the model writes. */
  assist(operation: AssistOperation, text: string, options: Record<string, string>, context: string, documentId?: string,
         onText?: (textSoFar: string) => void) {
    return this.request<AssistResult>(
      "assist", { operation, text, options, context, document_id: documentId, stream: Boolean(onText) }, "assist", 610_000,
      (signal) => aiApi.assist({ operation, text, options, context, document_id: documentId }, signal),
      onText ? (data) => onText(String((data as { text?: string })?.text ?? "")) : undefined,
    );
  }

}

function defaultSocketUrl() {
  if (typeof window === "undefined") return "";
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/ai/`;
}

export const aiClient = new AIClient();
