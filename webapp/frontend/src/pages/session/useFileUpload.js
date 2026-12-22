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
 * again, continues it.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  cancelRoomRecording,
  closeRoomPart,
  createRoomPart,
  fetchRoomRecording,
  finishRoomRecording,
  putRoomPart,
} from "../../api/roomRecording.js";
import { contentTypeOf, isAudioFile, serverBytes, wrongFile } from "./roomRecording.js";

const DEFAULT_CHUNK = 8 * 1024 * 1024;

export const FILE_INITIAL = {
  status: "idle", // idle | sending | paused | wrong | done
  name: null,
  size: 0,
  sent: 0,
  bytesPerSecond: 0,
  problem: null,
};

export function useFileUpload(sessionId, { onChanged, onSettled, endSession = false } = {}) {
  const [view, setView] = useState(FILE_INITIAL);
  const run = useRef(null);
  const handlers = useRef({});
  useEffect(() => {
    handlers.current = { onChanged, onSettled, endSession };
  });
  useEffect(
    () => () => {
      run.current?.abort?.abort();
    },
    [],
  );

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
          const slice = r.file.slice(r.sent, r.sent + r.chunkBytes);
          try {
            const part = await putRoomPart(sessionId, r.seq, slice, { offset: r.sent, signal: abort.signal });
            r.sent = part?.bytes_received ?? r.sent + slice.size;
          } catch (e) {
            const have = e?.status === 409 ? serverBytes(e) : null;
            if (have == null || have === r.sent) throw e;
            r.sent = have;
          }
          const seconds = (Date.now() - began) / 1000;
          setView((v) => ({
            ...v,
            sent: r.sent,
            bytesPerSecond: seconds > 0 ? (r.sent - from) / seconds : 0,
          }));
        }
        await closeRoomPart(sessionId, r.seq);
        await finishRoomRecording(sessionId, { endSession: Boolean(handlers.current.endSession) });
      } catch (e) {
        if (abort.signal.aborted) return;
        if (e?.status === 415) {
          setView({ ...FILE_INITIAL, status: "wrong", name: r.file.name, problem: { title: "Quest Board can’t use this file", text: e.message } });
          run.current = null;
          return;
        }
        // A lost connection, or anything else: the part is kept, and Resume upload goes on from the server's count.
        setView((v) => ({
          ...v,
          status: "paused",
          problem: e?.status == null || e.status >= 500 ? null : { title: "Quest Board couldn’t take the upload", text: e.message },
        }));
        return;
      }
      run.current = null;
      setView((v) => ({ ...v, status: "done", sent: r.file.size }));
      handlers.current.onChanged?.();
      handlers.current.onSettled?.();
    },
    [sessionId],
  );

  /** A file chosen: checked, a part made, sent. `existing` continues a half-sent part of the same file. */
  const choose = useCallback(
    async (file, existing = null) => {
      if (!file) return;
      if (!isAudioFile(file)) {
        setView({ ...FILE_INITIAL, status: "wrong", name: file.name, problem: wrongFile(file.name) });
        return;
      }
      setView({ ...FILE_INITIAL, status: "sending", name: file.name, size: file.size });
      let seq;
      let chunkBytes;
      let sent = 0;
      try {
        const room = await fetchRoomRecording(sessionId);
        chunkBytes = room.chunk_bytes || DEFAULT_CHUNK;
        if (existing && room.open_seq === existing.seq) {
          seq = existing.seq;
          sent = room.parts.find((p) => p.seq === seq)?.bytes_received ?? 0;
        } else {
          if (room.open_seq != null) await closeRoomPart(sessionId, room.open_seq);
          const part = await createRoomPart(sessionId, {
            kind: "file",
            content_type: contentTypeOf(file),
            filename: file.name,
            size: file.size,
          });
          seq = part.seq;
        }
      } catch (e) {
        const type = e?.status === 415;
        setView({
          ...FILE_INITIAL,
          status: type ? "wrong" : "idle",
          name: file.name,
          problem: type
            ? { title: "Quest Board can’t use this file", text: e.message }
            : { title: "Quest Board couldn’t start the upload", text: e?.message || "Try again." },
        });
        return;
      }
      const r = { file, seq, chunkBytes, sent };
      run.current = r;
      setView((v) => ({ ...v, sent }));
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
      setView((v) => ({ ...v, status: "paused" }));
      return;
    }
    await send(r);
  }, [sessionId, send]);

  const cancel = useCallback(async () => {
    run.current?.abort?.abort();
    try {
      await cancelRoomRecording(sessionId);
    } catch {
      /* nothing was kept, or it was already finished: the page re-reads */
    }
    run.current = null;
    setView({ ...FILE_INITIAL });
    handlers.current.onSettled?.();
  }, [sessionId]);

  const dismiss = useCallback(() => setView({ ...FILE_INITIAL }), []);

  return { ...view, choose, resume, cancel, dismiss, active: view.status === "sending" || view.status === "paused" };
}
