/**
 * A door to the flag dialog: the button, and the dialog it opens.
 *
 * The label is the door's own — "Flag a concern" on This week and a session's
 * page, "Flag something quietly" in Table mode, as drawn — and the dialog is
 * the same one everywhere (`FlagDialog`).
 *
 * `gmNames` is only ever counted, never shown by name (T10(b), D174). A page
 * that already has the member list passes them; one that has not (Table
 * mode's players' face) leaves it out, and the door reads the list itself —
 * once, from the shared client's cache when the frame has just asked for it.
 * Until it answers, or if it fails, the dialog says "the GMs".
 */

import { useEffect, useState } from "react";
import { Button, Icon } from "../../ui/index.js";
import { fetchMembers } from "../../api/campaigns.js";
import { FlagDialog } from "./FlagDialog.jsx";
import { gmNamesOf } from "./words.js";
import "./doors.css";

function useGmNames(campaignId, given) {
  const [read, setRead] = useState({ id: null, names: [] });
  const asking = given === undefined && Boolean(campaignId);
  useEffect(() => {
    if (!asking) return undefined;
    const ctrl = new AbortController();
    fetchMembers(campaignId, { signal: ctrl.signal })
      .then((list) => setRead({ id: campaignId, names: gmNamesOf(list) }))
      .catch(() => {});
    return () => ctrl.abort();
  }, [asking, campaignId]);
  if (given !== undefined) return given ?? [];
  return read.id === campaignId ? read.names : [];
}

export function FlagConcern({
  campaignId,
  session = null,
  gmNames,
  label = "Flag a concern",
  className,
  ...button
}) {
  const [open, setOpen] = useState(false);
  const names = useGmNames(campaignId, gmNames);
  return (
    <>
      <Button className={className} onClick={() => setOpen(true)} {...button}>
        <Icon name="safety" />
        {label}
      </Button>
      {open && (
        <FlagDialog
          open
          onClose={() => setOpen(false)}
          campaignId={campaignId}
          session={session}
          gmNames={names}
        />
      )}
    </>
  );
}
