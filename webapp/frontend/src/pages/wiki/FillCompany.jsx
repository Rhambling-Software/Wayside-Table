/**
 * FillCompany — the company template on a new Business page (#1328, D329;
 * lane 6k "company"): two questions, Roll the company, and the result. The
 * people and any new place are new pages in the bundle list before saving;
 * this shows the company as one reads it.
 *
 * Every string is in `WORDS`, once.
 */

import { useState } from "react";
import { rollCompany } from "../../api/fill.js";
import { Button, InlineError, Segmented, Select } from "../../ui/index.js";
import { SYSTEMS_THAT_SELL_MAGIC, TRADES } from "../../wiki/fillData.js";
import { rollError } from "../../wiki/fillRows.js";
import { DieIcon } from "./FillParts.jsx";

export const WORDS = {
  size: "Size",
  sizes: [
    { value: "small", label: "Small" },
    { value: "medium", label: "Medium" },
    { value: "large", label: "Large" },
  ],
  trade: "Trade",
  surprise: "Surprise me",
  roll: "Roll the company",
  myself: "Fill it in myself",
  meta: (size, trade) => `Business · ${size} · ${trade}`,
  peopleSmall: (n) => `Owner and staff · ${n}`,
  peopleBig: (n) => `Owner, manager and key people · ${n}`,
  isNew: "new",
  locationHave: (place) => `Location · ${place} (one you have)`,
  locationNew: (place) => `Location · ${place} (new)`,
};

const sizeLabel = (size) => WORDS.sizes.find((s) => s.value === size)?.label ?? "";
const tradeLabel = (id) => TRADES.find((t) => t.id === id)?.label ?? "";
const fact = (page, label) => page.facts?.find((f) => f.label === label)?.value ?? "";

/** The result of a roll: the name, what it is, what it does, who is in it and where. */
export function Company({ draft }) {
  const people = (draft.pages ?? []).filter((p) => p.entry_type === "npc");
  const big = draft.size && draft.size !== "small";
  const place = draft.location?.place;
  return (
    <section className="fill-co" aria-label={draft.title}>
      <h2 className="fill-co__bar">{draft.title}</h2>
      <p className="fill-co__meta">{WORDS.meta(sizeLabel(draft.size), tradeLabel(draft.trade))}</p>
      {draft.does?.length > 0 && <p className="fill-co__what">{draft.does.join(" ")}</p>}
      <p className="fill-co__ppl-h">{(big ? WORDS.peopleBig : WORDS.peopleSmall)(people.length)}</p>
      <ul className="fill-co__ppl">
        {people.map((p) => (
          <li key={p.key}>
            <span className="fill-co__who">
              {p.title} <span className="fill-co__new">{WORDS.isNew}</span>
            </span>
            <span className="fill-co__role">{fact(p, "Role")}</span>
            <span className="fill-co__trait">{fact(p, "Trait")}</span>
          </li>
        ))}
      </ul>
      {place && (
        <p className="fill-co__loc">
          {draft.location?.existing_id ? WORDS.locationHave(place) : WORDS.locationNew(place)}
        </p>
      )}
    </section>
  );
}

/**
 * The questions and the result. `onRolled(draft)` puts the company into the
 * editor; `onSkip` is "Fill it in myself".
 */
export default function FillCompany({ campaignId, system, result, onRolled, onSkip }) {
  const [size, setSize] = useState(null);
  const [trade, setTrade] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const magic = SYSTEMS_THAT_SELL_MAGIC.includes(system);
  const trades = TRADES.filter((t) => magic || !t.magic);

  const run = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const draft = await rollCompany(campaignId, { size, trade: trade || null });
      onRolled(draft);
    } catch (err) {
      setError(rollError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="fill-tpl" aria-label={WORDS.roll}>
      <div className="fill-tpl__ask">
        <div className="form__row">
          <span className="form__lab" aria-hidden="true">
            {WORDS.size}
          </span>
          <Segmented label={WORDS.size} options={WORDS.sizes} value={size} onChange={setSize} />
        </div>
        <Select
          label={WORDS.trade}
          value={trade}
          onChange={(e) => setTrade(e.target.value)}
          options={[{ value: "", label: WORDS.surprise }, ...trades.map((t) => ({ value: t.id, label: t.label }))]}
        />
        <Button type="button" variant="primary" busy={busy} onClick={run}>
          <DieIcon /> {WORDS.roll}
        </Button>
        <Button type="button" variant="ghost" onClick={onSkip}>
          {WORDS.myself}
        </Button>
      </div>
      {error && <InlineError>{error}</InlineError>}
      {result && <Company draft={result} />}
    </section>
  );
}
