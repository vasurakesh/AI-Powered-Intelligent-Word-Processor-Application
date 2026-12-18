import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import { WebsocketProvider } from "y-websocket";
import * as Y from "yjs";

/**
 * Real-time co-editing session for one document.
 *
 * Wraps a Yjs document and a y-websocket provider talking to /ws/collab/<id>/.
 * The server adds a small control channel (message type 100) on top of the
 * standard protocol to decide who loads the saved document into an empty room.
 */

export const CONTROL = 100;
export const SEED_REQUEST = 101;

export type Control =
  | { t: "hello"; readonly: boolean }
  | { t: "seed" } | { t: "wait" } | { t: "ready" } | { t: "empty" }
  | { t: "reset"; by: string };

export interface CollabUser { name: string; color: string; }

export type JoinResult = "seed" | "joined" | "viewer-empty";

const COLORS = ["#d93f0b", "#0e8a16", "#1d76db", "#5319e7", "#b60205", "#fbca04", "#006b75", "#c5def5", "#e99695", "#8a3ffc"];

export function userColor(id: number | string): string {
  const s = String(id);
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return COLORS[h % COLORS.length];
}

export function collabUrl(): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/collab`;
}

export class CollabSession {
  readonly doc = new Y.Doc();
  readonly provider: WebsocketProvider;
  readonly fragment: Y.XmlFragment;
  readonly meta: Y.Map<unknown>;
  readonly = false;
  private listeners = new Set<(c: Control) => void>();
  private closeListeners = new Set<(code: number) => void>();

  constructor(readonly documentId: string, user: CollabUser, url = collabUrl()) {
    this.fragment = this.doc.getXmlFragment("default");
    this.meta = this.doc.getMap("meta");
    this.provider = new WebsocketProvider(url, `${documentId}/`, this.doc, { disableBc: true, maxBackoffTime: 5000 });
    this.provider.awareness.setLocalStateField("user", user);
    this.provider.messageHandlers[CONTROL] = (_encoder, decoder) => {
      let control: Control;
      try { control = JSON.parse(decoding.readVarString(decoder)); } catch { return; }
      if (control.t === "hello") this.readonly = control.readonly;
      this.listeners.forEach((fn) => fn(control));
    };
    this.provider.on("connection-close", (event) => {
      const code = event?.code ?? 0;
      this.closeListeners.forEach((fn) => fn(code));
    });
  }

  onControl(fn: (c: Control) => void) { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; }

  onClose(fn: (code: number) => void) { this.closeListeners.add(fn); return () => { this.closeListeners.delete(fn); }; }

  get isEmpty() { return this.fragment.length === 0; }

  requestSeed() {
    const ws = this.provider.ws;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    const encoder = encoding.createEncoder();
    encoding.writeVarUint(encoder, SEED_REQUEST);
    ws.send(encoding.toUint8Array(encoder));
  }

  /**
   * Connects and works out how this editor joins the room:
   *  - "seed": nobody is editing; load the saved HTML into the shared document.
   *  - "joined": the shared document has content (it may arrive a moment after this resolves).
   *  - "viewer-empty": a read-only viewer opened a document nobody is editing.
   * Rejects when the server cannot be reached in time or refuses the connection.
   */
  join(timeoutMs = 8000): Promise<JoinResult> {
    return new Promise((resolve, reject) => {
      let settled = false;
      let retry: ReturnType<typeof setTimeout> | undefined;
      const cleanup: Array<() => void> = [];
      const finish = (fn: () => void) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        clearTimeout(retry);
        cleanup.forEach((c) => c());
        fn();
      };
      const timer = setTimeout(() => finish(() => reject(new Error("Co-editing server did not answer in time."))), timeoutMs);
      const ask = () => {
        if (!this.isEmpty) { finish(() => resolve("joined")); return; }
        this.requestSeed();
      };
      const onSync = (synced: boolean) => { if (synced) ask(); };
      this.provider.on("sync", onSync);
      cleanup.push(() => this.provider.off("sync", onSync));
      const onUpdate = () => { if (!this.isEmpty) finish(() => resolve("joined")); };
      this.doc.on("update", onUpdate);
      cleanup.push(() => this.doc.off("update", onUpdate));
      cleanup.push(this.onControl((c) => {
        if (c.t === "seed") finish(() => resolve("seed"));
        else if (c.t === "empty") finish(() => resolve("viewer-empty"));
        else if (c.t === "ready") { if (!this.isEmpty) finish(() => resolve("joined")); }
        else if (c.t === "wait") retry = setTimeout(ask, 1000);
      }));
      let failures = 0;
      cleanup.push(this.onClose((code) => {
        if (code >= 4400 && code < 4500) finish(() => reject(new Error(`Co-editing connection refused (${code}).`)));
        // Never got through (server down, proxy without WebSocket support): stop waiting after a retry.
        else if (!this.provider.synced && ++failures >= 2) finish(() => reject(new Error("Co-editing server unreachable.")));
      }));
      if (this.provider.synced) ask();
    });
  }

  destroy() {
    this.listeners.clear();
    this.closeListeners.clear();
    this.provider.destroy();
    this.doc.destroy();
  }
}
