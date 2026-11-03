/**
 * Browse the rules, inside Find (#1243, D316; drawn in lane6h.html, "table"):
 * the kinds, then a kind as stage 3's list, in the dialog's own width, through
 * the pieces the Rules page shares (`wiki/rulesBrowse.jsx`).
 *
 * The table owns its address, so the browse state is held here
 * (`useRulesBrowse({memory: true})`) and the table's URL never changes. The
 * system's filters are always folded. Choosing a row is exactly what choosing a
 * rules hit in the search is: `onPick` hands it up, Find closes, and the
 * table's aside preview shows it (D53) with "Add to the shelf". There is no
 * second preview here.
 *
 * Focus: on open, onto "Back to the search"; into a kind, onto its heading;
 * back out of a kind, onto its tile. Escape goes back to the search (Find's
 * `onBack`); the dialog closes only from the search.
 */

import { useEffect, useRef } from "react";
import { fetchRuleKinds, fetchRulesFilters, fetchRulesPage } from "../../api/contentPacks.js";
import { KindOpen, KindsGrid, kindWord, plainSummary, useRulesBrowse } from "../wiki/rulesBrowse.jsx";

export function FindBrowse({ campaignId, systemKey, onBack, onPick }) {
  const browse = useRulesBrowse({
    enabled: true,
    memory: true,
    scope: `${systemKey}|${campaignId}`,
    fetchKinds: (signal) => fetchRuleKinds(systemKey, campaignId, { signal }),
    fetchPage: ({ signal, ...args }) => fetchRulesPage(systemKey, campaignId, { ...args, signal }),
    fetchFilters: ({ signal, ...args }) => fetchRulesFilters(systemKey, campaignId, { ...args, signal }),
  });
  const { kind } = browse;
  const root = useRef(null);
  const backRef = useRef(null);

  const lastKind = useRef(null);
  const opened = useRef(false);
  useEffect(() => {
    if (!opened.current) {
      opened.current = true;
      backRef.current?.focus();
    }
    if (kind === lastKind.current) return;
    const left = lastKind.current;
    lastKind.current = kind;
    if (kind) browse.kindOpen.headingRef.current?.focus();
    else if (left) root.current?.querySelector(`[data-kind="${left}"]`)?.focus();
  });

  const onKeyDown = (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onBack();
    }
  };

  const renderRow = (r) => (
    <li key={r.id} className="find__bit">
      <button type="button" className="find__row" onClick={() => onPick(r)}>
        <span className="find__t">
          {r.name}
          {r.visibility === "gm" && <span className="tag find__gm">GMs only</span>}
        </span>
        <span className="find__badge">{kindWord(r)}</span>
        {r.summary && <span className="find__meta">{plainSummary(r.summary)}</span>}
      </button>
    </li>
  );

  const empty = browse.kinds.status === "done" && !(browse.kinds.data?.kinds ?? []).length;

  return (
    // The wrapper only catches Escape from whatever inside has focus.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div ref={root} className="find__browse" onKeyDown={onKeyDown}>
      <p className="find__back">
        <button ref={backRef} type="button" className="linkish" onClick={onBack}>
          ‹ Back to the search
        </button>
      </p>
      {kind ? (
        <KindOpen {...browse.kindOpen} alwaysFold renderRow={renderRow} onBack={browse.closeKind} />
      ) : (
        <>
          <KindsGrid
            kinds={browse.kinds}
            gm
            heading={null}
            onRetry={browse.retryKinds}
            onOpen={(k) => browse.openKind(k, {})}
          />
          {empty && <p className="find__none">No rules are loaded for this campaign.</p>}
        </>
      )}
    </div>
  );
}
