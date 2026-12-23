/**
 * Which device is recording the room (#1728, D407).
 *
 * The server knows that a recording is open and whether audio is still
 * arriving (`live`), not from where. This browser keeps a mark of the part it
 * is recording, so a page can tell its own stopped recording from one that is
 * running somewhere else. The mark is a convenience: with storage blocked,
 * every recording this page didn't start looks like another device's.
 */

const KEY = "qb:room-recorder";

/** The recorder marks every 5 seconds; a mark older than this was left by a page that went. */
const FRESH_MS = 20_000;

/** Say this browser records part *seq*; `live` false once it has let go of it. */
export function writeMark(sessionId, seq, live) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ sessionId, seq, at: live ? Date.now() : 0 }));
  } catch {
    /* no storage: see above */
  }
}

function readMark() {
  try {
    return JSON.parse(localStorage.getItem(KEY)) ?? {};
  } catch {
    return {};
  }
}

/**
 * Who has this session's last microphone part, when this page doesn't:
 * `"tab"`, another tab of this browser, recording now; `"here"`, this browser,
 * and it stopped; `"device"`, another device, recording now; null, some other
 * device, and nothing is arriving from it.
 */
export function holderOf(sessionId, room) {
  const last = room?.parts?.at(-1);
  if (last?.kind !== "mic") return null;
  const open = room.open_seq === last.seq;
  const mark = readMark();
  if (mark.sessionId === sessionId && mark.seq === last.seq) {
    return open && Date.now() - mark.at < FRESH_MS ? "tab" : "here";
  }
  return open && room.live ? "device" : null;
}

/** It is being recorded somewhere else now, so taking it over stops that. */
export const isElsewhere = (holder) => holder === "tab" || holder === "device";
