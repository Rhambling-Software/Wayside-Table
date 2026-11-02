/**
 * Browse, in Prep's Rules & bestiary drawer (#1243, drawn in lane6h.html,
 * PREP-2 and WIKI-15d): the kinds with their counts, then a kind as stage 3's
 * list, through the pieces the Rules page shares (`wiki/rulesBrowse.jsx`).
 *
 * The prep page owns its address, so the browse state is held here
 * (`useRulesBrowse({memory: true})`) and the drawer never changes the URL. The
 * system's filters are always folded behind "Filters (N)": the drawer is narrow
 * at any window width. A row is the drawer's own (its title previews, Insert
 * inserts), drawn by `Lookup` and handed in as `renderRow`.
 *
 * **Creatures start at the party's range (D315)**, as the ordinary level (or CR)
 * filter, set, so it is cleared the ordinary way:
 *   - PF2e: the party's level -2 to +3, on the creature level;
 *   - 5e: challenge rating from a quarter of the party's level to its level +2,
 *     on `f_cr` (CR replaces level there).
 * The party's level is the average of the active player characters' sheet
 * levels, rounded. With no characters, or no level on any of them, a kind opens
 * with no preset and the head says nothing of a party.
 */

import { useEffect, useRef, useState } from "react";
import { Busy, InlineError } from "../../../ui/index.js";
import { fetchCampaign, fetchMembers } from "../../../api/campaigns.js";
import { fetchRuleKinds, fetchRulesFilters, fetchRulesPage } from "../../../api/contentPacks.js";
import { fetchSheet } from "../../../api/sheets.js";
import { KindOpen, KindsGrid, useRulesBrowse } from "../../wiki/rulesBrowse.jsx";

const levelOf = (sheet) => {
  const v = sheet?.values?.level ?? sheet?.data?.level;
  return typeof v === "number" && Number.isFinite(v) ? v : null;
};

/** `{count, level}` of the campaign's active player characters, or null when no level is known. */
async function partyOf(campaignId) {
  const members = await fetchMembers(campaignId);
  const list = Array.isArray(members) ? members : (members?.items ?? []);
  const entries = list
    .filter((m) => m.role === "player")
    .flatMap((m) => m.characters ?? [])
    .filter((c) => c.is_active && c.lore_entry_id);
  const levels = (
    await Promise.all(entries.map((c) => fetchSheet(campaignId, c.lore_entry_id).then(levelOf, () => null)))
  ).filter((n) => n != null);
  if (!levels.length) return null;
  return { count: levels.length, level: Math.round(levels.reduce((a, b) => a + b, 0) / levels.length) };
}

/** The params a kind opens with for this party, or null. Only creatures have one. */
export function partyPreset(systemKey, kind, party) {
  if (kind !== "creature" || !party) return null;
  const L = party.level;
  if (systemKey === "pf2e") return { lvlmin: L - 2, lvlmax: L + 3 };
  if (systemKey === "dnd5e") return { f_cr: `${L / 4}..${L + 2}` };
  return null;
}

function useSetup(campaignId) {
  const [setup, setSetup] = useState({ status: "busy", systemKey: null, party: null });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let gone = false;
    (async () => {
      try {
        const [campaign, party] = await Promise.all([
          fetchCampaign(campaignId),
          partyOf(campaignId).catch(() => null),
        ]);
        if (!gone) setSetup({ status: "done", systemKey: campaign?.game_system_ref?.key ?? null, party });
      } catch {
        if (!gone) setSetup({ status: "failed", systemKey: null, party: null });
      }
    })();
    return () => {
      gone = true;
    };
  }, [campaignId, attempt]);
  return { ...setup, retry: () => setAttempt((n) => n + 1) };
}

export function DrawerBrowse({ campaignId, renderRow }) {
  const setup = useSetup(campaignId);
  const { systemKey, party } = setup;
  const ready = setup.status === "done" && Boolean(systemKey);
  const browse = useRulesBrowse({
    enabled: ready,
    memory: true,
    scope: `${systemKey}|${campaignId}`,
    fetchKinds: (signal) => fetchRuleKinds(systemKey, campaignId, { signal }),
    fetchPage: ({ signal, ...args }) => fetchRulesPage(systemKey, campaignId, { ...args, signal }),
    fetchFilters: ({ signal, ...args }) => fetchRulesFilters(systemKey, campaignId, { ...args, signal }),
  });
  const { kind } = browse;
  const root = useRef(null);

  // Focus follows the move: into a kind, onto its heading; back out, onto its tile.
  const lastKind = useRef(null);
  useEffect(() => {
    if (kind === lastKind.current) return;
    const left = lastKind.current;
    lastKind.current = kind;
    if (kind) browse.kindOpen.headingRef.current?.focus();
    else if (left) root.current?.querySelector(`[data-kind="${left}"]`)?.focus();
  });

  if (setup.status === "busy") return <Busy>Loading the rules…</Busy>;
  if (setup.status === "failed")
    return <InlineError onRetry={setup.retry}>The rules did not load.</InlineError>;
  if (!systemKey) return <p className="muted">No rules are loaded for this campaign.</p>;

  // The party's note shows while its range is still what is set.
  const preset = partyPreset(systemKey, kind, party);
  const { lvlMin, lvlMax } = browse.kindOpen.filters;
  const stillSet =
    preset &&
    (preset.f_cr != null
      ? browse.kindOpen.fvals.cr === preset.f_cr
      : lvlMin === preset.lvlmin && lvlMax === preset.lvlmax);
  const note = stillSet ? `for a party of ${party.count} at level ${party.level}` : null;

  return (
    <div ref={root} className="drawerbrowse">
      {kind ? (
        <KindOpen
          {...browse.kindOpen}
          alwaysFold
          renderRow={renderRow}
          onBack={browse.closeKind}
          note={note}
        />
      ) : (
        <>
          <KindsGrid
            kinds={browse.kinds}
            gm
            heading={null}
            onRetry={browse.retryKinds}
            onOpen={(k) => browse.openKind(k, partyPreset(systemKey, k, party) ?? {})}
          />
          {browse.kinds.status === "done" && !(browse.kinds.data?.kinds ?? []).length && (
            <p className="muted">No rules are loaded for this campaign.</p>
          )}
        </>
      )}
    </div>
  );
}
