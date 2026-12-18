import { useEffect, useState } from "react";
import type { CollabSession, CollabUser } from "./collabSession";

type Status = "connected" | "connecting" | "disconnected";

/** Avatars of everyone in the document plus the live-connection state. */
export function CollabPresence({ session }: { session: CollabSession }) {
  const [people, setPeople] = useState<Array<CollabUser & { key: string; self: boolean }>>([]);
  const [status, setStatus] = useState<Status>(session.provider.wsconnected ? "connected" : "connecting");

  useEffect(() => {
    const { awareness } = session.provider;
    const refresh = () => {
      const seen = new Map<string, CollabUser & { key: string; self: boolean }>();
      awareness.getStates().forEach((state, clientId) => {
        const user = (state as { user?: CollabUser }).user;
        if (!user?.name) return;
        const self = clientId === awareness.clientID;
        const existing = seen.get(user.name);
        if (!existing || self) seen.set(user.name, { ...user, key: String(clientId), self: self || Boolean(existing?.self) });
      });
      setPeople(Array.from(seen.values()).sort((a, b) => Number(b.self) - Number(a.self) || a.name.localeCompare(b.name)));
    };
    const onStatus = ({ status: s }: { status: Status }) => setStatus(s);
    awareness.on("change", refresh);
    session.provider.on("status", onStatus);
    refresh();
    return () => {
      awareness.off("change", refresh);
      session.provider.off("status", onStatus);
    };
  }, [session]);

  const others = people.filter((p) => !p.self).length;
  const title = status === "connected"
    ? (others ? `Editing live with ${others} other ${others === 1 ? "person" : "people"}` : "Live co-editing: nobody else is here")
    : "Reconnecting… your edits are kept and sync when the connection returns";
  return (
    <div className="collab-presence d-flex align-items-center me-2" title={title} data-testid="collab-presence">
      <span className={`collab-dot ${status}`} aria-label={status === "connected" ? "Live" : "Reconnecting"} />
      {people.slice(0, 5).map((p) => (
        <span key={p.key} className="collab-avatar" style={{ background: p.color }} title={p.self ? `${p.name} (you)` : p.name}>
          {initials(p.name)}
        </span>
      ))}
      {people.length > 5 && <span className="collab-avatar collab-more">+{people.length - 5}</span>}
    </div>
  );
}

function initials(name: string) {
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}
