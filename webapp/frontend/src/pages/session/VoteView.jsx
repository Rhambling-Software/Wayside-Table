/**
 * A session still finding its time, by vote (SESS-1; the drawing's
 * `proposedDoc`, `voteGrid`, `voteList` and `addTime`; #730, lane 4).
 *
 * The lead counts who has answered; `Times to vote on` is the vote itself — a
 * grid on a desktop, a list on a phone (D29), chosen by the width the section
 * has; `Who is in` is the roster; and the notes close the page.
 *
 * The GM's row under the vote is the everyday pair — **Add another time** and
 * **Confirm Monday** — with the rarer and the destructive in Manage (D52).
 * Adding a time keeps every answer; starting the vote again deletes them all,
 * which is why that one is in the menu, set apart, and asks first (D11, D12).
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Banner, Busy, Button, Icon, Menu, MenuGroup, MenuItem, Section, useAsync } from "../../ui/index.js";
import {
  addTimeslot,
  deleteVote,
  fetchVotes,
  removeTimeslot,
  submitVote,
} from "../../api/sessions.js";
import { fetchCampaignAvailability } from "../../api/availability.js";
import NotesPanel from "../../components/session/NotesPanel.jsx";
import Roster, { AnswerMark } from "../../components/session/Roster.jsx";
import { ANSWER_WORDS, NOTES, TIMES_TO_VOTE_ON, WHO_IS_IN } from "../../vocabulary.js";
import { ManageMenu } from "./SessionHead.jsx";
import VoteGrid, { Legend } from "./VoteGrid.jsx";
import VoteList from "./VoteList.jsx";
import { AddTime, MAX_TIMES, RemoveTime, StartVote } from "./forms.jsx";
import { NEXT, readVote } from "./vote.js";
import { slotDay, weekdayOf } from "./sessionText.js";

/** The sections this view draws, in order, for the Contents (#730). */
export const VOTE_SECTIONS = [
  { id: "times", label: TIMES_TO_VOTE_ON },
  { id: "who", label: WHO_IS_IN },
  { id: "notes", label: NOTES },
];

const CONFLICTED = new Set(["absent", "unavailable"]);

/**
 * "No time yet. Five people need to answer, and four have." — the lead, from
 * the people asked (the players) and those of them with any answer at all.
 */
export function voteLead({ slots, asked, answered }) {
  if (slots === 0) return "No time yet, and nothing to vote on.";
  if (asked === 0) return "No time yet.";
  const need =
    asked === 1 ? "1 person needs to answer" : `${asked} people need to answer`;
  let got;
  if (answered === 0) got = "and nobody has yet";
  else if (answered === asked) got = asked === 1 ? "and has" : `and all ${asked} have`;
  else got = `and ${answered} ${answered === 1 ? "has" : "have"}`;
  return `No time yet. ${need}, ${got}.`;
}

/**
 * Who usually can't make each time, by first name — from the members' own
 * standing availability and absences (#104), not from the vote.
 */
function useClashes(campaignId, slots) {
  const [found, setFound] = useState({ key: "", bySlot: {} });
  const key = slots.map((s) => `${s.id}@${s.proposed_time}`).join(",");
  useEffect(() => {
    if (!campaignId || !key) return undefined;
    const list = key.split(",").map((k) => {
      const [id, at] = k.split("@");
      return { id, at };
    });
    const controller = new AbortController();
    fetchCampaignAvailability(
      campaignId,
      list.map((s) => s.at),
      { signal: controller.signal },
    )
      .then((res) => {
        const bySlot = {};
        list.forEach((s, i) => {
          const names = (res?.members ?? [])
            .filter((m) => CONFLICTED.has(m.verdicts?.[i]))
            .map((m) => (m.display_name || "").split(" ")[0])
            .filter(Boolean);
          if (names.length) bySlot[s.id] = names;
        });
        setFound({ key, bySlot });
      })
      .catch(() => {
        // Who usually can't is a courtesy on top of the vote; without it the
        // vote still works, so a failure here says nothing.
      });
    return () => controller.abort();
  }, [campaignId, key]);
  return found.key === key ? found.bySlot : {};
}

export default function VoteView({
  session,
  members,
  me,
  isGm,
  gmName,
  head,
  onChanged,
  manage,
  voteQuestion,
}) {
  const [votes, setVotes] = useState(null);
  const loadVotes = useAsync(fetchVotes);
  const { run: runVotes } = loadVotes;
  useEffect(() => {
    runVotes(session.id).then((v) => {
      if (v) setVotes(v);
    });
  }, [session.id, session.updated_at, runVotes]);

  const vote = useMemo(
    () => readVote({ session, members, votes: votes ?? [], me }),
    [session, members, votes, me],
  );
  const clashes = useClashes(session.campaign_id, vote.slots);

  /* ── The reader's own answers ─────────────────────────────────────────── */
  // Which of the reader's cells are saving, and what each is being set to;
  // and the last answer that did not save, with the intent it carried.
  const [saving, setSaving] = useState({});
  const [failed, setFailed] = useState(null);

  const answer = useCallback(
    async (slot, next) => {
      setSaving((prev) => ({ ...prev, [slot.id]: next }));
      setFailed((prev) => (prev?.slotId === slot.id ? null : prev));
      try {
        if (next === null) {
          await deleteVote(session.id, slot.id);
          setVotes((prev) =>
            (prev ?? []).filter((v) => !(v.time_slot_id === slot.id && v.user_id === me)),
          );
        } else {
          const saved = await submitVote(session.id, slot.id, next);
          setVotes((prev) => [
            ...(prev ?? []).filter((v) => !(v.time_slot_id === slot.id && v.user_id === me)),
            saved ?? { time_slot_id: slot.id, user_id: me, availability: next },
          ]);
        }
      } catch {
        setFailed({ slotId: slot.id, next });
      } finally {
        setSaving((prev) => {
          const rest = { ...prev };
          delete rest[slot.id];
          return rest;
        });
      }
    },
    [session.id, me],
  );
  const cycle = (slot, said) => answer(slot, NEXT[said]);

  const failedSlot = failed ? vote.slots.find((s) => s.id === failed.slotId) : null;

  /* ── The GM's slate ───────────────────────────────────────────────────── */
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState(null);
  // A failed add or remove, said where it happened: under the vote.
  const [slateError, setSlateError] = useState(null);
  const add = useAsync(async (iso) => {
    setSlateError(null);
    try {
      await addTimeslot(session.id, iso);
    } catch (e) {
      setSlateError({
        title: `Wayside Table couldn’t add ${slotDay(iso)}`,
        body: "Nothing in the vote changed.",
        again: { what: "add", arg: iso },
        detail: e?.message,
      });
      return;
    }
    setAdding(false);
    await onChanged();
  });
  const remove = useAsync(async (slot) => {
    setSlateError(null);
    try {
      await removeTimeslot(session.id, slot.id);
    } catch (e) {
      setRemoving(null);
      setSlateError({
        title: `Wayside Table couldn’t remove ${slotDay(slot.proposed_time)}`,
        body: "Nothing in the vote changed.",
        again: { what: "remove", arg: slot },
        detail: e?.message,
      });
      return;
    }
    setRemoving(null);
    await onChanged();
  });

  const empty = vote.slots.length === 0;
  const leader = vote.leader;
  // "Confirm Monday" — by the weekday alone unless two times share it.
  const leaderName = leader
    ? vote.slots.filter((s) => weekdayOf(s.proposed_time) === weekdayOf(leader.proposed_time))
        .length > 1
      ? slotDay(leader.proposed_time)
      : weekdayOf(leader.proposed_time)
    : null;
  const answersFor = (slot) =>
    vote.people.filter((p) => vote.answerOf(slot.id, p.user_id) !== "none").length;

  /* Who is in, for a vote: whether each person has answered at all — a vote
     has no single yes or no to show. The GM is not asked, so their row says
     nothing unless they answered anyway. */
  const roster = members.map((m) => ({ ...m, status: vote.hasAnswered(m.user_id) ? "yes" : null }));
  const answeredMark = (row) => {
    if (vote.hasAnswered(row.user_id)) {
      return (
        <>
          <Icon name="good" /> Answered
        </>
      );
    }
    return row.role === "gm" ? null : <AnswerMark dot="none" word="No answer" />;
  };

  const lead = voteLead({
    slots: vote.slots.length,
    asked: votes == null ? 0 : vote.asked,
    answered: vote.answered,
  });

  return (
    <>
      {head(lead)}
      <Section first id="times" title={<><Icon name="clock" /> {TIMES_TO_VOTE_ON}</>}>
        {empty ? (
          <p className="muted sess__empty">
            No times to vote on yet.{!isGm && gmName ? ` ${gmName} hasn’t added any.` : ""}
          </p>
        ) : votes == null && !loadVotes.failed ? (
          <Busy>Loading the answers…</Busy>
        ) : votes == null ? (
          <Banner
            kind="warn"
            title="Wayside Table couldn’t load the answers"
            actions={
              <Button size="sm" onClick={() => loadVotes.retry().then((v) => v && setVotes(v))}>
                Try again
              </Button>
            }
          >
            The times are shown, but the answers aren’t yet.
          </Banner>
        ) : (
          <div className="qb-vote">
            <div className="qb-vote__grid">
              <VoteGrid
                vote={vote}
                me={me}
                isGm={isGm}
                clashes={clashes}
                tableZone={session.campaign_timezone}
                saving={saving}
                failed={failed}
                onCycle={cycle}
                onRemove={setRemoving}
              />
              <Legend anyAhead={vote.ahead.size > 0} mine={vote.mine} />
              {failedSlot && (
                <Banner
                  kind="warn"
                  className="qb-vote__failed"
                  title={`Wayside Table couldn’t save your answer for ${slotDay(failedSlot.proposed_time)}`}
                  actions={
                    <Button size="sm" onClick={() => answer(failedSlot, failed.next)}>
                      {failed.next
                        ? `Send “${ANSWER_WORDS[failed.next]}” again`
                        : "Clear it again"}
                    </Button>
                  }
                >
                  It still shows what it was before. Your other answers are fine.
                </Banner>
              )}
            </div>
            <div className="qb-vote__list">
              <VoteList
                vote={vote}
                clashes={clashes}
                tableZone={session.campaign_timezone}
                me={me}
                saving={saving}
                failed={failed}
                onPick={(slot, next) => answer(slot, next)}
              />
            </div>
          </div>
        )}

        {slateError && (
          <Banner
            kind="warn"
            className="qb-vote__failed"
            title={slateError.title}
            actions={
              <Button
                size="sm"
                busy={add.busy || remove.busy}
                onClick={() =>
                  slateError.again.what === "add"
                    ? add.run(slateError.again.arg)
                    : remove.run(slateError.again.arg)
                }
              >
                Try again
              </Button>
            }
          >
            {slateError.body}
          </Banner>
        )}

        {isGm && adding && (
          <AddTime
            timeZone={session.campaign_timezone}
            near={vote.slots[vote.slots.length - 1]?.proposed_time}
            full={vote.slots.length >= MAX_TIMES}
            busy={add.busy}
            onAdd={(iso) => add.run(iso)}
            onCancel={() => setAdding(false)}
          />
        )}

        {isGm && (
          <div className="row-wrap sess__acts">
            {!adding && (
              <Button variant="primary" onClick={() => setAdding(true)}>
                <Icon name="add" /> {empty ? "Add a time" : "Add another time"}
              </Button>
            )}
            {!empty &&
              (leader ? (
                <Button busy={manage.confirming} onClick={() => manage.confirm(leader)}>Confirm {leaderName}</Button>
              ) : (
                <Button why="No time is ahead yet.">Confirm a time</Button>
              ))}
            {vote.slots.length > 1 && (
              <ConfirmOther
                slots={vote.slots.filter((s) => s.id !== leader?.id)}
                scores={vote.scores}
                ahead={vote.ahead}
                onConfirm={(slot) => manage.confirm(slot)}
              />
            )}
            <span className="sess__manageat">
              <ManageMenu groups={manage.groups} />
            </span>
          </div>
        )}
      </Section>

      <Section id="who" title={<><Icon name="members" /> {WHO_IS_IN}</>}>
        <Roster roster={roster} end={answeredMark} />
      </Section>

      <Section id="notes" title={<><Icon name="note" /> {NOTES}</>}>
        <NotesPanel
          sessionId={session.id}
          isGm={isGm}
          me={me}
          members={members}
          placeholder="Anything to remember"
        />
      </Section>

      {voteQuestion.open && (
        <StartVote
          open
          session={session}
          from="vote"
          answers={vote.people.filter((p) => vote.hasAnswered(p.user_id)).length}
          busy={voteQuestion.busy}
          error={voteQuestion.error}
          onClose={voteQuestion.close}
          onStart={voteQuestion.start}
          onAddInstead={() => {
            voteQuestion.close();
            setAdding(true);
          }}
        />
      )}

      {removing && (
        <RemoveTime
          slot={removing}
          answers={answersFor(removing)}
          busy={remove.busy}
          onKeep={() => setRemoving(null)}
          onRemove={() => remove.run(removing)}
        />
      )}
    </>
  );
}

/**
 * Confirm another time (#1567): any proposed time, not only the one ahead.
 * Confirm names the earliest time ahead; a tie, or a time the GM prefers for
 * a reason the points don't show, is picked here. Each says its points, and
 * which are ahead, so the choice is made with the count in view.
 */
function ConfirmOther({ slots, scores, ahead, onConfirm }) {
  const [open, setOpen] = useState(false);
  const points = (n) => `${n} ${n === 1 ? "point" : "points"}`;
  return (
    <Menu
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      label="Confirm another time"
      trigger={({ ref, props }) => (
        <Button ref={ref} variant="ghost" {...props}>
          Confirm another time <span aria-hidden="true">{open ? "▴" : "▾"}</span>
        </Button>
      )}
    >
      <MenuGroup>
        {slots.map((s) => (
          <MenuItem key={s.id} onSelect={() => onConfirm(s)}>
            {slotDay(s.proposed_time)} · {points(scores.get(s.id) ?? 0)}
            {ahead.has(s.id) ? " · ahead" : ""}
          </MenuItem>
        ))}
      </MenuGroup>
    </Menu>
  );
}
