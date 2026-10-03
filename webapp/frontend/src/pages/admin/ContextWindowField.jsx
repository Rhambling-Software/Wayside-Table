/**
 * The LLM's context window — one field, two places (#1001).
 *
 * Admin → AI models and setup's AI step both ask for it, and both must ask for
 * it the same way: same label, same hint, same bounds, same saved setting
 * (`llm_context_tokens` through `saveBotSettings`). A copy in each would drift,
 * and the setting is the one whose silent fallback (32,768 tokens) once
 * shortened a real session's summary.
 *
 *   <ContextWindowField value={n} onChange={setN} current={settings.llm_context_tokens} />
 *
 * `value` is a number, 0 meaning "work it out from the model's name"; `current`
 * is what the server says is in effect, shown when it is non-zero.
 */

import { Field } from "../../ui/index.js";

export function ContextWindowField({ value, onChange, current }) {
  return (
    <Field
      label="How much it can read at once"
      type="number"
      min="0"
      value={value}
      onChange={(e) => onChange(Number(e.target.value) || 0)}
      hint={
        <>
          Tokens. 0 works it out from the model's name. Set it explicitly for a self-hosted llama.cpp server: its
          usable window is <code>--ctx-size</code> divided by <code>--parallel</code>.
          {current ? (
            <> Currently in effect: <b>{current.toLocaleString()}</b> tokens.</>
          ) : null}
        </>
      }
    />
  );
}
