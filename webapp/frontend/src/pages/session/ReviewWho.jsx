/**
 * `## Who was there` — the GM's (SE-142 to SE-146, API-023, IS-236 to IS-238;
 * the drawing's `proposals` and `attendanceList`; #114, #330; #730, lane 4).
 *
 * - **Worked out from the recording** (SE-142): who was heard or seen, each
 *   saying how — "spoke", "in channel, silent", or "● not heard" — and any
 *   voice that matched nobody on a line of its own, with how long it talked.
 *   **Use these** fills attendance in from them (a mark the GM already made
 *   is kept); **Leave it** puts them away. Then "Filled in from the recording
 *   / Four there and one not. Change anyone below."
 * - **Could not read who was in the channel** (SE-146) is said as that, never
 *   as a recording that recognised nobody, and the list is still there to mark
 *   by hand.
 * - **There / Not there** per member (SE-145), one tap each; "No attendance
 *   yet." before anybody is marked. The GM ran it, so is not asked.
 * - **Who played whom** (IS-236 to IS-238): under each player who was there,
 *   "playing Wren Halloway" — and a choice only for a player with more than
 *   one character, pinned to this session so a later swap does not relabel an
 *   old recording.
 */

import { useState } from "react";
import {
  Banner,
  Busy,
  Button,
  Chip,
  List,
  ListRow,
  PersonDisc,
  Segmented,
  useAsync,
} from "../../ui/index.js";
import {
  applyAttendanceProposals,
  dismissAttendanceProposals,
  fetchAttendanceProposals,
  fetchCharacterPins,
  pinCharacter,
  setAttendance,
} from "../../api/sessions.js";
import { AnswerMark } from "../../components/session/Roster.jsx";
import { nameOf, rosterOrder } from "../../components/session/roster.js";
import { countWord, countWordCap } from "../../components/session/words.js";
import { attendanceTaken } from "./read.js";
import { talkingFor } from "./review.js";
import { useRead } from "./useRead.js";

const plural = (n, one, many) => (n === 1 ? one : many);

/** "about 90 seconds", "under a minute", "about four minutes". */
export function aboutFor(seconds) {
  const s = Math.round(Number(seconds) || 0);
  if (s < 60) return "under a minute";
  if (s >= 75 && s < 105) return "about 90 seconds";
  const m = Math.round(s / 60);
  return `about ${m} ${plural(m, "minute", "minutes")}`;
}

/**
 * "Five were heard or seen. One more voice spoke for about ninety seconds and
 * matched nobody — usually someone on a guest's account."
 */
export function proposalsLine(proposals, unmatched, secondsFor) {
  const n = proposals.length;
  const seen = n ? `${n} ${plural(n, "was", "were")} heard or seen.` : "Nobody was matched to a member.";
  if (!unmatched.length) return seen;
  if (unmatched.length === 1) {
    const s = secondsFor(unmatched[0]);
    const long = s != null ? ` for ${aboutFor(s)}` : "";
    return `${seen} 1 more voice spoke${long} and matched nobody. It’s usually someone on a guest’s account.`;
  }
  return `${seen} ${unmatched.length} more voices spoke and matched nobody. It’s usually someone on a guest’s account.`;
}

/** "Four there and one not. Change anyone below." — the players; the GM ran it. */
export function filledLine(rows) {
  const players = rows.filter((r) => r.role !== "gm");
  const there = players.filter((r) => r.attended).length;
  const not = players.length - there;
  const t = `${there} there`;
  return `${not ? `${t} and ${not} not` : t}. Change anyone below.`;
}

const SOURCE = { spoke: "spoke", in_channel_silent: "in channel, silent" };

export default function ReviewWho({ session, members, attendance, speakers, onChanged }) {
  const id = session.id;
  const proposals = useRead(fetchAttendanceProposals, id);
  const pins = useRead(fetchCharacterPins, id);
  const [filled, setFilled] = useState(false);
  const [busyFor, setBusyFor] = useState(null);
  const [marked, setMarked] = useState({});
  const [failed, setFailed] = useState(null);

  const list = proposals.value?.proposals ?? [];
  const unmatched = proposals.value?.unmatched_speakers ?? [];
  const proposing = list.length > 0 || unmatched.length > 0;

  const marks = new Map((attendance.value ?? []).map((r) => [r.user_id, r.attended]));
  const rows = rosterOrder(members.map((m) => ({ ...m, attended: Boolean(marks.get(m.user_id)) })));
  const taken = attendanceTaken(attendance.value);

  const secondsFor = (label) => {
    const hit = (speakers.value ?? []).find((s) => s.speaker_label === label);
    return hit ? Number(hit.spoken_seconds) || 0 : null;
  };

  const use = useAsync(async () => {
    await applyAttendanceProposals(id);
    await Promise.all([attendance.load(), proposals.load()]);
    setFilled(true);
    onChanged?.();
    return true;
  });
  const leave = useAsync(async () => {
    await dismissAttendanceProposals(id);
    await proposals.load();
    return true;
  });

  const mark = async (userId, there) => {
    setBusyFor(userId);
    setFailed(null);
    try {
      await setAttendance(id, userId, there);
      // "Not there" before anybody is there is still an answer, and shows.
      setMarked((m) => ({ ...m, [userId]: true }));
      await attendance.load();
      onChanged?.();
    } catch {
      setFailed({ userId, what: "mark" });
    } finally {
      setBusyFor(null);
    }
  };

  const pin = async (userId, characterId) => {
    setBusyFor(userId);
    setFailed(null);
    try {
      await pinCharacter(id, userId, characterId);
      await pins.load();
    } catch {
      setFailed({ userId, what: "pin" });
    } finally {
      setBusyFor(null);
    }
  };

  if (attendance.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="Who was there wouldn’t load"
        actions={
          <Button size="sm" onClick={attendance.load}>
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }
  if (attendance.status !== "done") return <Busy>Loading who was there…</Busy>;

  const pinOf = new Map((pins.value ?? []).map((p) => [p.user_id, p]));
  const disc = (row, i, off) => (
    <PersonDisc
      initial={(nameOf(row) || "?").trim().charAt(0).toUpperCase()}
      gm={row.role === "gm"}
      off={off}
      pc={(i % 6) + 1}
    />
  );

  /* ── Worked out from the recording (SE-142) ───────────────────────────── */
  if (proposing) {
    const source = new Map(list.map((p) => [p.user_id, p.source]));
    return (
      <>
        <Banner
          kind="quiet"
          title="Worked out from the recording"
          actions={
            <>
              <Button size="sm" variant="primary" busy={use.busy} why={list.length ? undefined : "Nobody was matched to a member."} onClick={() => use.run()}>
                Use these
              </Button>
              <Button size="sm" busy={leave.busy} onClick={() => leave.run()}>
                Leave it
              </Button>
            </>
          }
        >
          {proposalsLine(list, unmatched, secondsFor)}
        </Banner>
        {(use.failed || leave.failed) && (
          <Banner kind="warn" className="sess-rev__failed" title={use.failed ? "Quest Board couldn’t fill in attendance" : "Quest Board couldn’t leave attendance as it was"}>
            Something went wrong on our side. Attendance is as it was — try again.
          </Banner>
        )}
        <List className="sess-who">
          {rows.map((row, i) => {
            const how = source.get(row.user_id);
            return (
              <ListRow
                key={row.user_id}
                leading={disc(row, i, !how)}
                title={<Name row={row} />}
                sub={row.role === "gm" ? "ran it" : row.character_name ? row.display_name : "no character yet"}
                end={how ? <Chip>{SOURCE[how] ?? how}</Chip> : <AnswerMark dot="no" word="not heard" />}
              />
            );
          })}
          {unmatched.map((label) => {
            const s = secondsFor(label);
            return (
              <ListRow
                key={`voice-${label}`}
                leading={<PersonDisc initial="?" off />}
                title={<span className="roster__char">{label}</span>}
                sub="not matched to anyone"
                end={<Chip>{s != null ? `spoke, ${talkingFor(s)}` : "spoke"}</Chip>}
              />
            );
          })}
        </List>
      </>
    );
  }

  /* ── There / Not there (SE-145), and who played whom (IS-236) ─────────── */
  return (
    <>
      {proposals.status === "failed" && (
        <Banner
          kind="warn"
          title="Quest Board couldn’t read who was in the channel"
          actions={
            <Button size="sm" onClick={proposals.load}>
              Try again
            </Button>
          }
        >
          That isn’t the same as nobody being there. Try again.
        </Banner>
      )}
      {filled && taken && (
        <Banner kind="quiet" title="Filled in from the recording">
          {filledLine(rows)}
        </Banner>
      )}
      {!taken && <p className="muted sess__empty">No attendance yet.</p>}
      <List className="sess-who">
        {rows.map((row, i) => {
          const gm = row.role === "gm";
          const p = pinOf.get(row.user_id);
          const playing = p?.characters?.find((c) => c.id === p.character_id) ?? null;
          const value = taken || marked[row.user_id] ? (row.attended ? "there" : "not") : null;
          const who = row.display_name;
          return (
            <ListRow
              key={row.user_id}
              leading={disc(row, i, taken && !row.attended)}
              title={<Name row={row} playing={playing} />}
              sub={
                <>
                  {gm ? "ran it" : row.character_name || playing ? who : "no character yet"}
                  {!gm && row.attended && p && (
                    <span className="sess-who__pin">
                      {p.characters.length > 1 ? (
                        <label>
                          playing{" "}
                          <select
                            className="field field--inline"
                            aria-label={`${who} played`}
                            value={p.character_id ?? ""}
                            disabled={busyFor === row.user_id}
                            onChange={(e) => pin(row.user_id, e.target.value || null)}
                          >
                            {p.characters.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.name}
                              </option>
                            ))}
                          </select>
                        </label>
                      ) : (
                        <>playing {playing?.name ?? p.characters[0]?.name}</>
                      )}
                    </span>
                  )}
                  {failed?.userId === row.user_id && (
                    <span className="form__err sess-who__err" role="alert">
                      {failed.what === "pin"
                        ? "Quest Board couldn’t change who they played. Try again."
                        : "Quest Board couldn’t save that. Try again."}
                    </span>
                  )}
                </>
              }
              end={
                gm ? (
                  row.attended ? <AnswerMark dot="yes" word="There" /> : null
                ) : (
                  <Segmented
                    className="seg--sm"
                    label={who}
                    value={value}
                    options={[
                      { value: "there", label: "There" },
                      { value: "not", label: "Not there" },
                    ]}
                    onChange={(v) => {
                      if (v === value || busyFor === row.user_id) return;
                      mark(row.user_id, v === "there");
                    }}
                  />
                )
              }
            />
          );
        })}
      </List>
    </>
  );
}

/** The bold name: the character (the one pinned here, when it is another), with its pronouns. */
function Name({ row, playing = null }) {
  const name = playing?.name ?? nameOf(row);
  const pron = playing ? playing.pronouns : row.character_name ? row.character_pronouns : row.pronouns;
  return (
    <span className="roster__char">
      {name}
      {pron && <span className="mem__pron"> {pron}</span>}
    </span>
  );
}
