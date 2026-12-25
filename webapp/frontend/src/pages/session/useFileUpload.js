/**
 * Adding a recording you already have (#1541, D392; the drawing's `filePanel`).
 *
 * The file goes up in `chunk_bytes` slices, each at the offset the server
 * expects, so a dropped connection resumes rather than restarts: **Resume
 * upload** reads where the server is (`bytes_received`) and carries on from
 * there. The type is checked here before anything is sent, and by the server on
 * the first piece. When the last piece is in, the part is closed and the
 * recording finished. `endSession` marks the session played, as a stop does:
 * wanted for a confirmed or in-progress session (the file is the evening), not
 * for a session already played.
 *
 * `existing` is a part an earlier page left half-sent: the same file, chosen
 * again, continues it, and a different one is refused (#1727). Cancelling
 * removes this file's part only: a microphone recording of the same session is
 * another part, and stays.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  closeRoomPart,
  createRoomPart,
  deleteRoomPart,
  fetchRoomRecording,
  finishRoomRecording,
  putRoomPart,
} from "../../api/roomRecording.js";
import { holderOf, isElsewhere } from "./recordingMark.js";
import { contentTypeOf, isAudioFile, serverBytes, wrongFile } from "./roomRecording.js";

const DEFAULT_CHUNK = 8 * 1024 * 1024;

export const FILE_INITIAL = {
  status: "idle", // idle | sending | paused | wrong | done
  name: null,
  size: 0,
  sent: 0,
  bytesPerSecond: 0,
  problem: null,
  cancelling: false,
};

/** Not the file this part was started with. The size is unknown on a part made before it was kept. */
const isAnother = (file, part) =>
  (part.filename != null && part.filename !== file.name) ||
  (part.size != null ? part.size !== file.size : file.size < part.bytes_received);

const anotherFile = (part) => ({
  title: "That isn’t the file you started",
  text: `Choose ${part.filename ?? "the same file"} to continue, or cancel the upload and start again.`,
});

const beingRecorded = {
  title: "This session is being recorded",
  text: "Stop that recording first, then add the file.",
};

export function useFileUpload(sessionId, { onChanged, onSettled, endSession = false } = {}) {
  const [view, setView] = useState(FILE_INITIAL);
  // The upload in hand: `{file, seq, chunkBytes, sent, over, finishing, finishTried, abort}`. `over` is "cancelled"
  // or "left" (the page closed), and is looked at after every wait. `finishTried`: a finish went unanswered.
  const run = useRef(null);
  const handlers = useRef({});
  useEffect(() => {
    handlers.current = { onChanged, onSettled, endSession };
  });
  useEffect(
    () => () => {
      const r = run.current;
      if (!r) return;
      r.over = "left";
      r.abort?.abort();
    },
    [],
  );

  const done = useCallback((r) => {
    run.current = null;
    setView((v) => ({ ...v, status: "done", sent: r.file.size, problem: null, cancelling: false }));
    handlers.current.onChanged?.();
    handlers.current.onSettled?.();
  }, []);

  /** Send from the server's count to the end, then finish. */
  const send = useCallback(
    async (r) => {
      const abort = new AbortController();
      r.abort = abort;
      const began = Date.now();
      const from = r.sent;
      setView((v) => ({ ...v, status: "sending", problem: null }));
      try {
        while (r.sent < r.file.size) {
          if (r.over) return;
          const slice = r.file.slice(r.sent, r.sent + r.chunkBytes);
          try {
            const part = await putRoomPart(sessionId, r.seq, slice, { offset: r.sent, signal: abort.signal });
            r.sent = part?.bytes_received ?? r.sent + slice.size;
          } catch (e) {
            const have = e?.status === 409 ? serverBytes(e) : null;
            if (have == null || have === r.sent) throw e;
            r.sent = have;
          }
          if (r.over === "cancelled") return;
          const seconds = (Date.now() - began) / 1000;
          setView((v) => ({
            ...v,
            sent: r.sent,
            bytesPerSecond: seconds > 0 ? (r.sent - from) / seconds : 0,
          }));
        }
        // All of it is there, so leaving the page now doesn't stop it. Cancelling does.
        await closeRoomPart(sessionId, r.seq);
        if (r.over === "cancelled") return;
        r.finishing = true;
        try {
          await finishRoomRecording(sessionId, { endSession: Boolean(handlers.current.endSession) });
        } catch (e) {
          // An earlier finish got through and only its answer was lost.
          if (!(r.finishTried && e?.status === 409)) {
            r.finishTried ||= e?.status == null || e.status >= 500;
            throw e;
          }
        } finally {
          r.finishing = false;
        }
      } catch (e) {
        if (r.over || abort.signal.aborted) return;
        if (e?.status === 415) {
          setView({ ...FILE_INITIAL, status: "wrong", name: r.file.name, problem: { title: "Wayside Table can’t use this file", text: e.message } });
          run.current = null;
          return;
        }
        // A lost connection, or anything else: the part is kept, and Resume upload goes on from the server's count.
        setView((v) => ({
          ...v,
          status: "paused",
          problem: e?.status == null || e.status >= 500 ? null : { title: "Wayside Table couldn’t take the upload", text: e.message },
        }));
        return;
      }
      done(r);
    },
    [sessionId, done],
  );

  /** A file chosen: checked, a part made, sent. `existing` continues a half-sent part of the same file. */
  const choose = useCallback(
    async (file, existing = null) => {
      if (!file) return;
      if (!isAudioFile(file)) {
        setView({ ...FILE_INITIAL, status: "wrong", name: file.name, problem: wrongFile(file.name) });
        return;
      }
      const r = { file, seq: existing?.seq ?? null, chunkBytes: DEFAULT_CHUNK, sent: 0, over: null };
      run.current = r;
      setView({ ...FILE_INITIAL, status: "sending", name: file.name, size: file.size });
      try {
        const room = await fetchRoomRecording(sessionId);
        if (r.over) return;
        if (isElsewhere(holderOf(sessionId, room))) {
          // Adding the file would close, and so stop, a recording that is running somewhere else (#1728).
          run.current = null;
          setView({ ...FILE_INITIAL, problem: beingRecorded });
          handlers.current.onSettled?.();
          return;
        }
        r.chunkBytes = room.chunk_bytes || DEFAULT_CHUNK;
        // A half-sent file the page didn't know of counts as started too: closing it would join two files into one.
        const started =
          room.parts.find((p) => p.seq === existing?.seq) ??
          room.parts.find((p) => p.seq === room.open_seq && p.kind === "file");
        r.seq = started?.seq ?? null;
        const another = started != null && isAnother(file, started);
        if (another && started.bytes_received > 0) {
          run.current = null;
          setView({ ...FILE_INITIAL, problem: anotherFile(started) });
          handlers.current.onSettled?.();
          return;
        }
        const open = started != null && started.seq === room.open_seq;
        if (started && !another && (open || started.bytes_received === file.size)) {
          r.sent = started.bytes_received;
        } else {
          if (started) {
            // Nothing in it, or closed before all of it was sent (it takes no more): send this file from the start.
            await deleteRoomPart(sessionId, started.seq);
            r.seq = null;
          }
          if (r.over) return;
          if (room.open_seq != null && !open) await closeRoomPart(sessionId, room.open_seq);
          if (r.over) return;
          const part = await createRoomPart(sessionId, {
            kind: "file",
            content_type: contentTypeOf(file),
            filename: file.name,
            size: file.size,
          });
          r.seq = part.seq;
          if (r.over === "cancelled") {
            // Cancelled while the server was making it, when there was no part to name yet.
            await deleteRoomPart(sessionId, part.seq).catch(() => {});
            handlers.current.onSettled?.();
          }
          if (r.over) return;
        }
      } catch (e) {
        if (r.over) return;
        run.current = null;
        const type = e?.status === 415;
        setView({
          ...FILE_INITIAL,
          status: type ? "wrong" : "idle",
          name: file.name,
          problem: type
            ? { title: "Wayside Table can’t use this file", text: e.message }
            : { title: "Wayside Table couldn’t start the upload", text: e?.message || "Try again." },
        });
        return;
      }
      setView((v) => ({ ...v, sent: r.sent }));
      await send(r);
    },
    [sessionId, send],
  );

  /** Resume upload: ask the server where it is, then go on from there. */
  const resume = useCallback(async () => {
    const r = run.current;
    if (!r) return;
    try {
      const room = await fetchRoomRecording(sessionId);
      const part = room.parts.find((p) => p.seq === r.seq);
      if (part) r.sent = part.bytes_received;
    } catch {
      if (!r.over) setView((v) => ({ ...v, status: "paused" }));
      return;
    }
    if (r.over) return;
    await send(r);
  }, [sessionId, send]);

  /** Cancel upload: this file's part goes, and nothing else. `oldSeq` is a part an earlier page left. */
  const cancel = useCallback(
    async (oldSeq = null) => {
      const r = run.current;
      if (r?.finishing) return; // every byte is in and it is being handed over: too late to take back
      const seq = r ? r.seq : oldSeq;
      if (r) {
        r.over = "cancelled";
        r.abort?.abort();
      }
      if (seq != null) {
        setView((v) => ({ ...v, cancelling: true }));
        try {
          await deleteRoomPart(sessionId, seq);
        } catch (e) {
          if (e?.status === 409 && r?.finishTried) {
            done(r);
            return;
          }
          if (e?.status !== 404) {
            if (r) r.over = null;
            setView((v) => ({
              ...v,
              status: r ? "paused" : "idle",
              cancelling: false,
              problem: {
                title: "Wayside Table couldn’t cancel the upload",
                text:
                  e?.status == null || e.status >= 500
                    ? "What was sent is still saved. Check your connection, then cancel it again."
                    : e.message,
              },
            }));
            if (e?.status === 409) handlers.current.onChanged?.();
            return;
          }
        }
      }
      run.current = null;
      setView({ ...FILE_INITIAL });
      handlers.current.onSettled?.();
    },
    [sessionId, done],
  );

  const dismiss = useCallback(() => setView({ ...FILE_INITIAL }), []);

  return { ...view, choose, resume, cancel, dismiss, active: view.status === "sending" || view.status === "paused" };
}
