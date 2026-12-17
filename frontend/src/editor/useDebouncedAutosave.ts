import { useCallback, useEffect, useRef, useState } from "react";
import axios from "axios";

import type { ResumeData } from "../types/resume";

/** Quiet period after the last keystroke before an automatic save fires. */
export const AUTOSAVE_DELAY_MS = 800;

export type AutosaveStatus =
  | "idle"
  | "pending"
  | "saving"
  | "saved"
  | "error"
  | "conflict";

/** Persist `data`, guarded by the token of the version it was edited from. */
export type PersistResume = (
  data: ResumeData,
  baseUpdatedAt: string,
) => Promise<string>;

export interface DebouncedAutosave {
  status: AutosaveStatus;
  /** Queue the full document; every call restarts the debounce window. */
  enqueue: (data: ResumeData) => void;
  /** Adopt a freshly loaded document + token, cancelling pending work. */
  reset: (baseUpdatedAt: string) => void;
}

function isStaleConflict(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.status === 409;
}

/**
 * Debounced, serialized autosave.
 *
 * `persist` resolves with the server's new `updated_at`, which becomes the base
 * token for the next save. A **409** means the server copy moved on while this
 * tab was editing: autosaving stops (`conflict`) until `reset()` hands in a
 * freshly loaded document, so a stale tab can never clobber newer content.
 */
export function useDebouncedAutosave(
  persist: PersistResume,
  delayMs: number = AUTOSAVE_DELAY_MS,
): DebouncedAutosave {
  const [status, setStatus] = useState<AutosaveStatus>("idle");
  const statusRef = useRef<AutosaveStatus>("idle");
  const persistRef = useRef(persist);
  persistRef.current = persist;

  const baseRef = useRef<string | null>(null);
  const latestRef = useRef<ResumeData | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const inFlightRef = useRef(false);
  const rerunRef = useRef(false);
  const activeRef = useRef(true);
  // Bumped by `reset()`: a save that resolves after the document was reloaded
  // must not install its (now stale) token for the new document.
  const generationRef = useRef(0);
  const flushRef = useRef<() => void>(() => {});

  const update = useCallback((next: AutosaveStatus) => {
    statusRef.current = next;
    if (activeRef.current) {
      setStatus(next);
    }
  }, []);

  const cancelTimer = useCallback(() => {
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  // Read through a call so TypeScript does not keep a stale narrowing of the
  // ref from the guard below (a `update("conflict")` call cannot narrow it).
  function currentStatus(): AutosaveStatus {
    return statusRef.current;
  }

  async function flushNow(): Promise<void> {
    if (inFlightRef.current) {
      rerunRef.current = true;
      return;
    }
    if (currentStatus() === "conflict") {
      return;
    }
    const base = baseRef.current;
    const snapshot = latestRef.current;
    if (base === null || snapshot === null) {
      return;
    }

    latestRef.current = null;
    inFlightRef.current = true;
    const generation = generationRef.current;
    update("saving");
    try {
      const nextBase = await persistRef.current(snapshot, base);
      if (generation !== generationRef.current) {
        return;
      }
      baseRef.current = nextBase;
      // An edit may have landed while this save was in flight; it is still queued.
      update(latestRef.current === null ? "saved" : "pending");
    } catch (error) {
      if (generation !== generationRef.current) {
        return;
      }
      if (isStaleConflict(error)) {
        // Keep the stale base on purpose: the document must be reloaded before
        // another save may happen, otherwise this tab would overwrite an edit.
        update("conflict");
        return;
      }
      if (latestRef.current === null) {
        latestRef.current = snapshot;
      }
      update("error");
    } finally {
      inFlightRef.current = false;
      const rerun = rerunRef.current;
      rerunRef.current = false;
      if (
        generation === generationRef.current &&
        rerun &&
        currentStatus() !== "conflict" &&
        latestRef.current !== null
      ) {
        cancelTimer();
        timerRef.current = setTimeout(() => {
          timerRef.current = null;
          flushRef.current();
        }, delayMs);
      }
    }
  }

  flushRef.current = () => {
    void flushNow();
  };

  const enqueue = useCallback(
    (data: ResumeData) => {
      if (baseRef.current === null || statusRef.current === "conflict") {
        return;
      }
      latestRef.current = data;
      update("pending");
      cancelTimer();
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        flushRef.current();
      }, delayMs);
    },
    [cancelTimer, delayMs, update],
  );

  const reset = useCallback(
    (baseUpdatedAt: string) => {
      cancelTimer();
      latestRef.current = null;
      rerunRef.current = false;
      generationRef.current += 1;
      baseRef.current = baseUpdatedAt;
      update("idle");
    },
    [cancelTimer, update],
  );

  useEffect(() => {
    activeRef.current = true;
    return () => {
      activeRef.current = false;
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
      // Navigating away within the debounce window must not drop the last edits.
      if (latestRef.current !== null) {
        void flushNow();
      }
    };
    // `flushNow` only touches refs (plus `update`), so the first-render closure is safe.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { status, enqueue, reset };
}
