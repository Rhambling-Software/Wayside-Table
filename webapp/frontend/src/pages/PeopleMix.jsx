/**
 * Settings → Wiki → Made-up people (#1376, D378): the mix Fill it in rolls a
 * made-up person's pronouns from. GM only, as every settings section is.
 *
 * The default is she/her 40, he/him 40, and they/them with the mixed sets 20
 * (Q284 (b)). Neopronouns and sets the GM types are opt-in: switched on here
 * and given a weight of their own. A typed set is entered once in all five
 * forms. "Back to the default" sends null, and the server stores the default
 * as nothing at all.
 */

import { useEffect, useRef, useState } from "react";
import { Button, ChipButton, Field, Form, FormActions, InlineError, Saved, Section } from "../ui/index.js";
import { updateCampaign } from "../api/campaigns.js";
import { FIVE_FORMS, NEOPRONOUNS, joinForms } from "../pronouns.js";
import { focusSoon } from "../utils/focusSoon.js";
import { landWhole } from "../utils/landSave.js";
import { whyNot } from "../utils/plainError.js";

const DEFAULT = { weights: { she: 40, he: 40, they: 20, more: 0 }, neopronouns: [], custom: [] };

const WEIGHTS = [
  { key: "she", label: "she/her" },
  { key: "he", label: "he/him" },
  { key: "they", label: "they/them, she/they and he/they" },
  { key: "more", label: "The sets you switch on below" },
];

function fromCampaign(mix) {
  const m = mix ?? DEFAULT;
  return {
    weights: { ...DEFAULT.weights, ...(m.weights ?? {}) },
    neopronouns: [...(m.neopronouns ?? [])],
    custom: (m.custom ?? []).map((f) => [...f]),
  };
}

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export default function PeopleMix({ campaignId, initial, onDirty }) {
  const [saved, setSaved] = useState(() => fromCampaign(initial));
  const [mix, setMix] = useState(saved);
  const [forms, setForms] = useState(["", "", "", "", ""]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const own = useRef(null);
  const dirty = !same(mix, saved);
  useEffect(() => onDirty(dirty), [dirty, onDirty]);

  const total = Object.values(mix.weights).reduce((n, w) => n + (Number(w) || 0), 0);
  const share = (k) => (total ? `${Math.round(((Number(mix.weights[k]) || 0) / total) * 100)}%` : "0%");
  const ready = forms.every((f) => f.trim() && !f.includes("/"));

  const setWeight = (k, v) => {
    const n = v === "" ? 0 : Math.max(0, Math.min(100, Math.round(Number(v) || 0)));
    setMix((m) => ({ ...m, weights: { ...m.weights, [k]: n } }));
  };
  const toggleNeo = (k) =>
    setMix((m) => ({
      ...m,
      neopronouns: m.neopronouns.includes(k) ? m.neopronouns.filter((x) => x !== k) : [...m.neopronouns, k],
    }));
  const addCustom = () => {
    setMix((m) => ({ ...m, custom: [...m.custom, forms.map((f) => f.trim().toLowerCase())] }));
    setForms(["", "", "", "", ""]);
    // The button is off again until the next set is typed (#1686).
    focusSoon(() => own.current?.querySelector("input"));
  };
  const removeCustom = (i) => {
    setMix((m) => ({ ...m, custom: m.custom.filter((_, j) => j !== i) }));
    // On to the set that took its place, else the one before, else the form.
    focusSoon(() => {
      const left = own.current?.querySelectorAll("li button") ?? [];
      return left[i] ?? left[i - 1] ?? own.current?.querySelector("input");
    });
  };

  const send = async (value) => {
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      const out = await updateCampaign(campaignId, { pronoun_mix: value });
      const next = fromCampaign(out?.pronoun_mix ?? value);
      setSaved(next);
      setMix((now) => landWhole(now, mix, next));
      setDone(true);
    } catch (err) {
      setError(whyNot(err, "save that"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title="Made-up people">
      <Form onSubmit={() => send(mix)}>
        <p className="muted">Fill it in gives each person it makes up pronouns, rolled from this mix.</p>
        <span className="row-wrap">
          {WEIGHTS.map((w) => (
            <Field
              key={w.key}
              label={w.label}
              type="number"
              min="0"
              max="100"
              inputMode="numeric"
              hint={share(w.key)}
              value={String(mix.weights[w.key])}
              onChange={(e) => setWeight(w.key, e.target.value)}
            />
          ))}
        </span>
        <fieldset className="stack-2">
          <legend className="form__lab">Neopronouns</legend>
          <span className="row-wrap">
            {NEOPRONOUNS.map((n) => (
              <ChipButton key={n.key} pressed={mix.neopronouns.includes(n.key)} onClick={() => toggleNeo(n.key)}>
                {n.label}
              </ChipButton>
            ))}
          </span>
        </fieldset>
        <fieldset className="stack-2" ref={own}>
          <legend className="form__lab">Sets of your own</legend>
          {mix.custom.length > 0 && (
            <ul className="row-wrap" aria-label="Sets of your own">
              {mix.custom.map((f, i) => (
                <li key={`${joinForms(f)}-${i}`} className="row-wrap">
                  <span>{joinForms(f)}</span>
                  <Button size="sm" aria-label={`Remove ${joinForms(f)}`} onClick={() => removeCustom(i)}>
                    Remove
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <span className="row-wrap">
            {FIVE_FORMS.map((f, i) => (
              <Field
                key={f.key}
                label={f.label}
                placeholder={f.example}
                value={forms[i]}
                autoComplete="off"
                onChange={(e) => setForms((fs) => fs.map((x, j) => (j === i ? e.target.value : x)))}
              />
            ))}
          </span>
          <span className="row-wrap">
            <Button size="sm" disabled={!ready} onClick={addCustom}>
              Add this set
            </Button>
          </span>
        </fieldset>
        {error && <InlineError>{error}</InlineError>}
        <FormActions>
          <Button type="submit" variant="primary" busy={busy} disabled={!dirty}>
            Save
          </Button>
          <Button type="button" disabled={!dirty} onClick={() => setMix(saved)}>
            Cancel
          </Button>
          <Button type="button" disabled={busy || same(saved, DEFAULT)} onClick={() => send(null)}>
            Back to the default
          </Button>
          <Saved show={done && !dirty} />
        </FormActions>
      </Form>
    </Section>
  );
}
