/**
 * Pronouns for a character or a person on a wiki page (#1376, D379).
 *
 * The field is the answer, as on the profile (IS-229): free text, because a
 * fixed list gets people wrong. Quick picks fill it in with the common sets,
 * and "Another set" takes a set in all five forms once (xe, xem, xyr, xyrs,
 * xemself) and writes it as `xe/xem/xyr/xyrs/xemself`, so nothing that reads
 * the page later has to guess a form.
 *
 * These are a character's or an NPC's pronouns, never a player's: the
 * profile has its own field for the real person (#653).
 */

import { useState } from "react";
import { Button, ChipButton, Field } from "../ui/index.js";
import { FIVE_FORMS, QUICK_PRONOUNS, joinForms } from "../pronouns.js";

export default function PronounField({ id, label = "Pronouns", value, onChange, disabled = false, hint }) {
  const [open, setOpen] = useState(false);
  const [forms, setForms] = useState(["", "", "", "", ""]);
  const ready = forms.every((f) => f.trim() && !f.includes("/"));

  const use = () => {
    onChange(joinForms(forms));
    setForms(["", "", "", "", ""]);
    setOpen(false);
  };

  return (
    <div className="stack-2">
      <Field
        id={id}
        label={label}
        hint={hint}
        value={value}
        disabled={disabled}
        autoComplete="off"
        onChange={(e) => onChange(e.target.value)}
      />
      {!disabled && (
        <span className="row-wrap">
          {QUICK_PRONOUNS.map((p) => (
            <ChipButton key={p} pressed={value === p} onClick={() => onChange(p)}>
              {p}
            </ChipButton>
          ))}
          <ChipButton pressed={open} onClick={() => setOpen((o) => !o)}>
            Another set
          </ChipButton>
        </span>
      )}
      {open && !disabled && (
        <fieldset className="stack-2">
          <legend className="form__lab">Another set, in all five forms</legend>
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
            <Button size="sm" disabled={!ready} onClick={use}>
              Use this set
            </Button>
          </span>
        </fieldset>
      )}
    </div>
  );
}
