/**
 * "Show on a screen" (#1552, TABLE-3): the GM types the code a TV or tablet is
 * showing at /screen, and it becomes a place to show cards. The paired
 * screens are listed with Unpair. The code is single use, so a wrong or
 * expired one is just an answer from the server ("Wayside Table can't find a
 * screen showing that code…"), shown beside the field.
 */

import { useState } from "react";
import { Button, Field, Modal } from "../../ui/index.js";
import { pairScreen, unpairScreen } from "../../api/screens.js";
import { formatSessionTime } from "../../utils/datetime.js";

/** What the server gets: six letters and digits, upper case, no dash. */
export const cleanCode = (raw) => String(raw ?? "").replace(/[^A-Za-z0-9]/g, "").toUpperCase();

export function ScreenModal({ sessionId, screens, timeZone, onChanged, onClose }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [removing, setRemoving] = useState(null);
  const ready = cleanCode(code).length === 6;

  const pair = async (e) => {
    e?.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      await pairScreen(sessionId, cleanCode(code));
      setCode("");
      await onChanged();
    } catch (err) {
      setError(err?.message || "Wayside Table couldn’t pair that screen. Try again.");
    }
    setBusy(false);
  };

  const unpair = async (screen) => {
    setRemoving(screen.id);
    setError(null);
    try {
      await unpairScreen(sessionId, screen.id);
      await onChanged();
    } catch (err) {
      setError(err?.message || "Wayside Table couldn’t unpair that screen. Try again.");
    }
    setRemoving(null);
  };

  return (
    <Modal open onClose={busy ? undefined : onClose} title="Show on a screen" actions={<Button onClick={onClose}>Done</Button>}>
      <form onSubmit={pair} className="form" noValidate>
        <Field
          label="Code on the screen"
          hint="Open /screen on the TV or tablet. It shows a code."
          value={code}
          onChange={(e) => setCode(e.target.value.toUpperCase())}
          maxLength={7}
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          placeholder="K7Q-4MX"
          error={error ?? undefined}
        />
        <div className="row-wrap">
          <Button type="submit" variant="primary" busy={busy} why={ready ? undefined : "Type the 6 characters on the screen."}>
            Pair
          </Button>
        </div>
      </form>
      {screens.length > 0 && (
        <ul className="list" aria-label="Paired screens" style={{ listStyle: "none", padding: 0, margin: "var(--sp-4) 0 0", display: "grid", gap: "var(--sp-2)" }}>
          {screens.map((s, i) => (
            <li key={s.id} style={{ display: "flex", gap: "var(--sp-3)", alignItems: "center", justifyContent: "space-between" }}>
              <span>
                Screen {s.number ?? i + 1}, paired at{" "}
                {formatSessionTime(s.paired_at, timeZone, { weekday: undefined, year: undefined, month: undefined, day: undefined })}
              </span>
              <Button size="sm" busy={removing === s.id} onClick={() => unpair(s)} aria-label={`Unpair Screen ${s.number ?? i + 1}`}>
                Unpair
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Modal>
  );
}
