/**
 * ADMIN-11 · Content packs, instance scope (AD-102 to AD-128, AD-149, AD-150,
 * AD-151, IS-180 to IS-183, IS-185, CA-110).
 *
 * The list, a row and the load form are `contentPacksShared.jsx`'s — lane 3
 * built them fresh in the kit for CAMP-15 (`CampaignSettingsPacks.jsx`), whose
 * header said "when lane 9 rebuilds Admin it can take this one". Taken, not
 * copied: `campaignId` is `null` here, which is what tells the shared list and
 * `runImport` to use the instance route family instead of one campaign's own.
 *
 * **What the instance view adds over the campaign one:**
 *  - **Starter packs** (AD-149, AD-150) — packs built from redistributable
 *    sources and published with a Quest Board release, nothing bundled in the
 *    image. Its own affirmation, separate from the load form's: adding a
 *    starter is a different claim ("this is one of Quest Board's own"), not
 *    the "I have the right to load this" a self-supplied file or address makes.
 *  - **AD-120's own words** for "who can look things up in it" — "Only GMs" /
 *    "Every member" rather than a campaign's "GM only" / "Everyone here" —
 *    and the *other* default: an instance pack starts at every member, the
 *    same fallback the server applies when a request omits it
 *    (`content_packs.py`'s instance import).
 *  - **Sheet definitions** (IS-430, lane 11 PR 14; `packSheets.jsx`) — every
 *    definition on the instance (route #21), each pack's own on its row, and
 *    the load form's validator report (shared, so a campaign's pack shows its
 *    "not used" note too).
 *
 * **AD-151, already the server's.** A pack turned off through a content
 * notice's own actions (ADMIN-13, `notice_service.apply_actions`) gets a
 * `status_detail` naming the notice and the affirmation the importer actually
 * made — the shared `PackRow` already shows `status_detail` on a disabled
 * pack verbatim, so there is nothing further to build here: the free-text
 * reason on this page's own Turn off is unchanged, and the notice-driven one
 * arrives the same way a direct disable's does.
 */

import { useEffect, useState } from "react";
import { Banner, Busy, Button, Check, Icon, InlineError, Section, SectionBoundary, useAsync } from "../../ui/index.js";
import {
  affirmationFromError,
  fetchAffirmation,
  importStarter,
  listPacks,
  listStarters,
} from "../../api/contentPacks.js";
import { fetchAdminUsers } from "../../api/auth.js";
import { fetchGameSystems } from "../../api/gameSystems.js";
import { fetchAdminSheetDefinitions } from "../../api/sheets.js";
import { SHEET_DEFINITIONS } from "../../vocabulary.js";
import { INSTANCE_WHO, Loaded, LoadOne } from "../contentPacksShared.jsx";
import { DefinitionsTable, PackDefinitions } from "../packSheets.jsx";
import { AdminDoc } from "./AdminDoc.jsx";

/** A starter's own affirmation and its per-row Add — a separate claim from the
 *  load form's ("this is one of Quest Board's own" rather than "I have the
 *  right to load this"), so it keeps its own checkbox and its own re-arm. */
function StarterPacks({ onLoaded }) {
  const starters = useAsync(listStarters, { immediate: true });
  const first = useAsync(fetchAffirmation, { immediate: true });
  const [reworded, setReworded] = useState(null);
  const affirmation = reworded ?? (first.status === "done" ? first.result : null);
  const [affirmed, setAffirmed] = useState(false);
  const [busyKey, setBusyKey] = useState(null);
  const [outcome, setOutcome] = useState(null);
  const [error, setError] = useState(null);

  const rows = starters.status === "done" ? (starters.result ?? []) : [];

  const add = async (starter) => {
    setBusyKey(starter.key);
    setError(null);
    setOutcome(null);
    try {
      const result = await importStarter(starter.key, { affirmed: true, affirmationVersion: affirmation?.version });
      setOutcome({ name: result.pack?.name ?? starter.name, mode: result.mode, warnings: result.warnings ?? [] });
      setAffirmed(false);
      onLoaded();
    } catch (err) {
      const fresh = affirmationFromError(err);
      if (fresh) {
        setReworded({ version: fresh.version, text: fresh.text, changed: true });
        setAffirmed(false);
      } else {
        setError(err.message || "Quest Board couldn’t add it. Nothing changed. Try again.");
      }
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <SectionBoundary name="Starter packs">
      <Section title={<><Icon name="add" /> Starter packs</>}>
        <p className="muted" style={{ marginTop: 0 }}>
          Packs built from sources whose license permits redistribution, published with a Quest Board release.
          Nothing is bundled in the image.
        </p>
        {starters.failed ? (
          <InlineError onRetry={starters.retry}>Quest Board couldn’t load the starter packs.</InlineError>
        ) : starters.status !== "done" ? (
          <Busy>Loading the starter packs…</Busy>
        ) : rows.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>No starter packs are available yet.</p>
        ) : (
          <>
            {first.failed && !reworded ? (
              <InlineError onRetry={first.retry}>
                Quest Board couldn’t load the affirmation, so nothing can be added yet.
              </InlineError>
            ) : !affirmation ? (
              <Busy>Loading the affirmation…</Busy>
            ) : (
              <>
                {reworded?.changed && (
                  <p className="form__err">
                    <Icon name="warning" /> The wording changed while this page was open. Read it again and tick it
                    again. Nothing was added.
                  </p>
                )}
                <Check
                  label="I affirm the statement above"
                  hint={
                    <>
                      <span data-testid="starter-affirmation-text">{affirmation.text}</span>{" "}
                      <span className="faint">(version {affirmation.version})</span>
                    </>
                  }
                  checked={affirmed}
                  disabled={Boolean(busyKey)}
                  onChange={setAffirmed}
                />
              </>
            )}
            {error && <InlineError>{error}</InlineError>}
            <ul className="pks" style={{ marginTop: "var(--sp-3)" }}>
              {rows.map((starter) => (
                <li key={starter.key} className="pk" data-testid="starter-row">
                  <div className="pk__main">
                    <div className="pk__top">
                      <span className="pk__name">{starter.name}</span>
                    </div>
                    <div className="pk__meta">
                      {starter.system_key}
                      {starter.licence?.name ? ` · ${starter.licence.name}` : ""}
                    </div>
                    {starter.description && <div className="pk__detail">{starter.description}</div>}
                  </div>
                  <div className="pk__acts">
                    <Button
                      variant="ghost"
                      size="sm"
                      busy={busyKey === starter.key}
                      why={!affirmed || !affirmation ? "Tick the affirmation first." : undefined}
                      onClick={() => add(starter)}
                    >
                      Add
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
            {outcome && (
              <Banner kind="quiet" title={outcome.mode === "queued" ? `${outcome.name} is loading in the background` : `${outcome.name} is in`}>
                {outcome.mode === "queued"
                  ? "It can take a few minutes. It shows in the list above as it goes."
                  : "Ready to look up at every campaign that loads it."}
              </Banner>
            )}
          </>
        )}
      </Section>
    </SectionBoundary>
  );
}

export default function AdminPacks() {
  // Who imported a pack (#553): the pack API returns `imported_by` as a bare
  // id, and this page has every account on the instance in hand — the same
  // trade the legacy page made.
  const [names, setNames] = useState({});

  const list = useAsync(() => listPacks({ scope: "instance" }), { immediate: true });
  const systems = useAsync(fetchGameSystems, { immediate: true });
  // IS-430: every sheet definition, built in or from a pack (route #21).
  const definitions = useAsync(fetchAdminSheetDefinitions, { immediate: true });
  const definitionList = definitions.status === "done" ? (definitions.result ?? []) : [];
  const reload = () => {
    list.retry();
    definitions.retry();
  };

  useEffect(() => {
    let alive = true;
    fetchAdminUsers()
      .then((users) => {
        if (alive) setNames(Object.fromEntries(users.map((u) => [u.id, u.effective_display_name])));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  const systemList = systems.status === "done" ? (systems.result ?? []) : [];
  const systemName = (key) => {
    if (!key) return null;
    const s = systemList.find((x) => x.key === key);
    return s ? s.short_name || s.name : key;
  };

  return (
    <AdminDoc
      section="Content packs"
      lead="Rules and bestiary content every campaign on this instance can search, for the game system it belongs to."
    >
      <SectionBoundary name="Loaded here">
        <Section first title={<><Icon name="rules" /> Loaded here</>}>
          <Loaded
            campaignId={null}
            admin
            systemName={systemName}
            names={names}
            list={list}
            reload={reload}
            extra={(pack) => <PackDefinitions definitions={definitionList.filter((d) => d.pack?.id === pack.id)} />}
          />
        </Section>
      </SectionBoundary>
      <SectionBoundary name={SHEET_DEFINITIONS}>
        <Section title={<><Icon name="lore" /> {SHEET_DEFINITIONS}</>}>
          {definitions.failed ? (
            <InlineError onRetry={definitions.retry}>Quest Board couldn’t load the sheet definitions.</InlineError>
          ) : definitions.status !== "done" ? (
            <Busy>Loading the sheet definitions…</Busy>
          ) : definitionList.length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              No sheet definitions yet.
            </p>
          ) : (
            <DefinitionsTable definitions={definitionList} systemName={systemName} />
          )}
        </Section>
      </SectionBoundary>
      <SectionBoundary name="Load one">
        <Section title={<><Icon name="add" /> Load one</>}>
          <LoadOne campaignId={null} systems={systemList} onLoaded={reload} whoOptions={INSTANCE_WHO} defaultWho="members" />
        </Section>
      </SectionBoundary>
      <StarterPacks onLoaded={reload} />
    </AdminDoc>
  );
}
