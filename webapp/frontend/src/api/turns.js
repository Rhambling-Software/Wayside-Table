import { request } from "./client.js";

// ── Turns (#1553, docs/design/turns-and-lines.md) ───────────────────────────────
//
// One fight at a time per session. `Fight` is `{active: true, source, round,
// current, entries: [{id, name, initiative, hidden, kind, character_id?}], updated_at}`, or
// `{active: false}` when none runs. For a player the server leaves hidden
// entries out. While `source` is "foundry" the write calls answer 409.

export const fetchTurns = (sessionId, signal) =>
  request(`/api/sessions/${sessionId}/turns`, { cache: false, signal });

/** Start a fight with the party's active characters. */
export const startFight = (sessionId) =>
  request(`/api/sessions/${sessionId}/turns`, { method: "POST", body: JSON.stringify({}) });

/**
 * Add, remove, rename, set initiative, hide or show, reorder. It replaces the
 * whole fight, so it carries the `updated_at` it was made from; 409 when the
 * fight has changed since (#1640).
 */
export const saveFight = (sessionId, { entries, round, current, expected_updated_at }) =>
  request(`/api/sessions/${sessionId}/turns`, {
    method: "PUT",
    body: JSON.stringify({ entries, round, current, expected_updated_at }),
  });

export const nextTurn = (sessionId) => request(`/api/sessions/${sessionId}/turns/next`, { method: "POST" });

export const endFight = (sessionId) => request(`/api/sessions/${sessionId}/turns`, { method: "DELETE" });

/** "Round 3 · Ossian Vale's turn" and "Next: Wren Halloway", for a fight as the server sent it. */
export function turnLines(fight) {
  if (!fight?.active) return null;
  const list = fight.entries ?? [];
  const at = list.findIndex((e) => e.id === fight.current);
  const now = at >= 0 ? list[at] : null;
  const next = list.length > 1 && at >= 0 ? list[(at + 1) % list.length] : null;
  return {
    headline: now ? `Round ${fight.round} · ${now.name}’s turn` : `Round ${fight.round}`,
    next: next ? `Next: ${next.name}` : null,
  };
}
