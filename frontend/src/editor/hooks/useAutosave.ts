import type { Editor } from "@tiptap/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../api/client";
import { documentsApi } from "../../api/endpoints";
import type { Layout, SaveResult } from "../../api/types";

export type SaveStatus = "saved" | "unsaved" | "saving" | "failed";

interface Options {
  documentId: string;
  initialRevision: number;
  canEdit: boolean;
  /** Co-editing: everyone saves the same shared content, so saves skip the revision check. */
  collaborative?: boolean;
  intervalSeconds: number;
  getLayout: () => Layout;
  onConflict: (message: string) => void;
  onSaved?: (result: SaveResult, manual: boolean) => void;
}

/**
 * Autosave with optimistic locking.
 * Saves after the configured interval of inactivity-independent time when there are
 * unsaved changes, on Ctrl+S, and before the page is hidden.
 */
export function useAutosave(editor: Editor | null, opts: Options) {
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const [error, setError] = useState<string>("");
  const revision = useRef(opts.initialRevision);
  const dirty = useRef(false);
  const saving = useRef<Promise<boolean> | null>(null);
  const optsRef = useRef(opts);
  optsRef.current = opts;

  useEffect(() => {
    revision.current = opts.initialRevision;
  }, [opts.initialRevision]);

  const markDirty = useCallback(() => {
    dirty.current = true;
    setStatus((s) => (s === "saving" ? s : "unsaved"));
  }, []);

  const save = useCallback(async (manual = false, force = false): Promise<boolean> => {
    if (!editor || editor.isDestroyed || !optsRef.current.canEdit) return false;
    if (saving.current) {
      await saving.current;
      if (!dirty.current && !manual) return true;
    }
    if (!dirty.current && !manual) return true;
    const html = editor.getHTML();
    dirty.current = false;
    setStatus("saving");
    const run = (async () => {
      try {
        const result = await documentsApi.save(optsRef.current.documentId, {
          html, layout: optsRef.current.getLayout(), base_revision: force || optsRef.current.collaborative ? null : revision.current,
          manual, force: force || Boolean(optsRef.current.collaborative),
        });
        revision.current = result.revision;
        setLastSaved(new Date(result.modified_at));
        setError("");
        setStatus(dirty.current ? "unsaved" : "saved");
        optsRef.current.onSaved?.(result, manual);
        return true;
      } catch (err) {
        dirty.current = true;
        const status = (err as { response?: { status?: number } }).response?.status;
        if (status === 409) {
          setStatus("failed");
          setError("Conflict");
          optsRef.current.onConflict(errorMessage(err));
        } else {
          setStatus("failed");
          setError(errorMessage(err, "Save failed"));
        }
        return false;
      } finally {
        saving.current = null;
      }
    })();
    saving.current = run;
    return run;
  }, [editor]);

  useEffect(() => {
    if (!editor) return;
    const onUpdate = ({ transaction }: { transaction: import("@tiptap/pm/state").Transaction }) => {
      if (transaction.docChanged && !transaction.getMeta("preventAutosave")) markDirty();
    };
    editor.on("update", onUpdate);
    return () => {
      editor.off("update", onUpdate);
    };
  }, [editor, markDirty]);

  useEffect(() => {
    if (opts.intervalSeconds === 0) return; // autosave disabled by the user
    const seconds = Math.max(5, opts.intervalSeconds || 30);
    const id = setInterval(() => {
      if (dirty.current && !saving.current) void save(false);
    }, seconds * 1000);
    return () => clearInterval(id);
  }, [opts.intervalSeconds, save]);

  useEffect(() => {
    const beforeUnload = (e: BeforeUnloadEvent) => {
      if (dirty.current) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    const onHide = () => {
      if (document.visibilityState === "hidden" && dirty.current) void save(false);
    };
    window.addEventListener("beforeunload", beforeUnload);
    document.addEventListener("visibilitychange", onHide);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      document.removeEventListener("visibilitychange", onHide);
    };
  }, [save]);

  return { status, lastSaved, error, save, markDirty, isDirty: () => dirty.current, setRevision: (r: number) => { revision.current = r; } };
}
