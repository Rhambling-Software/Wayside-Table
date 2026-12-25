/**
 * Show the table, by field (lane 11 PR 12, #737; IS-420, D206, D36; the
 * drawing's `revealModal`): a checklist of the definition's groups — "Name,
 * level and traits", "Strikes: names only" … — and, while a session is being
 * played, where the showing goes.
 *
 * The checklist is what the party reads: a group already shown is ticked. A
 * newly ticked group is shown (route #16) — for good, and at the table now if
 * a session is being played; an unticked one that was shown is taken back
 * (route #17). **Take it back** takes every group back and every live showing
 * down. A group that is the GM's by definition ("GM notes") is listed, never
 * to be ticked. A target is drawn only when it can work (D36).
 */

import { useEffect, useId, useState } from "react";
import { Banner, Busy, Button, Check, Icon, InlineError, Modal, Target } from "../../ui/index.js";
import { fetchSheetReveal, showSheetToTable, takeSheetBack } from "../../api/sheets.js";
import { SHOW_IT, TAKE_IT_BACK } from "../../vocabulary.js";

const PLAYERS = "players";
const DISCORD = "discord";
// The shared screen (#1552): offered only while one is paired with the
// session being played, which the server says by listing it.
const SCREEN = "screen";

/** The server's 422 in words: `detail`, and each problem's message. */
function problemText(e) {
  const errors = e?.body?.errors;
  if (Array.isArray(errors) && errors.length) return errors.map((x) => x.message).join("; ");
  return e?.message || "That didn’t reach the server. Try again.";
}

/**
 * @param campaignId, sheetId  the sheet whose block is shown
 * @param title                its name, for the dialog's title
 * @param onDone(answer)       something changed (the caller reads the page again)
 * @param onClose
 */
export function RevealByField({ campaignId, sheetId, title, onDone, onClose }) {
  const [attempt, setAttempt] = useState(0);
  const [got, setGot] = useState({ attempt: -1, state: "loading", data: null });
  const [ticked, setTicked] = useState(() => new Set());
  const [targets, setTargets] = useState([PLAYERS]);
  const [busy, setBusy] = useState(null);
  const [problem, setProblem] = useState(null);
  const problemId = useId();

  useEffect(() => {
    let live = true;
    fetchSheetReveal(campaignId, sheetId)
      .then((data) => {
        if (!live) return;
        setGot({ attempt, state: "done", data });
        setTicked(new Set(data.groups.filter((g) => g.shown).map((g) => g.id)));
        const discord = data.targets.find((t) => t.id === DISCORD);
        const screen = data.targets.find((t) => t.id === SCREEN);
        setTargets([PLAYERS, ...(discord?.can ? [DISCORD] : []), ...(screen?.can ? [SCREEN] : [])]);
      })
      .catch(() => live && setGot({ attempt, state: "failed", data: null }));
    return () => {
      live = false;
    };
  }, [campaignId, sheetId, attempt]);
  const load = got.attempt === attempt ? got : { state: "loading", data: null };
  const read = () => setAttempt((n) => n + 1);

  const data = load.data;
  const groups = data?.groups ?? [];
  const shown = new Set(groups.filter((g) => g.shown).map((g) => g.id));
  const toShow = [...ticked].filter((id) => !shown.has(id));
  const toHide = [...shown].filter((id) => !ticked.has(id));
  const playing = Boolean(data?.playing_session_id);
  const discordCan = Boolean(data?.targets?.find((t) => t.id === DISCORD)?.can);
  const screenCan = Boolean(data?.targets?.find((t) => t.id === SCREEN)?.can);
  const anything = shown.size > 0 || (data?.live_reveal_ids?.length ?? 0) > 0;

  const tick = (id, on) =>
    setTicked((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const toggleTarget = (name, on) =>
    setTargets((prev) => (on ? [...new Set([...prev, name])] : prev.filter((t) => t !== name)));

  const save = async () => {
    setBusy("show");
    setProblem(null);
    let tookBack = false;
    try {
      let answer = null;
      if (toHide.length) {
        answer = await takeSheetBack(campaignId, sheetId, toHide);
        tookBack = toShow.length > 0;
      }
      if (toShow.length) answer = await showSheetToTable(campaignId, sheetId, { groups: toShow, targets });
      setBusy(null);
      onDone?.(answer);
      onClose();
    } catch (e) {
      setBusy(null);
      if (!tookBack) {
        setProblem(problemText(e));
        return;
      }
      // Half of it is done: the page hears of that half, and what is left here
      // is only what still has to be shown (#1753).
      setGot((g) => ({
        ...g,
        data: { ...g.data, groups: g.data.groups.map((x) => (toHide.includes(x.id) ? { ...x, shown: false } : x)) },
      }));
      onDone?.();
      setProblem(`What you unticked is taken back, but nothing new was shown. ${problemText(e)}`);
    }
  };

  const takeAllBack = async () => {
    setBusy("back");
    setProblem(null);
    try {
      const answer = await takeSheetBack(campaignId, sheetId);
      setBusy(null);
      onDone?.(answer);
      onClose();
    } catch (e) {
      setBusy(null);
      setProblem(problemText(e));
    }
  };

  const why =
    load.state !== "done"
      ? "Wait for the list to load."
      : !toShow.length && !toHide.length
        ? "Nothing new is ticked."
        : playing && toShow.length && !targets.length
          ? "Choose where to show it."
          : undefined;

  return (
    <Modal
      open
      onClose={busy ? undefined : onClose}
      className="modal--wide"
      stickyFoot
      footnote={
        load.state === "done"
          ? !toShow.length && toHide.length
            ? "What you unticked goes from the party’s side of the page."
            : playing
            ? "It is shown on the page from now on, and at the table now."
            : "No session is being played, so it is shown on the page from now on."
          : undefined
      }
      title={
        <>
          <Icon name="reveal" /> Show {title} to the table
        </>
      }
      actions={
        <>
          {anything && (
            <Button variant="ghost" busy={busy === "back"} disabled={Boolean(busy)} onClick={takeAllBack}>
              {TAKE_IT_BACK}
            </Button>
          )}
          <span className="grow" />
          <Button onClick={onClose} disabled={Boolean(busy)}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy === "show"} why={why} onClick={save}>
            {toShow.length || !toHide.length ? SHOW_IT : "Take those back"}
          </Button>
        </>
      }
    >
      {load.state === "loading" && <Busy>Loading…</Busy>}
      {load.state === "failed" && (
        <Banner
          kind="warn"
          title="Wayside Table couldn’t load this"
          actions={
            <Button size="sm" onClick={read}>
              Try again
            </Button>
          }
        >
          Nothing was shown.
        </Banner>
      )}
      {load.state === "done" && (
        <>
          <p style={{ margin: "0 0 var(--sp-2)" }}>
            What the party will see on their side of the card. Everything else stays yours.
          </p>
          <fieldset className="reveal-groups" aria-describedby={problem ? problemId : undefined}>
            <legend className="sr-only">What the party sees</legend>
            {groups.map((g) =>
              g.gm_only ? (
                <Check
                  key={g.id}
                  className="check--gm"
                  label={g.label}
                  hint="never"
                  checked={false}
                  disabled
                  aria-disabled="true"
                />
              ) : (
                <Check key={g.id} label={g.label} checked={ticked.has(g.id)} onChange={(on) => tick(g.id, on)} />
              ),
            )}
          </fieldset>
          {playing && (
            <fieldset className="choices" style={{ marginTop: "var(--sp-3)" }}>
              <legend className="form__lab">Where</legend>
              <Check
                label="Players’ screens"
                hint="Everyone with Wayside Table open at the table."
                checked={targets.includes(PLAYERS)}
                onChange={(on) => toggleTarget(PLAYERS, on)}
              />
              <Target can={discordCan}>
                <Check
                  label="Discord"
                  hint="Posted in the campaign’s Discord channel."
                  checked={targets.includes(DISCORD)}
                  onChange={(on) => toggleTarget(DISCORD, on)}
                />
              </Target>
              {screenCan && (
                <Check
                  label="The shared screen"
                  hint="The TV or tablet paired with this session."
                  checked={targets.includes(SCREEN)}
                  onChange={(on) => toggleTarget(SCREEN, on)}
                />
              )}
            </fieldset>
          )}
          {problem && <InlineError id={problemId}>{problem}</InlineError>}
        </>
      )}
    </Modal>
  );
}
