/**
 * The lines of a voice named "More than one person" (#1541; lane 3
 * `severalLines`). The transcript's text has no segment numbers, so the lines
 * are found by their time and words: `GET …/transcript-segments?voice=N` gives
 * each line of that voice with its `seq`, and a transcript line at the same
 * second saying the same is the one it names. Two people often speak within a
 * second (#1733), so the time alone isn't enough; it is only where nobody else
 * has a line at that second, which finds a line whose words a GM has edited.
 * Each is then named with `PATCH …/transcript-segments/{seq}`.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchVoiceSegments, fetchVoices, nameSegment } from "../../api/roomRecording.js";
import { stampSeconds, transcriptLines } from "./review.js";

const EMPTY = [];
const words = (text) => String(text ?? "").trim().replace(/\s+/g, " ");

export function useSeveralLines(session, { on = true, onNamed } = {}) {
  const [read, setRead] = useState(EMPTY);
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
        const all = [];
        for (const v of several) {
          const { segments = [] } = await fetchVoiceSegments(id, v.number);
          for (const s of segments) all.push({ ...s, voice: v.number });
        }
        if (!gone) setRead(all);
      } catch {
        // The transcript reads fine without the pickers.
        if (!gone) setRead(EMPTY);
      }
    })();
    return () => {
      gone = true;
    };
  }, [id, applies, session.voices_named_at]);

  const segments = applies ? read : EMPTY;
  const linesAt = useMemo(() => {
    const n = new Map();
    for (const l of applies ? transcriptLines(session.transcript) : []) {
      const at = stampSeconds(l.t);
      if (at != null) n.set(at, (n.get(at) ?? 0) + 1);
    }
    return n;
  }, [applies, session.transcript]);

  /** The segment a transcript line is, or null. */
  const segmentFor = useCallback(
    (line) => {
      const at = stampSeconds(line?.t);
      if (at == null) return null;
      const then = segments.filter((s) => Math.floor(s.start) === at);
      const same = then.find((s) => words(s.text) === words(line.said));
      return same ?? (then.length === 1 && linesAt.get(at) === 1 ? then[0] : null);
    },
    [segments, linesAt],
  );

  const name = useCallback(
    async (seg, { assignment, user_id }) => {
      setProblem(null);
      try {
        await nameSegment(id, seg.seq, { assignment, user_id });
        setRead((all) => all.map((s) => (s.seq === seg.seq ? { ...s, assignment, user_id } : s)));
        await onNamed?.();
      } catch (e) {
        setProblem(e?.message || "Try again.");
      }
    },
    [id, onNamed],
  );

  return { several: segments.length > 0, segmentFor, name, problem };
}
