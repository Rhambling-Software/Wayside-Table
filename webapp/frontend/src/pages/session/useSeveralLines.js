/**
 * The lines of a voice named "More than one person" (#1541; lane 3
 * `severalLines`). The transcript's text has no segment numbers, so the lines
 * are found by their time: `GET …/transcript-segments?voice=N` gives each line
 * of that voice with its `seq`, and a transcript line at the same second is
 * the one it names. Each is then named with `PATCH …/transcript-segments/{seq}`.
 */

import { useCallback, useEffect, useState } from "react";
import { fetchVoiceSegments, fetchVoices, nameSegment } from "../../api/roomRecording.js";
import { stampSeconds } from "./review.js";

const EMPTY = new Map();

export function useSeveralLines(session, { on = true, onNamed } = {}) {
  const [read, setBySecond] = useState(new Map());
  const [problem, setProblem] = useState(null);
  const id = session.id;
  const applies = on && session.recording_source === "room" && Boolean((session.transcript ?? "").trim());

  useEffect(() => {
    if (!applies) return undefined;
    let gone = false;
    (async () => {
      try {
        const { voices = [] } = await fetchVoices(id);
        const several = voices.filter((v) => v.assignment === "several");
        const map = new Map();
        for (const v of several) {
          const { segments = [] } = await fetchVoiceSegments(id, v.number);
          for (const s of segments) map.set(Math.floor(s.start), { ...s, voice: v.number });
        }
        if (!gone) setBySecond(map);
      } catch {
        // The transcript reads fine without the pickers.
        if (!gone) setBySecond(new Map());
      }
    })();
    return () => {
      gone = true;
    };
  }, [id, applies, session.voices_named_at]);

  const bySecond = applies ? read : EMPTY;

  /** The segment a transcript line is, or null. */
  const segmentFor = useCallback((line) => {
    const s = stampSeconds(line?.t);
    return s == null ? null : (bySecond.get(s) ?? null);
  }, [bySecond]);

  const name = useCallback(
    async (seg, { assignment, user_id }) => {
      setProblem(null);
      try {
        await nameSegment(id, seg.seq, { assignment, user_id });
        setBySecond((m) => {
          const next = new Map(m);
          next.set(Math.floor(seg.start), { ...seg, assignment, user_id });
          return next;
        });
        await onNamed?.();
      } catch (e) {
        setProblem(e?.message || "Try again.");
      }
    },
    [id, onNamed],
  );

  return { several: bySecond.size > 0, segmentFor, name, problem };
}
