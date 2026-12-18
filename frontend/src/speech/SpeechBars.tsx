import { useState } from "react";
import type { SpeechStatus } from "../api/types";
import { COMMAND_HELP } from "./commands";
import type { DictationApi } from "./useDictation";
import type { ReadAloudApi } from "./useReadAloud";

function secureUrl(status: SpeechStatus | null): string {
  if (typeof window === "undefined") return "";
  const port = status?.https_port;
  const host = window.location.hostname;
  return `https://${host}${port && port !== "443" ? `:${port}` : ""}${window.location.pathname}`;
}

export function InsecureMicrophoneHelp({ status }: { status: SpeechStatus | null }) {
  const url = secureUrl(status);
  return (
    <div data-testid="dictation-insecure">
      <div className="fw-semibold mb-1">The microphone needs a secure (HTTPS) connection</div>
      <div className="small">
        Browsers only allow the microphone on HTTPS pages. Open this document at{" "}
        <a href={url} className="text-break">{url}</a>. The first time, the browser warns about the
        server's own certificate: choose <em>Advanced</em> and <em>Continue</em> (or ask your administrator to
        install the certificate), then sign in and press Dictate again.
      </div>
    </div>
  );
}

export function DictationBar({ dictation, status }: { dictation: DictationApi; status: SpeechStatus | null }) {
  const [help, setHelp] = useState(false);
  const { state, partial, level, error, lastHeard } = dictation;
  if (state === "idle" && !error) return null;
  const listening = state === "listening";
  return (
    <div className="speech-bar dictation-bar shadow" role="region" aria-label="Dictation" data-testid="dictation-bar">
      {error ? (
        <div className="d-flex align-items-start gap-2">
          <i className="bi bi-mic-mute-fill text-danger fs-5" />
          <div className="flex-grow-1">
            {error === "insecure" ? <InsecureMicrophoneHelp status={status} /> : <div className="small" data-testid="dictation-error">{error}</div>}
          </div>
          <button className="btn btn-sm btn-light" onClick={dictation.clearError} aria-label="Close"><i className="bi bi-x-lg" /></button>
        </div>
      ) : (
        <>
          <div className="d-flex align-items-center gap-2">
            <span className={`mic-dot ${listening ? "live" : ""}`} style={{ ["--level" as string]: Math.min(1, level * 2.5) }} aria-hidden>
              <i className="bi bi-mic-fill" />
            </span>
            <div className="flex-grow-1 min-w-0">
              <div className="small fw-semibold">
                {state === "starting" ? "Starting the microphone…" : state === "stopping" ? "Finishing…" : "Listening"}
                {listening && !dictation.streaming && <span className="fw-normal text-body-secondary"> · text appears after each pause</span>}
              </div>
              <div className="small text-truncate dictation-partial" data-testid="dictation-partial">
                {partial ? <em>{partial}</em>
                  : lastHeard ? <span className="text-body-secondary">Heard: {lastHeard}</span>
                  : <span className="text-body-secondary">Speak now. Say “comma”, “full stop” or “new paragraph” for punctuation.</span>}
              </div>
            </div>
            <button className="btn btn-sm btn-light" onClick={() => setHelp((h) => !h)} aria-expanded={help} title="Voice commands">
              <i className="bi bi-question-circle me-1" />Commands</button>
            <button className="btn btn-sm btn-danger" onClick={dictation.stop} disabled={state === "stopping"} data-testid="dictation-stop">
              <i className="bi bi-stop-fill me-1" />Stop</button>
          </div>
          {help && (
            <table className="table table-sm small mb-0 mt-2" data-testid="dictation-help">
              <tbody>
                {COMMAND_HELP.map((c) => (
                  <tr key={c.say}><td className="text-body-secondary">Say “{c.say}”</td><td>{c.does}</td></tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </div>
  );
}

const RATES = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];

export function ReadAloudBar({ reader }: { reader: ReadAloudApi }) {
  if (!reader.active && !reader.error) return null;
  return (
    <div className="speech-bar read-bar shadow" role="region" aria-label="Read aloud" data-testid="read-aloud-bar">
      {reader.error ? (
        <div className="d-flex align-items-start gap-2">
          <i className="bi bi-volume-mute-fill text-danger fs-5" />
          <div className="flex-grow-1 small" data-testid="read-aloud-error">{reader.error}</div>
          <button className="btn btn-sm btn-light" onClick={reader.clearError} aria-label="Close"><i className="bi bi-x-lg" /></button>
        </div>
      ) : (
        <div className="d-flex align-items-center gap-1 flex-wrap">
          <i className="bi bi-volume-up-fill text-primary fs-5 me-1" />
          <button className="btn btn-sm btn-light" onClick={reader.previous} title="Previous sentence" aria-label="Previous sentence"><i className="bi bi-skip-backward-fill" /></button>
          {reader.paused
            ? <button className="btn btn-sm btn-primary" onClick={reader.resume} title="Play" aria-label="Play" data-testid="read-play"><i className="bi bi-play-fill" /></button>
            : <button className="btn btn-sm btn-primary" onClick={reader.pause} title="Pause" aria-label="Pause" data-testid="read-pause"><i className="bi bi-pause-fill" /></button>}
          <button className="btn btn-sm btn-light" onClick={reader.next} title="Next sentence" aria-label="Next sentence"><i className="bi bi-skip-forward-fill" /></button>
          <button className="btn btn-sm btn-light" onClick={reader.stop} title="Stop" aria-label="Stop reading" data-testid="read-stop"><i className="bi bi-stop-fill" /></button>
          <span className="small text-body-secondary mx-2">Sentence {reader.position.index + 1} of {reader.position.total}</span>
          <select className="form-select form-select-sm w-auto" value={reader.rate} aria-label="Reading speed"
            onChange={(e) => reader.setRate(Number(e.target.value))}>
            {RATES.map((r) => <option key={r} value={r}>{r}×</option>)}
          </select>
          <select className="form-select form-select-sm w-auto read-voice" value={reader.voiceUri} aria-label="Voice"
            onChange={(e) => reader.setVoice(e.target.value)}>
            {reader.voices.map((v) => <option key={v.voiceURI} value={v.voiceURI}>{v.name} ({v.lang})</option>)}
          </select>
        </div>
      )}
    </div>
  );
}
