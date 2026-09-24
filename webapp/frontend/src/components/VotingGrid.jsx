/**
 * VotingGrid — interactive availability grid for vote-mode sessions.
 *
 * Props:
 *   session     {object}   Session object with `time_slots` array
 *   members     {object[]} Campaign members (user_id, display_name, role, …)
 *   currentUser {object}   The authenticated user (id, display_name, …)
 *   initialVotes {object[]} Pre-fetched votes from GET /sessions/{id}/votes
 *   campaignId  {string}   Campaign id — used to fetch the standing-availability
 *                          overlay (#104) for each proposed slot.
 *
 * Behaviour:
 *   - Each row is a time slot; each column is a member who has voted.
 *   - The current user's cells are interactive buttons that cycle through
 *     yes → maybe → no → (cleared) on each click.
 *   - The slot with the highest score is highlighted with ★ and a green tint.
 *   - Scoring: yes = +2, maybe = +1, no = 0.
 *   - Each row also shows a standing-availability conflict indicator when one
 *     or more members are `absent` or `unavailable` at that slot's time,
 *     per their weekly availability / recorded absences (#104).
 *   - A vote that fails to save says so under the grid and offers to send it
 *     again (#377); the cell itself is never optimistic, so without that line
 *     a rejected vote looks like a click that did not land.
 */

import { useEffect, useState } from "react";
import { fetchCampaignAvailability } from "../api/availability.js";
import { deleteVote, submitVote } from "../api/sessions.js";
import InlineError from "./InlineError.jsx";
import { formatSessionTime, viewerSecondaryTime } from "../utils/datetime.js";

const AVAIL_STYLES = {
  yes:   "bg-green-100 text-green-800 dark:bg-green-700/60 dark:text-green-300",
  maybe: "bg-yellow-100 text-yellow-800 dark:bg-yellow-700/40 dark:text-yellow-300",
  no:    "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-400",
};

const AVAIL_LABEL = { yes: "✓", maybe: "~", no: "✗" };

// Clicking cycles through this sequence; null means "delete the vote".
const NEXT_AVAIL = { undefined: "yes", yes: "maybe", maybe: "no", no: null };

/** Sum the availability votes for one slot: yes=2, maybe=1, no=0. */
function slotScore(voteMap) {
  return Object.values(voteMap ?? {}).reduce((s, a) => {
    return s + (a === "yes" ? 2 : a === "maybe" ? 1 : 0);
  }, 0);
}

// Verdicts that count as a scheduling conflict for the overlay indicator.
const CONFLICT_VERDICTS = new Set(["absent", "unavailable"]);
// One frozen empty map, so "no overlay" is the same value every render.
const NO_CONFLICTS = Object.freeze({});

export default function VotingGrid({
  session,
  members,
  currentUser,
  initialVotes,
  campaignTimeZone,
  userTimeZone,
  campaignId,
}) {
  // Slot times render in the campaign zone with a zone label (#95), with the
  // viewer's local time as a secondary line when their zone differs.
  const fmt = (iso) =>
    formatSessionTime(iso, campaignTimeZone, {
      weekday: "short",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  const fmtLocal = (iso) =>
    viewerSecondaryTime(iso, campaignTimeZone, userTimeZone, {
      weekday: "short",
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
  const [votes, setVotes] = useState(initialVotes);
  const [busy, setBusy] = useState(null); // slotId currently being updated
  // The one thing this grid exists to do is record a vote, and a failed one
  // used to be a console.error: the cell went back to what it was and nothing
  // said why, so "the server rejected it" looked exactly like "I misclicked"
  // (#377). { slotId, next, message } — `next` is the vote that failed, so
  // Try again re-sends the same intent rather than re-deriving it from state
  // the failure never changed.
  const [voteError, setVoteError] = useState(null);

  // Standing-availability overlay (#104): slotId -> [{ user_id, display_name }]
  // of members who are absent/unavailable at that slot's time. Depends on
  // `session` (not a derived slot-times array) so the effect has a stable,
  // directly-referenced dependency for exhaustive-deps.
  const [fetchedConflicts, setFetchedConflicts] = useState(NO_CONFLICTS);
  // With no slots (or no campaign to ask about) there is nothing to overlay,
  // which is a fact about what is on screen rather than something the fetch
  // has to go back and undo.
  const conflictsBySlot =
    campaignId && session.time_slots.length > 0 ? fetchedConflicts : NO_CONFLICTS;

  useEffect(() => {
    const slots = session.time_slots;
    if (!campaignId || slots.length === 0) return undefined;
    const controller = new AbortController();
    fetchCampaignAvailability(campaignId, slots.map((s) => s.proposed_time), {
      signal: controller.signal,
    })
      .then((res) => {
        const bySlot = {};
        slots.forEach((slot, idx) => {
          const conflicted = (res.members ?? [])
            .filter((m) => CONFLICT_VERDICTS.has(m.verdicts?.[idx]))
            .map((m) => ({ user_id: m.user_id, display_name: m.display_name }));
          if (conflicted.length > 0) bySlot[String(slot.id)] = conflicted;
        });
        setFetchedConflicts(bySlot);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setFetchedConflicts(NO_CONFLICTS);
      });
    return () => controller.abort();
  }, [campaignId, session]);

  // Build lookup: slotId → userId → availability
  const bySlot = {};
  for (const v of votes) {
    const sid = String(v.time_slot_id);
    const uid = String(v.user_id);
    if (!bySlot[sid]) bySlot[sid] = {};
    bySlot[sid][uid] = v.availability;
  }

  // Score per slot and overall best score
  const scores = {};
  for (const slot of session.time_slots) {
    scores[String(slot.id)] = slotScore(bySlot[String(slot.id)]);
  }
  const maxScore = Math.max(0, ...Object.values(scores));

  // Show all members who have voted, plus current user (always shown)
  const votedUserIds = new Set(votes.map((v) => String(v.user_id)));
  votedUserIds.add(String(currentUser.id));
  const displayMembers = members.filter((m) => votedUserIds.has(String(m.user_id)));

  const handleClick = async (slotId) => {
    if (busy) return;
    const myAvail = bySlot[String(slotId)]?.[String(currentUser.id)];
    await castVote(slotId, NEXT_AVAIL[myAvail]);
  };

  const castVote = async (slotId, next) => {
    setBusy(slotId);
    setVoteError(null);
    try {
      if (next === null) {
        await deleteVote(session.id, slotId);
        setVotes((prev) =>
          prev.filter(
            (v) =>
              !(String(v.time_slot_id) === String(slotId) &&
                String(v.user_id) === String(currentUser.id))
          )
        );
      } else {
        const vote = await submitVote(session.id, slotId, next);
        setVotes((prev) => [
          ...prev.filter(
            (v) =>
              !(String(v.time_slot_id) === String(slotId) &&
                String(v.user_id) === String(currentUser.id))
          ),
          vote,
        ]);
      }
    } catch (e) {
      setVoteError({ slotId, next, message: e.message });
    } finally {
      setBusy(null);
    }
  };

  if (session.time_slots.length === 0) return null;

  const failedSlot = voteError
    ? session.time_slots.find((s) => String(s.id) === String(voteError.slotId))
    : null;

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr>
            <th className="text-left px-3 py-2 text-xs text-gray-500 dark:text-gray-500 font-medium">
              Time
            </th>
            {displayMembers.map((m) => (
              <th
                key={m.user_id}
                className="px-2 py-2 text-xs text-gray-500 dark:text-gray-500 font-medium text-center"
              >
                <span className="block max-w-[56px] truncate" title={m.display_name}>
                  {m.display_name.split(" ")[0]}
                  {String(m.user_id) === String(currentUser.id) && (
                    <span className="text-indigo-500">*</span>
                  )}
                </span>
              </th>
            ))}
            <th className="px-3 py-2 text-xs text-gray-500 dark:text-gray-500 font-medium text-right">
              Score
            </th>
          </tr>
        </thead>
        <tbody>
          {session.time_slots.map((slot) => {
            const slotId = String(slot.id);
            const isWinner = maxScore > 0 && scores[slotId] === maxScore;
            const conflicts = conflictsBySlot[slotId] ?? [];

            return (
              <tr
                key={slot.id}
                className={`border-t border-gray-200 dark:border-gray-800 ${
                  isWinner ? "bg-green-900/10" : ""
                }`}
              >
                <td className="px-3 py-2.5 text-xs text-gray-700 dark:text-gray-300 whitespace-nowrap">
                  {fmt(slot.proposed_time)}
                  {isWinner && (
                    <span className="ml-1.5 text-green-500">★</span>
                  )}
                  {fmtLocal(slot.proposed_time) && (
                    <div className="text-[11px] text-gray-500 dark:text-gray-500">
                      your time: {fmtLocal(slot.proposed_time)}
                    </div>
                  )}
                  {conflicts.length > 0 && (
                    <div
                      className="mt-0.5 text-[11px] font-medium text-amber-500 dark:text-amber-400"
                      title={`Likely unavailable: ${conflicts.map((c) => c.display_name).join(", ")}`}
                    >
                      ⚠ {conflicts.length} unavailable
                    </div>
                  )}
                </td>

                {displayMembers.map((m) => {
                  const avail = bySlot[slotId]?.[String(m.user_id)];
                  const isMe = String(m.user_id) === String(currentUser.id);

                  return (
                    <td key={m.user_id} className="px-2 py-1.5 text-center">
                      {isMe ? (
                        <button
                          onClick={() => handleClick(slot.id)}
                          disabled={!!busy}
                          title={
                            avail
                              ? `Your vote: ${avail} — click to change`
                              : "Click to vote"
                          }
                          className={`w-8 h-7 rounded text-xs font-medium transition ${
                            avail
                              ? AVAIL_STYLES[avail]
                              : "border border-dashed border-gray-300 dark:border-gray-700 text-gray-500 dark:text-gray-400 hover:border-indigo-600 hover:text-indigo-600 dark:hover:text-indigo-400"
                          } ${
                            busy === slot.id
                              ? "opacity-50 cursor-wait"
                              : "cursor-pointer"
                          }`}
                        >
                          {avail ? AVAIL_LABEL[avail] : "?"}
                        </button>
                      ) : (
                        <span
                          className={`inline-flex items-center justify-center w-8 h-7 rounded text-xs font-medium ${
                            avail ? AVAIL_STYLES[avail] : "text-gray-400 dark:text-gray-700"
                          }`}
                        >
                          {avail ? AVAIL_LABEL[avail] : "—"}
                        </span>
                      )}
                    </td>
                  );
                })}

                <td className="px-3 py-2.5 text-right">
                  <span
                    className={`text-xs font-semibold ${
                      isWinner ? "text-green-700 dark:text-green-400" : "text-gray-500"
                    }`}
                  >
                    {scores[slotId]}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>

      {voteError && (
        <InlineError
          className="mt-3"
          message={`Couldn't save your vote${
            failedSlot ? ` for ${fmt(failedSlot.proposed_time)}` : ""
          }: ${voteError.message}`}
          onRetry={() => castVote(voteError.slotId, voteError.next)}
        />
      )}

      <p className="mt-3 text-xs text-gray-500 dark:text-gray-600">
        ✓ = Yes (+2) &nbsp;·&nbsp; ~ = Maybe (+1) &nbsp;·&nbsp; ✗ = No
        &nbsp;·&nbsp; * = you &nbsp;·&nbsp; ★ = best slot
      </p>
    </div>
  );
}
