/**
 * A session's notes: one editor, and a switch for who can read it (SESS-7;
 * D30, D97, D106; #730, lane 4).
 *
 * **Nothing is ever hidden from the GMs** (D97). A player writes for *just
 * them and the GM* or for *the table*; a GM writes for *GMs only* or for *the
 * table*. There is no third option drawn greyed out: a player has no GMs-only
 * choice at all, and a GM has no private one, because neither exists.
 *
 * The switch is lane 0's `AudiencePicker`, with the two audiences this reader
 * has — the one audience model (#593) rather than a fourth bespoke control, so
 * "Just you and the GM" reads the same here as everywhere else it is offered.
 * Under it, a line says **in words** who will read the note, every time: this
 * is the one place where getting the audience wrong cannot be taken back.
 *
 * **The table note is everybody's**, and anyone at the table may change it, so
 * it says who changed it last and when. Two people writing it at once is
 * therefore ordinary, and a save that lost the race (409) never throws away
 * what was typed: the box keeps it, and loading the other version is a second,
 * deliberate step ("Show me his").
 *
 * **A GM also reads the players' own notes** (D97, D106), read-only and under
 * each player's name. The drawing does not place them; they are folded under
 * the editor, so the GM's own writing stays the first thing in the section.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AudiencePicker,
  Banner,
  Busy,
  Button,
  Fold,
  FormActions,
  Textarea,
  useAsync,
} from "../../ui/index.js";
import { fetchSessionNotes, saveSessionNote } from "../../api/sessions.js";
import { RecapText } from "../../wiki/RecapText.jsx";
import { dayText, useMinute } from "../../utils/when.js";
import "./session.css";

/**
 * Whose version it is, from the *person's* pronouns (never their character's):
 * `{ of: "his", own: "his" }`, `{ of: "her", own: "hers" }`, `{ of: "their",
 * own: "theirs" }` — "Read her version", "Show me hers". Null for pronouns it
 * does not know, and then the sentence uses the name.
 */
export function possessive(pronouns) {
  const first = (pronouns || "").split("/")[0].trim().toLowerCase();
  if (first === "he") return { of: "his", own: "his" };
  if (first === "she") return { of: "her", own: "hers" };
  if (first === "they") return { of: "their", own: "theirs" };
  return null;
}

/** Who can read a note, in words, for the line under the switch. */
function readersOf(audience, gmNames) {
  if (audience === "table") return "Everyone in the campaign can read this, and change it.";
  if (audience === "gm") return "Yours, and any other GM of this campaign.";
  // `mine`: the writer and the campaign's GMs — never a name (T10(b), D174).
  const who = gmNames.length === 1 ? "the GM" : gmNames.length > 1 ? "the GMs" : "the campaign’s GMs";
  return `You and ${who} can read this. Nobody else at the table can.`;
}

const EMPTY = { content: "", updated_at: null, updated_by: null };

export default function NotesPanel({ sessionId, isGm, me, members = [], placeholder }) {
  const now = useMinute();
  const options = isGm ? ["gm", "table"] : ["mine", "table"];
  const [audience, setAudience] = useState(options[0]);
  // What is on the server, per audience, as last read or saved.
  const [notes, setNotes] = useState(null);
  // What is in the box, per audience, while it differs from the server's.
  const [drafts, setDrafts] = useState({});
  // A save that lost the race: which note, and the version that won.
  const [conflict, setConflict] = useState(null);
  // Which note the last save was for, so its failure is said beside that note
  // and not beside another the reader has switched to since.
  const [savedFor, setSavedFor] = useState(null);

  const load = useAsync(fetchSessionNotes);
  const { run: runLoad } = load;
  useEffect(() => {
    runLoad(sessionId).then((r) => {
      if (r) setNotes(r);
    });
  }, [sessionId, runLoad]);

  const save = useAsync(async (aud, text, expected) => {
    try {
      const saved = await saveSessionNote(sessionId, aud, text, expected);
      setNotes((prev) => ({ ...prev, [aud]: saved ?? { ...EMPTY, content: text } }));
      setDrafts((prev) => {
        // Typed on while the save was under way: that is still unsaved (#1732).
        if (prev[aud] !== text) return prev;
        const next = { ...prev };
        delete next[aud];
        return next;
      });
      return saved;
    } catch (e) {
      if (e?.status === 409) {
        setConflict({ audience: aud, current: e.body?.current ?? null });
        return null;
      }
      throw e;
    }
  });

  const byId = useMemo(() => new Map(members.map((m) => [m.user_id, m])), [members]);
  const gmNames = useMemo(
    () =>
      members
        .filter((m) => m.role === "gm" && m.user_id !== me)
        .map((m) => m.display_name.split(" ")[0]),
    [members, me],
  );

  const note = notes?.[audience] ?? EMPTY;
  const draft = drafts[audience];
  const text = draft ?? note.content ?? "";
  const dirty = draft != null && draft !== (note.content ?? "");

  const type = useCallback(
    (value) => setDrafts((prev) => ({ ...prev, [audience]: value })),
    [audience],
  );

  if (!notes && (load.status === "idle" || load.busy)) {
    return <Busy>Loading the notes…</Busy>;
  }
  if (!notes) {
    return (
      <Banner
        kind="warn"
        title="The notes wouldn’t load"
        actions={
          <Button size="sm" onClick={() => load.retry().then((r) => r && setNotes(r))}>
            Try again
          </Button>
        }
      >
        The rest of this page is fine.
      </Banner>
    );
  }

  const clash = conflict?.audience === audience ? conflict : null;
  const winner = clash?.current?.updated_by ?? null;
  const winnerIsMe = winner?.id === me;
  const winnerName = winnerIsMe ? "You" : winner?.name || "Someone";
  const whose = winnerIsMe
    ? { of: "that", own: "that one" }
    : (possessive(byId.get(winner?.id)?.pronouns) ??
      (winner?.name
        ? { of: `${winner.name}’s`, own: `${winner.name}’s` }
        : { of: "the saved", own: "the saved one" }));
  const showMe = () => {
    const current = clash.current ?? EMPTY;
    setNotes((prev) => ({ ...prev, [audience]: current }));
    setDrafts((prev) => ({ ...prev, [audience]: current.content ?? "" }));
    setConflict(null);
  };

  const changedBy = audience === "table" && note.content && note.updated_by?.name;
  const players = isGm ? (notes.players ?? []) : null;
  const written = players?.filter((p) => (p.content || "").trim()) ?? [];

  return (
    <div className="notes">
      <AudiencePicker
        label="Who can read this note"
        options={options}
        value={audience}
        onChange={setAudience}
      />
      <p className="form__hint notes__who">{readersOf(audience, gmNames)}</p>

      <Textarea
        className="notes__box"
        label={<span className="sr-only">The note</span>}
        rows={4}
        value={text}
        placeholder={audience === "table" ? "Nothing for the table yet" : placeholder}
        onChange={(e) => type(e.target.value)}
      />
      {changedBy && (
        <p className="form__hint">
          Last changed by {note.updated_by.id === me ? "you" : note.updated_by.name} on{" "}
          {dayText(note.updated_at, now)}.
        </p>
      )}

      {dirty && (
        <FormActions>
          <Button
            variant="primary"
            size="sm"
            busy={save.busy}
            onClick={() => {
              setSavedFor(audience);
              save.run(audience, text, note.updated_at);
            }}
          >
            Save
          </Button>
          <Button
            size="sm"
            onClick={() => {
              setDrafts((prev) => {
                const next = { ...prev };
                delete next[audience];
                return next;
              });
              setConflict(null);
              save.reset();
            }}
          >
            Cancel
          </Button>
        </FormActions>
      )}

      {clash && (
        <Banner
          kind="warn"
          className="notes__said"
          title={`${winnerName} saved this note while you were writing`}
          actions={
            <Button size="sm" onClick={showMe}>
              Show me {whose.own}
            </Button>
          }
        >
          What you’ve typed is still here and hasn’t been sent. Read {whose.of} version first,
          then decide. Loading it replaces what’s in the box.
        </Banner>
      )}
      {save.failed && savedFor === audience && !clash && (
        <Banner
          kind="warn"
          className="notes__said"
          title="Wayside Table couldn’t save your note"
          actions={
            <Button size="sm" onClick={save.retry}>
              Try again
            </Button>
          }
        >
          What you typed is still here.
        </Banner>
      )}

      {players && (
        <Fold className="notes__players" summary="Players’ own notes">
          {written.length === 0 ? (
            <p className="muted">No player has written a note for this session.</p>
          ) : (
            <ul className="notes__list">
              {written.map((p) => (
                <li key={p.user?.id ?? p.user?.name}>
                  <span className="label">{p.user?.name || "A former member"}</span>
                  <p className="notes__text">
                    <RecapText text={p.content} links={notes.links} />
                  </p>
                </li>
              ))}
            </ul>
          )}
        </Fold>
      )}
    </div>
  );
}
