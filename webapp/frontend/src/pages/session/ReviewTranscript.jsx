/**
 * The full transcript (SE-091 to SE-093, IS-232, IS-233; the drawing's
 * `transcriptBlock`; #730).
 *
 * Folded under the recording — "The full transcript · 2,323 lines" — and read
 * line by line: the time on the recording's clock, who (with their pronouns,
 * when the name is a member's), and what was said. The first fifty, then
 * "… and 2,273 more lines" and a way to show them. The speaker labels are
 * read-only: naming a voice waits for #542 (D103).
 *
 * **Editing** is there only before it is approved (SE-092): the whole text in
 * one box, Save the transcript or Cancel, saved with the session's #403 token
 * so a change made somewhere else since is never overwritten unseen. The
 * draft is the page's (`draft`), which is what arms the leave guard (D22).
 */

import { useEffect, useId, useRef, useState } from "react";
import { focusIfLost, focusSoon } from "../../utils/focusSoon.js";
import { Banner, Button, FormActions, Textarea, jumpTo, useAsync } from "../../ui/index.js";
import { updateSession } from "../../api/sessions.js";
import { lineAt, memberFor, transcriptLines } from "./review.js";
import { useEditToken } from "./useEditToken.js";
import { useSeveralLines } from "./useSeveralLines.js";
import { fromValue, memberLabel, toValue } from "./voices.js";

export const FIRST_LINES = 50;

/**
 * `jump` — `{ t, n }` from an event's citation (D104): opens the fold, shows
 * every line when the one wanted is past the first fifty, and puts focus on
 * it. `n` changes on every ask, so asking for the same line twice goes twice.
 */
export default function ReviewTranscript({ session, members, canEdit, canName = false, draft, setDraft, jump, onSaved }) {
  const text = session.transcript ?? "";
  // Lines of a voice named "More than one person" are named one by one (#1541).
  const pick = useSeveralLines(session, { on: canName, onNamed: onSaved });
  const lines = transcriptLines(text);
  const [all, setAll] = useState(false);
  const list = useRef(null);
  const fold = useRef(null);
  const focusMore = useRef(false);
  useEffect(() => {
    if (!all || !focusMore.current) return;
    focusMore.current = false;
    list.current?.children?.[FIRST_LINES]?.focus();
  }, [all]);

  // An event's citation: the line it names, shown (all of them, when it is
  // past the first fifty), the fold open, and focus on it.
  const cited = jump ? lineAt(lines, jump.t) : -1;
  const jumpN = jump?.n;
  useEffect(() => {
    if (jumpN == null || cited < 0) return;
    if (fold.current) fold.current.open = true;
    const el = list.current?.children?.[cited];
    el?.focus();
    jumpTo(el, { block: "center" });
  }, [jumpN, cited]);

  // A save; on a 409 the draft stays, and "Save mine anyway" saves it over
  // what is there now, with the token read again.
  const from = useEditToken(session.transcript ?? "", session.updated_at);
  // Opening and closing the editor swaps what was pressed for something else:
  // the keyboard goes with it (#1735).
  const textId = useId();
  const editId = `${textId}-edit`;
  const save = useAsync(async (token) => {
    await updateSession(session.id, { transcript: draft, expected_updated_at: token });
    setDraft(null);
    focusIfLost(editId);
    await onSaved?.();
    return true;
  });
  const conflict = save.failed && save.error?.status === 409;
  const saveAnyway = async () => {
    const fresh = (await onSaved?.()) ?? session;
    from.begin(fresh.transcript ?? "", fresh.updated_at);
    save.run(fresh.updated_at);
  };

  if (!text.trim()) return null;
  const editing = draft != null;
  const shown = all || cited >= FIRST_LINES ? lines : lines.slice(0, FIRST_LINES);
  const more = lines.length - shown.length;

  return (
    <details className="log sess-rev__fold" ref={fold}>
      <summary>
        <span className="log__chev" aria-hidden="true">
          ›
        </span>
        <span className="log__sum">The full transcript</span>
        <span className="log__sub">
          {lines.length.toLocaleString()} {lines.length === 1 ? "line" : "lines"}
        </span>
      </summary>
      <div className="log__body">
        {editing ? (
          <>
            <Textarea
              className="tx__edit"
              id={textId}
              label="The transcript"
              rows={14}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
            />
            {save.failed && (
              <Banner
                kind="warn"
                className="sess-rev__failed"
                title={
                  conflict
                    ? "The session changed while you were editing"
                    : "Wayside Table couldn’t save the transcript"
                }
                actions={
                  conflict ? (
                    <Button size="sm" onClick={saveAnyway}>
                      Save mine anyway
                    </Button>
                  ) : (
                    <Button size="sm" onClick={save.retry}>
                      Try again
                    </Button>
                  )
                }
              >
                {conflict
                  ? "Your edit isn’t saved. Saving replaces what’s there now."
                  : "Your edit is still here. Try again."}
              </Banner>
            )}
            <FormActions>
              <Button variant="primary" busy={save.busy} onClick={() => save.run(from.token)}>
                Save the transcript
              </Button>
              <Button
                variant="ghost"
                onClick={() => {
                  save.reset();
                  setDraft(null);
                  focusIfLost(editId);
                }}
              >
                Cancel
              </Button>
            </FormActions>
          </>
        ) : (
          <>
            {pick.problem && (
              <Banner kind="warn" className="sess-rev__failed" title="Wayside Table couldn’t save that name">
                {pick.problem}
              </Banner>
            )}
            <ol className={`tx${pick.several ? " tx--pick" : ""}`} ref={list}>
              {shown.map((line, i) => {
                const who = line.who ? memberFor(line.who, members) : null;
                const seg = pick.several ? pick.segmentFor(line) : null;
                return (
                  <li
                    key={i}
                    className={`tx__line${cited === i ? " tx__line--cited" : ""}`}
                    tabIndex={i === FIRST_LINES || cited === i ? -1 : undefined}
                  >
                    <span className="tx__t">{line.t}</span>
                    <span className="tx__who">
                      {seg ? (
                        <select
                          className="field field--inline"
                          aria-label={`Who said this at ${line.t}?`}
                          value={toValue(seg)}
                          onChange={(e) => pick.name(seg, fromValue(e.target.value))}
                        >
                          <option value="">Voice {seg.voice}</option>
                          {members.map((m) => (
                            <option key={m.user_id} value={`member:${m.user_id}`}>
                              {memberLabel(m)}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <>
                          {line.who}
                          {who?.pronouns && (
                            <>
                              {" "}
                              <span className="faint">{who.pronouns}</span>
                            </>
                          )}
                        </>
                      )}
                    </span>
                    <span className="tx__said">{line.said}</span>
                  </li>
                );
              })}
              {more > 0 && (
                <li className="tx__line tx__line--more">
                  <span className="tx__t" />
                  <span className="tx__who" />
                  <span className="tx__said faint">
                    … and {more.toLocaleString()} more {more === 1 ? "line" : "lines"}{" "}
                    <button
                      type="button"
                      className="linkish"
                      onClick={() => {
                        focusMore.current = true;
                        setAll(true);
                      }}
                    >
                      Show them
                    </button>
                  </span>
                </li>
              )}
            </ol>
            {canEdit && (
              <div className="row-wrap sess-rev__acts">
                <Button
                  variant="ghost"
                  id={editId}
                  onClick={() => {
                    from.begin();
                    setDraft(text);
                    focusSoon(textId);
                  }}
                >
                  Edit the transcript
                </Button>
              </div>
            )}
          </>
        )}
      </div>
    </details>
  );
}
