/**
 * Moving a cancelled session's notes into another session (CA-149, CA-194 to
 * CA-196; #811, #730) — the one way it is done, from the Sessions list's
 * "Merge notes" and the cancelled session's own page alike.
 *
 * What moves is the **table note** (D97): the one note of a session everyone
 * at the table reads and may edit, which is also why anyone may move it. It
 * **replaces** the target's table note, on purpose — both places say so before
 * it happens — so the save claims the version it is replacing, read just
 * before the write, rather than being refused for it. `source: "moved"` is how
 * the note's history says where it came from.
 */

import { fetchSessionNotes, saveSessionNote } from "../../api/sessions.js";

export async function moveTableNote(targetId, content) {
  const current = await fetchSessionNotes(targetId);
  return saveSessionNote(
    targetId,
    "table",
    content.trim(),
    current?.table?.updated_at ?? null,
    "moved",
  );
}
