/**
 * A vote, read one way (SESS-1, #730): who is asked, what each time scores,
 * which times are ahead. Pure, so the grid, the phone's list, the lead and the
 * GM's Confirm all count the same votes the same way.
 */

/** Two for a yes, one for a maybe (`SE-125`'s "pts"). */
export const SCORE = { yes: 2, maybe: 1, no: 0 };

/** One answer to the next, as a cell cycles: — → Yes → Maybe → No → —. */
export const NEXT = { none: "yes", yes: "maybe", maybe: "no", no: null };

/** A vote's times, earliest first. */
export const slotsOf = (session) =>
  [...(session?.time_slots ?? [])].sort(
    (a, b) => Date.parse(a.proposed_time) - Date.parse(b.proposed_time),
  );

/**
 * Everything the vote's surfaces draw, from the session, the members and the
 * votes.
 *
 * - **Who is asked** is the players. The GM put the times up and is not asked
 *   which suit them — the same rule the drawing settled for pencilled in, and
 *   the reason its lead counts five people at a table of six. A GM who has
 *   voted anyway (the old page let them) still gets a row, read-only, so the
 *   score and the cells under it can never disagree.
 * - **The reader's row comes first**: it is the only one with anything to do.
 * - **A vote from someone no longer in the campaign** counts nowhere, for the
 *   same reason: a score has to be the sum of the cells the reader can see.
 */
export function readVote({ session, members, votes, me }) {
  const slots = slotsOf(session);
  const known = new Set(members.map((m) => m.user_id));
  const answers = new Map(slots.map((s) => [s.id, new Map()]));
  const voted = new Set();
  for (const v of votes ?? []) {
    if (!known.has(v.user_id) || !answers.has(v.time_slot_id)) continue;
    answers.get(v.time_slot_id).set(v.user_id, v.availability);
    voted.add(v.user_id);
  }

  const asked = members.filter((m) => m.role !== "gm");
  const shown = members.filter((m) => m.role !== "gm" || voted.has(m.user_id));
  const people = [
    ...shown.filter((m) => m.user_id === me && m.role !== "gm"),
    ...shown.filter((m) => !(m.user_id === me && m.role !== "gm")),
  ];
  const mine = people.some((p) => p.user_id === me && p.role !== "gm");

  const scores = new Map(
    slots.map((s) => [
      s.id,
      [...answers.get(s.id).values()].reduce((sum, a) => sum + (SCORE[a] ?? 0), 0),
    ]),
  );
  const top = Math.max(0, ...scores.values());
  // Every time that shares the top score is ahead, and none is while the top
  // is nothing (`SE-124`): a "best" time everyone has said no to is worse
  // than no star at all.
  const ahead = new Set(slots.filter((s) => top > 0 && scores.get(s.id) === top).map((s) => s.id));
  // The one Confirm names: the earliest of the times ahead.
  const leader = slots.find((s) => ahead.has(s.id)) ?? null;

  const tally = (slotId) => {
    const all = [...answers.get(slotId).values()];
    return {
      yes: all.filter((a) => a === "yes").length,
      maybe: all.filter((a) => a === "maybe").length,
      no: all.filter((a) => a === "no").length,
    };
  };

  return {
    slots,
    people,
    mine,
    answerOf: (slotId, userId) => answers.get(slotId)?.get(userId) ?? "none",
    scores,
    ahead,
    leader,
    tally,
    asked: asked.length,
    answered: asked.filter((m) => voted.has(m.user_id)).length,
    hasAnswered: (userId) => voted.has(userId),
  };
}
