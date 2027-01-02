/**
 * The LLM's context window — one field, two places (#1001).
 *
 * Admin → AI models and setup's AI step both ask for it, and both must ask for
 * it the same way: same label, same hint, same bounds, same saved setting
 * (`llm_context_tokens` through `saveBotSettings`). A copy in each would drift,
 * and the setting is the one whose silent fallback (32,768 tokens) once
 * shortened a real session's summary.
 *
 *   <ContextWindowField value={text} onChange={setText} error={error} current={settings.llm_context_tokens} />
 *
 * `value` is what the box holds, as text: read it with `readNumber` and
 * `CONTEXT_WINDOW_LIMITS` when saving, and pass back what is wrong as `error`.
 * 0 means "work it out from the model's name"; an empty box is not a 0.
 * `current` is what the server says is in effect, shown when it is non-zero.
 */

import { Field } from "../../ui/index.js";

export const CONTEXT_WINDOW_LIMITS = { min: 0 };

export function ContextWindowField({ value, onChange, error, current }) {
  return (
    <Field
      label="Context window"
      type="number"
      min="0"
      value={value}
      error={error}
      onChange={(e) => onChange(e.target.value)}
      hint={
        <>
          In tokens: the most text the model can read at once. With 0, Wayside Table works it out from the
          model’s name. For llama.cpp, use <code>--ctx-size</code> divided by <code>--parallel</code>.
          {current ? (
            <> Now: <b>{current.toLocaleString()}</b>.</>
          ) : null}
        </>
      }
    />
  );
}
