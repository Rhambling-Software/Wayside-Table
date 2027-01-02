/**
 * The small pieces every drawer's tool is built from: a labelled field with
 * its error beside it (PR-119, PR-124, PR-131 — `aria-invalid`, and nothing
 * sent), the busy line (PR-145), and the failure (PR-147).
 */

import { useId } from "react";
import { Banner, Busy, Button } from "../../../ui/index.js";

export function FieldRow({ label, error, children, id: given }) {
  const auto = useId();
  const id = given ?? auto;
  const errId = `${id}-err`;
  return (
    <div className="tfield">
      <label className="drawer__sub drawer__lab" htmlFor={id}>
        {label}
      </label>
      {children({ id, "aria-invalid": error ? true : undefined, "aria-describedby": error ? errId : undefined })}
      {error && (
        <p className="tfield__err" id={errId} role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function TextField({ label, value, onChange, error, placeholder, type = "text", ...rest }) {
  return (
    <FieldRow label={label} error={error}>
      {(a) => (
        <input
          className="field"
          type={type}
          value={value}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          {...a}
          {...rest}
        />
      )}
    </FieldRow>
  );
}

export function SelectField({ label, value, onChange, options, disabled }) {
  return (
    <FieldRow label={label}>
      {(a) => (
        <select className="field" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} {...a}>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      )}
    </FieldRow>
  );
}

/** Busy, failed, or nothing: what a run is doing, under its button. */
export function RunState({ run, onRetry, usually = "usually a few seconds", busyWords = "Writing…" }) {
  if (run.status === "busy") {
    return (
      <Busy since={run.since} usually={usually}>
        {busyWords}
      </Busy>
    );
  }
  if (run.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="That didn’t work"
        actions={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        {run.error} Nothing you typed is lost.
      </Banner>
    );
  }
  return null;
}

/** The chips that pick a drawer's tool (PR-012): a pressed state, in words too. */
export function ToolChips({ tools, value, onChange, label }) {
  return (
    <div className="row-wrap tchips" role="group" aria-label={label}>
      {tools.map((t) => (
        <button
          key={t.id}
          type="button"
          className="chip chip--btn"
          aria-pressed={value === t.id}
          disabled={t.disabled}
          onClick={() => onChange(t.id)}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}
