/**
 * Whether this session is being recorded from a microphone right now (#1541):
 * the room recording has an open part of kind `mic` that is being fed. The GM's table
 * reads it so it never says "not recording" over a live microphone; everyone
 * else's bar is told by `/live` (#1757).
 * GM-only (the route is the GM's); read again every `ms`, and a failure is "no".
 */

import { useCallback, useState } from "react";
import { fetchRoomRecording } from "../../api/roomRecording.js";
import { usePoll } from "../../shell/usePoll.js";

/** An open microphone part in a `room-recording` reading, with audio still arriving (#1728: a phone that died isn't one). */
export const micIsOpen = (room) =>
  Boolean(room && room.open_seq != null && room.live !== false && (room.parts ?? []).some((p) => p.seq === room.open_seq && p.kind === "mic"));

export function useMicRecording(sessionId, on = true, ms = 15_000) {
  const [got, setGot] = useState({ id: null, open: false });
  const read = useCallback(() => {
    if (!sessionId) return;
    fetchRoomRecording(sessionId)
      .then((room) => setGot({ id: sessionId, open: micIsOpen(room) }))
      .catch(() => setGot({ id: sessionId, open: false }));
  }, [sessionId]);
  usePoll(read, ms, { on: on && Boolean(sessionId) });
  return got.id === sessionId && got.open;
}
