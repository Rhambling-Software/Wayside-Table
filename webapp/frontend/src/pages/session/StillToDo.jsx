/**
 * `## Still to do` — the GM's checklist (IS-005, SE-101 to SE-103, SE-053 to
 * SE-055, SE-063; D28; the drawing's `checklist`; #730, lane 4).
 *
 * Five rows (`checklist.js`, the one source the Read tab's "3 to do" is
 * counted from), each with a note and a word; a failure or a skip says why on
 * the line under it. The wiki row carries what can be done about it: Review
 * them (the suggestions page), Suggest, Look again, or — for a run that has
 * shown nothing for too long — Looks stuck, run again. Then the shelf the
 * night used, when there is anything left on it, and the way to sweep it.
 */

import { Banner, Button, Chip, useAsync } from "../../ui/index.js";
import { generateLoreProposals } from "../../api/sessions.js";
import { countWordCap } from "../../components/session/words.js";
import { CHECK_WORDS } from "../../vocabulary.js";
import { useMinute } from "../../utils/when.js";
import { checklistRows } from "./checklist.js";

/** Each word's chip: done in the accent, working amber, failed red — and the word always. */
const KIND = {
  done: "on",
  sent: "on",
  running: "warn",
  waiting: "warn",
  failed: "live",
};

export default function StillToDo({ session, shelf, routed, onChanged }) {
  const now = useMinute();
  const rows = checklistRows(session, { now });

  // Suggest, Look again and Run again are one request; the session is read
  // again afterwards, so the row says what it is doing now.
  const look = useAsync(async () => {
    await generateLoreProposals(session.id);
    await onChanged?.();
  });

  const action = (row) => {
    if (!row.action) return null;
    if (row.action.kind === "review") {
      // Lane 8 redraws the suggestions; until it does, they are reviewed on
      // today's page.
      return (
        <Button size="sm" variant="ghost" {...routed(`/campaigns/${session.campaign_id}/wiki/proposals`)}>
          {row.action.label} <span aria-hidden="true">→</span>
        </Button>
      );
    }
    return (
      <Button size="sm" variant="ghost" busy={look.busy} onClick={() => look.run()}>
        {row.action.label}
      </Button>
    );
  };

  const left = shelf?.length ?? 0;

  return (
    <>
      <ul className="ck sess-ck">
        {rows.map((row) => (
          <li
            key={row.id}
            className={`ck__row${(row.pill === "done" || row.pill === "sent") && !row.action ? " ck__row--done" : ""}`}
          >
            <span className="ck__what">
              {row.label}
              {row.note && <span className="form__hint">{row.note}</span>}
            </span>
            {action(row)}
            <Chip kind={KIND[row.pill] ?? "default"}>{CHECK_WORDS[row.pill]}</Chip>
          </li>
        ))}
      </ul>

      {look.failed && (
        <Banner
          kind="warn"
          className="sess-ck__failed"
          title="Wiki updates were not looked for"
          actions={
            <Button size="sm" onClick={look.retry}>
              Try again
            </Button>
          }
        >
          {look.error?.status === 409 && look.error?.message
            ? look.error.message
            : "Something went wrong on our side. Nothing was started."}
        </Banner>
      )}

      {left > 0 && (
        <p className="sess__meta sess-ck__shelf">
          {countWordCap(left)} {left === 1 ? "card" : "cards"} from this session{" "}
          {left === 1 ? "is" : "are"} still on the shelf.{" "}
          <Button size="sm" variant="ghost" {...routed(`/sessions/${session.id}/table?sweep=1`)}>
            Sweep the shelf <span aria-hidden="true">→</span>
          </Button>
        </p>
      )}
    </>
  );
}
