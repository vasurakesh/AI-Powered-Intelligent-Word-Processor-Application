import { describe, expect, it, vi } from "vitest";
import { AIClient } from "../ai/aiClient";

class FakeSocket {
  static OPEN = 1;
  static CONNECTING = 0;
  static last: FakeSocket;
  readyState = 1;
  sent: string[] = [];
  onopen?: () => void;
  onclose?: () => void;
  onmessage?: (e: { data: string }) => void;
  onerror?: () => void;
  constructor() { FakeSocket.last = this; setTimeout(() => this.onopen?.(), 0); }
  send(data: string) { this.sent.push(data); }
  close() { this.readyState = 3; this.onclose?.(); }
}

describe("AIClient", () => {
  it("re-sends an in-flight request over REST when the socket drops", async () => {
    vi.stubGlobal("WebSocket", FakeSocket);
    const client = new AIClient("ws://test/ws/ai/");
    client.connect();
    await new Promise((r) => setTimeout(r, 1));
    const rest = vi.fn().mockResolvedValue({ text: "Fixed by REST" });
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const promise = (client as any).request("assist", { text: "x" }, "assist", 5000, rest);
    expect(FakeSocket.last.sent).toHaveLength(1);
    expect(rest).not.toHaveBeenCalled();
    FakeSocket.last.close(); // server dropped the connection mid-request
    await expect(promise).resolves.toEqual({ text: "Fixed by REST" });
    expect(rest).toHaveBeenCalledTimes(1);
    client.disconnect();
    vi.unstubAllGlobals();
  });
});
