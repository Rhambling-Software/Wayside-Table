/**
 * FormerNames — the "Formerly" row in an article's margin (#1377).
 *
 * Everyone sees the names the server sent them. A GM also sees who knows each
 * one (`audience`; null is "Only GMs"), can change that with the same picker a
 * page's facts use, and can forget a name after a confirm.
 */

import { useState } from "react";
import { AudienceControl, Button, InlineError, Modal } from "../../ui/index.js";
import { toWire } from "../../ui/AudiencePicker/audience.js";
import { rowAudience } from "../../wiki/editorText.js";
import { deleteLoreAlias, updateLoreAlias } from "../../api/campaigns.js";

const GM_ONLY = { kind: "gm" };

function FormerName({ campaignId, entryId, name, roster, onForgot }) {
  const [audience, setAudience] = useState(name.audience ?? null);
  const [picked, setPicked] = useState(null);
  const [error, setError] = useState("");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);

  const value = picked ?? (audience ? rowAudience({ audience }, roster) : { ...GM_ONLY, gms: roster?.gms ?? [] });

  const change = async (next) => {
    const before = { audience, picked };
    setError("");
    setPicked(next);
    setAudience(toWire(next));
    try {
      await updateLoreAlias(campaignId, entryId, name.id, { audience: toWire(next) });
    } catch {
      setAudience(before.audience);
      setPicked(before.picked);
      setError(`Could not change who knows “${name.name}”.`);
    }
  };

  const forget = async () => {
    setBusy(true);
    try {
      await deleteLoreAlias(campaignId, entryId, name.id);
      setAsking(false);
      onForgot(name.id);
    } catch {
      setBusy(false);
      setAsking(false);
      setError(`Could not forget “${name.name}”.`);
    }
  };

  return (
    <li className="formernames__item">
      <span className="formernames__name">{name.name}</span>
      <AudienceControl
        value={value}
        onChange={change}
        roster={roster}
        gm
        use="article"
        options={["table", "party", "chosen", "gm"]}
        label={`Who knows “${name.name}”`}
      />
      <Button size="sm" variant="ghost" onClick={() => setAsking(true)}>
        Forget this name
      </Button>
      {error && <InlineError>{error}</InlineError>}
      <Modal
        open={asking}
        tier="confirm"
        title={`Forget “${name.name}”?`}
        consequence="It stops showing on this page, for GMs and players."
        confirmLabel={busy ? "Forgetting…" : "Forget this name"}
        confirmVariant="danger"
        onConfirm={forget}
        busy={busy}
        onClose={() => setAsking(false)}
      />
    </li>
  );
}

export function FormerNames({ campaignId, entryId, names, isGm, roster }) {
  const [gone, setGone] = useState([]);
  const shown = (names ?? []).filter((n) => !gone.includes(n.id));
  if (!shown.length) return null;
  if (!isGm) {
    return (
      <div>
        <h3>Formerly</h3>
        <p>{shown.map((n) => n.name).join(", ")}</p>
      </div>
    );
  }
  return (
    <div>
      <h3>Formerly</h3>
      <ul className="formernames">
        {shown.map((n) => (
          <FormerName
            key={n.id}
            campaignId={campaignId}
            entryId={entryId}
            name={n}
            roster={roster}
            onForgot={(id) => setGone((g) => [...g, id])}
          />
        ))}
      </ul>
    </div>
  );
}
