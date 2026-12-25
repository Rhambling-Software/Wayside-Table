/**
 * Rest… (lane 11 PR 11, #737; IS-460, D209; the drawing's "Rest…" and
 * "Rest…, 5e" stills). The game's own rests, from the definition's `rests`;
 * what each one gives back is said before it is taken, as the server works it
 * out (route #14's list, and its preview). A rest that has nothing to give on
 * this sheet is off and says why ("Ossian has no focus points").
 *
 * 5e's short rest spends Hit Point Dice: how many, and what they came to. The
 * dice are rolled at the table and the total typed here — the page rolls
 * nothing (D85); the server adds the Constitution modifier for each die.
 *
 * Taking a rest is a quick change with no version (D74); its answer is the hot
 * half, laid over the sheet like any other.
 */

import { useEffect, useId, useMemo, useState } from "react";
import { Busy, Button, Choices, Field, InlineError, Modal } from "../../ui/index.js";
import { fetchSheetRests, takeSheetRest } from "../../api/sheets.js";
import { plain } from "./model.js";

/** "Take the daily preparations", "Take a long rest", "Refocus". */
export function takeLabel(label) {
  const words = String(label ?? "").trim();
  const lower = words.toLowerCase();
  if (/\brest\b/.test(lower)) return `Take a ${lower}`;
  if (/[^u]s$/.test(lower)) return `Take the ${lower}`;
  return words;
}

/**
 * What is wrong with the number of dice typed, before anything is asked of the
 * server (PR 10's numbers do the same): nothing typed is no dice.
 */
export function countProblem(text, left) {
  if (text === "") return null;
  const n = Number(text);
  if (!Number.isInteger(n)) return "Is a whole number.";
  if (n < 1) return "Is at least 1.";
  if (n > left) return `Is at most ${plain(left)}.`;
  return null;
}

const ofMax = (n, max) => (typeof max === "number" ? `${plain(n)} of ${plain(max)}` : plain(n));

/** One line of what a rest gives back: what it restores, now, after. */
function ChangeRow({ line }) {
  const now = typeof line.before === "number" ? ofMax(line.before, line.max) : (line.before ?? "");
  let after;
  if (line.none) {
    return (
      <tr>
        <td>{line.label}</td>
        <td colSpan={2} className="from">
          none on this sheet
        </td>
      </tr>
    );
  }
  if (line.unchanged) {
    after = <span className="from">unchanged{line.note ? `: ${line.note}` : ""}</span>;
  } else if (line.gone) {
    after = <b>gone</b>;
  } else if (typeof line.after === "number") {
    after = (
      <>
        <b>{plain(line.after)}</b>
        {typeof line.max === "number" && <span className="rem"> of {plain(line.max)}</span>}
      </>
    );
  } else {
    after = <b>{line.after}</b>;
  }
  return (
    <tr>
      <td>
        {line.label}
        {line.note && !line.unchanged ? <span className="der cs__restnote"> {line.note}</span> : null}
      </td>
      <td>{now}</td>
      <td>{after}</td>
    </tr>
  );
}

export function RestDialog({ campaignId, sheet, heading, onHot, onClose }) {
  const [rests, setRests] = useState(null);
  const [failed, setFailed] = useState(null);
  const [key, setKey] = useState(null);
  const [count, setCount] = useState("");
  const [rolled, setRolled] = useState("");
  const [preview, setPreview] = useState({ key: null, answer: null, problem: null });
  const [refused, setRefused] = useState(null);
  const [busy, setBusy] = useState(false);
  const name = useId();

  useEffect(() => {
    let live = true;
    fetchSheetRests(campaignId, sheet.id)
      .then((found) => {
        if (!live) return;
        setRests(found);
        setKey((k) => k ?? found.find((r) => r.available)?.rest ?? found[0]?.rest ?? null);
      })
      .catch((e) => live && setFailed(e?.message || "Wayside Table couldn’t load the rests."));
    return () => {
      live = false;
    };
  }, [campaignId, sheet.id]);

  const chosen = useMemo(() => rests?.find((r) => r.rest === key) ?? null, [rests, key]);
  const spend = chosen?.spend ?? null;
  const n = Number(count);
  const countBad = spend ? countProblem(count, spend.left) : null;
  // The dice total is asked for, and Take offered, only once the count is one to spend.
  const spending = Boolean(spend) && count !== "" && !countBad;
  const spendBody = spending ? { count: n, rolled: rolled === "" ? null : Number(rolled) } : null;
  const previewKey = spending ? JSON.stringify({ rest: key, spend: spendBody }) : null;

  // Spending dice: what it comes to, as the server works it out, a moment after typing stops.
  useEffect(() => {
    if (!previewKey) return undefined;
    let live = true;
    const t = setTimeout(() => {
      takeSheetRest(campaignId, sheet.id, { ...JSON.parse(previewKey), preview: true })
        .then((answer) => live && setPreview({ key: previewKey, answer, problem: null }))
        .catch(
          (e) =>
            live && setPreview({ key: previewKey, answer: null, problem: e?.body?.errors?.[0]?.message ?? e?.message ?? null }),
        );
    }, 300);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [campaignId, sheet.id, previewKey]);
  const shown = preview.key === previewKey ? preview : { answer: null, problem: null };
  const problem = refused ?? (spending ? shown.problem : null);

  const lines = (spending ? shown.answer?.changes : chosen?.changes) ?? [];
  const why = !chosen
    ? "Choose a rest."
    : !chosen.available
      ? chosen.why
      : countBad
        ? `${spend.label} to spend: ${countBad.charAt(0).toLowerCase()}${countBad.slice(1)}`
        : spending && rolled === ""
        ? "Say what the dice came to."
        : spending && problem
          ? problem
          : undefined;

  const take = async () => {
    setBusy(true);
    setRefused(null);
    try {
      const answer = await takeSheetRest(campaignId, sheet.id, { rest: key, ...(spendBody ? { spend: spendBody } : {}) });
      onHot(answer);
      onClose(answer);
    } catch (e) {
      setRefused(e?.body?.errors?.[0]?.message ?? e?.message ?? "Wayside Table couldn’t take the rest. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      onClose={() => onClose(null)}
      title="Rest"
      actions={
        <>
          <Button onClick={() => onClose(null)}>Cancel</Button>
          <Button variant="primary" busy={busy} why={rests ? why : "Loading the rests."} onClick={take}>
            {chosen ? takeLabel(chosen.label) : "Rest"}
          </Button>
        </>
      }
    >
      <p className="muted cs__restwho">
        {heading}
        {sheet.system?.short_name ? ` · ${sheet.system.short_name}` : ""}
      </p>
      {failed && <InlineError>{failed}</InlineError>}
      {!rests && !failed && <Busy>Loading the rests…</Busy>}
      {rests && (
        <>
          <Choices
            legend="Which rest"
            name={name}
            value={key}
            onChange={(v) => {
              setKey(v);
              setCount("");
              setRolled("");
              setRefused(null);
            }}
            options={rests.map((r) => ({
              value: r.rest,
              title: r.label,
              description: [r.hint, r.available ? null : r.why].filter(Boolean).join(" · ") || undefined,
              disabled: !r.available,
            }))}
          />
          {spend && (
            <div className="form__two cs__spend">
              <Field
                label={`${spend.label} to spend`}
                hint={`${plain(spend.left)} left, each a d${plain(spend.die)}`}
                error={countBad ?? undefined}
                type="number"
                inputMode="numeric"
                min={1}
                max={spend.left}
                value={count}
                onChange={(e) => {
                  setCount(e.target.value);
                  setRefused(null);
                }}
              />
              {spending && (
                <Field
                  label="What the dice came to"
                  hint={`Rolled at the table. ${spend.each ? `Con ${spend.each > 0 ? "+" : "−"}${plain(Math.abs(spend.each))} is added for each.` : ""}`.trim()}
                  type="number"
                  inputMode="numeric"
                  min={n}
                  max={n * (spend.die ?? 1)}
                  value={rolled}
                  onChange={(e) => {
                    setRolled(e.target.value);
                    setRefused(null);
                  }}
                />
              )}
            </div>
          )}
          {chosen && lines.length > 0 && (
            <table className="tbl cs__tbl cs__resttable">
              <thead>
                <tr>
                  <th scope="col">Restores</th>
                  <th scope="col">Now</th>
                  <th scope="col">After</th>
                </tr>
              </thead>
              <tbody>
                {lines.map((line, i) => (
                  <ChangeRow key={`${line.path}-${i}`} line={line} />
                ))}
              </tbody>
            </table>
          )}
          {chosen?.available && lines.length === 0 && <p className="rem">Nothing on this sheet needs it now.</p>}
          {problem && !why && <InlineError>{problem}</InlineError>}
        </>
      )}
    </Modal>
  );
}
