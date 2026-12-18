/**
 * Microphone -> server speech recogniser (offline). Audio is captured with an AudioWorklet, converted to
 * 16 kHz mono PCM and streamed over /ws/speech/; the server answers with partial and final text.
 * Browsers' built-in SpeechRecognition is not used: in Chrome and Edge it sends audio to cloud services.
 */

export type DictationState = "idle" | "starting" | "listening" | "stopping";

export interface DictationEvents {
  onState: (state: DictationState) => void;
  onPartial: (text: string) => void;
  onFinal: (text: string) => void;
  onLevel: (level: number) => void;
  onError: (message: string) => void;
  onReady?: (info: { engine: string; streaming: boolean }) => void;
}

export class MicrophoneUnavailable extends Error {}

/** Why the microphone cannot be used on this page, or "" when it can. */
export function microphoneBlockedReason(): string {
  if (typeof window === "undefined") return "No browser window.";
  if (!window.isSecureContext) return "insecure";
  if (!navigator.mediaDevices?.getUserMedia) return "This browser cannot record from a microphone.";
  if (typeof AudioWorkletNode === "undefined") return "This browser is too old for dictation. Use a current Chrome, Edge or Firefox.";
  return "";
}

function socketUrl() {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws/speech/`;
}

function micError(err: unknown): string {
  const name = (err as { name?: string })?.name;
  if (name === "NotAllowedError" || name === "SecurityError") {
    return "Microphone access was blocked. Click the lock or microphone icon in the address bar, allow the microphone for this site, and try again.";
  }
  if (name === "NotFoundError" || name === "OverconstrainedError") return "No microphone was found. Plug one in and try again.";
  if (name === "NotReadableError") return "The microphone is in use by another application.";
  return "The microphone could not be started.";
}

export class DictationSession {
  private ws: WebSocket | null = null;
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private node: AudioWorkletNode | null = null;
  private state: DictationState = "idle";
  private stopTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(private events: DictationEvents) {}

  get current() { return this.state; }

  private setState(state: DictationState) {
    this.state = state;
    this.events.onState(state);
  }

  async start() {
    if (this.state !== "idle") return;
    const blocked = microphoneBlockedReason();
    if (blocked) throw new MicrophoneUnavailable(blocked);
    this.setState("starting");
    try {
      this.stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      this.cleanup();
      throw new MicrophoneUnavailable(micError(err));
    }
    if (this.current !== "starting") { this.cleanup(); return; } // stopped while the permission prompt was open
    try {
      await this.openSocket();
      this.context = new AudioContext();
      await this.context.audioWorklet.addModule("/pcm-worklet.js");
      const source = this.context.createMediaStreamSource(this.stream);
      this.node = new AudioWorkletNode(this.context, "pcm-worklet");
      this.node.port.onmessage = (e: MessageEvent<{ pcm: ArrayBuffer; level: number }>) => {
        this.events.onLevel(e.data.level);
        if (this.state === "listening" && this.ws?.readyState === WebSocket.OPEN) this.ws.send(e.data.pcm);
      };
      source.connect(this.node);
      // AudioWorklet needs to be pulled by the graph; a muted gain keeps it running without echo.
      const mute = this.context.createGain();
      mute.gain.value = 0;
      this.node.connect(mute).connect(this.context.destination);
      if (this.context.state === "suspended") await this.context.resume();
      if (this.current === "starting") this.setState("listening");
    } catch (err) {
      this.cleanup();
      throw err instanceof Error ? err : new Error("Dictation could not start.");
    }
  }

  private openSocket(): Promise<void> {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(socketUrl());
      ws.binaryType = "arraybuffer";
      this.ws = ws;
      let ready = false;
      const fail = (message: string) => { if (!ready) { ready = true; reject(new Error(message)); } };
      const timer = setTimeout(() => fail("The speech service did not answer. Check that the server is running."), 15000);
      ws.onopen = () => ws.send(JSON.stringify({ type: "start" }));
      ws.onerror = () => fail("Could not connect to the speech service.");
      ws.onclose = (e) => {
        clearTimeout(timer);
        if (!ready) fail(e.code === 4401 ? "Your session has expired. Sign in again." : "Could not connect to the speech service.");
        else if (this.state === "listening") { this.events.onError("The connection to the speech service was lost."); this.cleanup(); }
        else if (this.state === "stopping") this.cleanup();
      };
      ws.onmessage = (e) => {
        let msg: { type: string; text?: string; error?: string; code?: string; engine?: string; streaming?: boolean };
        try { msg = JSON.parse(String(e.data)); } catch { return; }
        if (msg.type === "ready") {
          clearTimeout(timer);
          ready = true;
          this.events.onReady?.({ engine: msg.engine || "", streaming: Boolean(msg.streaming) });
          resolve();
        } else if (msg.type === "partial") this.events.onPartial(msg.text || "");
        else if (msg.type === "final") { this.events.onPartial(""); if (msg.text) this.events.onFinal(msg.text); }
        else if (msg.type === "stopped") this.cleanup();
        else if (msg.type === "error") {
          clearTimeout(timer);
          if (!ready) fail(msg.error || "Speech recognition is not available.");
          else { this.events.onError(msg.error || "Speech recognition failed."); if (msg.code === "time_limit") this.cleanup(); }
        }
      };
    });
  }

  /** Stop recording; text still being recognised is delivered before the session closes. */
  stop() {
    if (this.state === "idle" || this.state === "stopping") return;
    if (this.state === "starting") { this.cleanup(); return; }
    this.setState("stopping");
    this.releaseAudio();
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "stop" }));
      this.stopTimer = setTimeout(() => this.cleanup(), 8000);
    } else {
      this.cleanup();
    }
  }

  private releaseAudio() {
    this.node?.port.close();
    this.node?.disconnect();
    this.node = null;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    void this.context?.close().catch(() => undefined);
    this.context = null;
    this.events.onLevel(0);
  }

  private cleanup() {
    if (this.stopTimer) clearTimeout(this.stopTimer);
    this.stopTimer = null;
    this.releaseAudio();
    const ws = this.ws;
    this.ws = null;
    if (ws && ws.readyState <= WebSocket.OPEN) ws.close();
    this.events.onPartial("");
    if (this.state !== "idle") this.setState("idle");
  }
}
