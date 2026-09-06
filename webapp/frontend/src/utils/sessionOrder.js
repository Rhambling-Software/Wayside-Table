/**
 * sessionOrder — one answer to "which session comes next?" (#302).
 *
 * `GET /api/campaigns/{id}/sessions` returns sessions newest-first by
 * `created_at`, which is the right order for a history list and the wrong one
 * for a picker. A recurring series materialises its occurrences in date order,
 * so newest-created is the *furthest out* occurrence — and every picker that
 * seeded itself from `sessions[0]` was therefore defaulting the GM to the
 * session they will prep last, months away, rather than the one they are
 * about to run.
 *
 * The API ordering is not the bug and is not changed here: other screens
 * depend on it. Pickers sort for themselves, with this rule.
 */

/**
 * Sessions ordered soonest-first: dated sessions ascending by
 * `confirmed_time`, then undated ones in their original relative order.
 *
 * Undated sessions go last because a session with no agreed time is not one a
 * GM is about to run — it is still being scheduled. Returns a new array; the
 * input is not mutated.
 */
export function soonestFirst(sessions) {
  const list = [...(sessions || [])];
  return list.sort((a, b) => {
    const at = a.confirmed_time ? new Date(a.confirmed_time).getTime() : null;
    const bt = b.confirmed_time ? new Date(b.confirmed_time).getTime() : null;
    // Array.prototype.sort is stable, so equal-ranked entries keep API order.
    if (at === null && bt === null) return 0;
    if (at === null) return 1;
    if (bt === null) return -1;
    return at - bt;
  });
}
