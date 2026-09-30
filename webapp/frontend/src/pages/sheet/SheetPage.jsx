/**
 * SheetPage — a character's (or a creature's) sheet, read (lane 11 PR 9, #737;
 * contract §3.9). Editing is PR 10's, the hot half PR 11's; this page draws what
 * the server sends this reader and says so when it is not theirs to change.
 *
 * Reached from the article's "Open the sheet": `/campaigns/:id/wiki/:entryId/sheet`,
 * one page of the sheet at a time (`?page=`), each page also a row under the
 * person in the Contents (`useDeclareCampaign`'s `sheet`), so the phone's
 * Contents sheet is where the pages are.
 *
 * What it loads, and why in this order: the page (its title and kind are
 * there before the sheet is), then the sheet (route #3) and its definition
 * (route #1, immutable for its digest). A sheet that would not load leaves the
 * title and the way back on screen, with Try again.
 *
 * Nothing here computes a sheet. `values` and `derivations` are the server's;
 * the JS evaluator is for PR 10's live editing. The one thing read here is a
 * page's own `when` (does the Spells page exist), in `model.js`.
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { Banner, Busy, Button, Doc, Menu, MenuGroup, MenuItem, useAsync } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useDeclareCampaign } from "../../components/CampaignContext.jsx";
import { fetchLoreEntry, fetchMembers } from "../../api/campaigns.js";
import { fetchSheet, fetchSheetDefinition, sheetExportUrl } from "../../api/sheets.js";
import { groupOfType } from "../../wiki/entryGroups.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import {
  EXPORT_THE_SHEET,
  LOADING_THE_SHEET,
  OPEN_THE_PAGE,
  PRINT_THE_SHEET,
  QUEST_BOARD_JSON,
  SHEET_WOULD_NOT_LOAD,
  WIKI,
} from "../../vocabulary.js";
import { SheetPageBody } from "./SheetBody.jsx";
import { grouped, makeModel, rowName, visiblePages } from "./model.js";
import "./Sheet.css";

/** The page kinds that carry a sheet: a person is a character, the rest of the cast a creature. */
const SHEET_KINDS = new Set(["player_character", "npc", "creature"]);

const possessive = (name) => `${name}’s`;

/* ── The header: who this is ──────────────────────────────────────────────── */

/** "Rogue (Thief) · Human (Versatile) · Sailor · Level 6, 340/1,000 XP · Medium · played by Priya". */
export function identityLine(model, playedBy) {
  const entryName = (field) => {
    const row = model.entriesOf(field)[0];
    return row ? rowName(row) : null;
  };
  const pick = (path) => {
    const spec = model.spec(path);
    if (!spec) return null;
    if (spec.type === "entries") return entryName(path);
    const v = model.value(path);
    return typeof v === "string" && v ? v : null;
  };
  const withNote = (main, note) => (main && note ? `${main} (${note})` : main);
  const subclass = pick("class.subclass") ?? model.entriesOf("class")[0]?.fields?.subclass ?? null;
  const parts = [
    withNote(pick("class"), subclass),
    withNote(pick("ancestry") ?? pick("species"), pick("heritage")),
    pick("background"),
  ];
  const level = model.value("level");
  if (typeof level === "number") {
    const now = model.value("xp.current");
    const next = model.value("xp.next");
    parts.push(
      typeof now === "number" && typeof next === "number"
        ? `Level ${level}, ${grouped(now)}/${grouped(next)} XP`
        : `Level ${level}`,
    );
  }
  parts.push(pick("size"), pick("alignment"), pick("deity"));
  if (playedBy) parts.push(`played by ${playedBy}`);
  return parts.filter(Boolean).join(" · ");
}

function playedByOf(members, entryId) {
  for (const m of members ?? []) {
    if ((m.characters ?? []).some((c) => c.lore_entry_id === entryId)) return m.display_name;
    if (m.character_lore_entry_id === entryId) return m.display_name;
  }
  return null;
}

/** Quest Board JSON: the server sends it as an attachment, so this is a click on a link. */
function download(url) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function Actions({ campaignId, entryId, sheetId, onPrint }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="row-wrap cs__acts">
      <Link className="btn btn--ghost btn--sm" to={`/campaigns/${campaignId}/wiki/${entryId}`}>
        {OPEN_THE_PAGE}
      </Link>
      <Menu
        open={open}
        onOpen={() => setOpen(true)}
        onClose={() => setOpen(false)}
        label="Export the sheet"
        trigger={({ ref, props }) => (
          <button type="button" ref={ref} className="btn btn--ghost btn--sm" {...props}>
            {EXPORT_THE_SHEET}
          </button>
        )}
      >
        <MenuGroup last>
          <MenuItem onSelect={() => download(sheetExportUrl(campaignId, sheetId))}>{QUEST_BOARD_JSON}</MenuItem>
          <MenuItem onSelect={onPrint}>{PRINT_THE_SHEET}</MenuItem>
        </MenuGroup>
      </Menu>
    </span>
  );
}

/* ── The foot: the game's printed reminders and where the rules came from ─── */

function Foot({ definition, notices }) {
  const reminders = definition?.reminders ?? [];
  const texts = (notices ?? []).map((n) => n.text).filter(Boolean);
  if (!reminders.length && !texts.length) return null;
  return (
    <footer className="cs__foot">
      {reminders.length > 0 && (
        <section aria-label="Reminders" className="cs__rems">
          {reminders.map((r) => (
            <p key={r.title} className="rem">
              <b>{r.title}.</b> {r.text}
            </p>
          ))}
        </section>
      )}
      {texts.map((t) => (
        <p key={t} className="rem">
          {t}
        </p>
      ))}
    </footer>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function SheetPage() {
  const { id: campaignId, entryId } = useParams();
  const [search] = useSearchParams();
  const { user } = useAuth();

  const entryLoad = useAsync(() => fetchLoreEntry(campaignId, entryId));
  const { run: runEntry } = entryLoad;
  useEffect(() => {
    runEntry();
  }, [runEntry, campaignId, entryId]);
  const entry = entryLoad.status === "done" ? entryLoad.result.entry : null;
  const hasSheet = Boolean(entry?.sheet);

  const sheetLoad = useAsync(async () => {
    const sheet = await fetchSheet(campaignId, entryId);
    const found = await fetchSheetDefinition(sheet.definition.id, sheet.definition.digest);
    return { sheet, definition: found.definition };
  });
  const { run: runSheet } = sheetLoad;
  useEffect(() => {
    if (hasSheet) runSheet();
  }, [hasSheet, runSheet, campaignId, entryId]);

  // Who plays them: only a person's sheet has a player, and only the page's
  // own answer says so; a failure here only means the header says less.
  const isCharacter = entry?.entry_type === "player_character";
  const membersLoad = useAsync(() => fetchMembers(campaignId));
  const { run: runMembers } = membersLoad;
  useEffect(() => {
    if (isCharacter) runMembers();
  }, [isCharacter, runMembers, campaignId]);
  const playedBy = isCharacter && membersLoad.status === "done" ? playedByOf(membersLoad.result, entryId) : null;

  const model = useMemo(
    () => (sheetLoad.status === "done" ? makeModel(sheetLoad.result.sheet, sheetLoad.result.definition) : null),
    [sheetLoad.status, sheetLoad.result],
  );
  const pages = useMemo(() => (model ? visiblePages(model) : []), [model]);
  const wanted = search.get("page");
  const current = pages.find((p) => p.id === wanted) ?? pages[0] ?? null;

  const title = entry?.title ?? "";
  const group = entry ? (groupOfType(entry.entry_type) ?? "Lore") : null;
  const sheetName = model?.value("name");
  const heading = typeof sheetName === "string" && sheetName ? sheetName : title;

  // The pages under the person in the Contents, once there are pages to name.
  useDeclareCampaign(
    campaignId,
    null,
    entry
      ? {
          entryId,
          title: heading,
          group,
          page: current?.id ?? "",
          // One page is no list to choose from; and before the sheet is here there
          // is none yet, but the crumb and the rail already know where this is.
          pages: pages.length > 1 ? pages.map((p) => ({ id: p.id, label: p.page })) : [],
        }
      : null,
  );

  // Print the sheet: all of its pages, on paper. They are drawn one at a time
  // on screen, so the rest are put on the page for the length of the print.
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    if (!printing) return undefined;
    document.body.classList.add("printing-sheet");
    const done = () => setPrinting(false);
    window.addEventListener("afterprint", done, { once: true });
    const t = setTimeout(() => window.print(), 0);
    return () => {
      clearTimeout(t);
      window.removeEventListener("afterprint", done);
      document.body.classList.remove("printing-sheet");
    };
  }, [printing]);

  const label = group ? `The wiki · ${group} · ${heading} · Sheet` : WIKI;
  const shell = "qb qb-wiki charsheet";

  if (entryLoad.status === "idle" || entryLoad.busy) {
    return (
      <Doc className={shell} label={WIKI}>
        <Busy>{LOADING_THE_SHEET}</Busy>
      </Doc>
    );
  }

  if (entryLoad.failed) {
    const status = entryLoad.error?.status;
    if (status === 403) {
      return (
        <Doc className={shell} label={WIKI} title="This page isn't shared with you">
          <p className="muted">You don't have a way to see this page.</p>
          <Link className="btn" to={`/campaigns/${campaignId}/wiki`}>
            Back to the wiki
          </Link>
        </Doc>
      );
    }
    if (status === 404) {
      return (
        <Doc className={shell} label={WIKI} title="This page isn't here">
          <p className="muted">It may have been deleted or never existed.</p>
          <Link className="btn" to={`/campaigns/${campaignId}/wiki`}>
            Back to the wiki
          </Link>
        </Doc>
      );
    }
    return (
      <Doc className={shell} label={WIKI}>
        <Banner kind="warn" title={SHEET_WOULD_NOT_LOAD} actions={<Button onClick={entryLoad.retry}>Try again</Button>}>
          The page is still here. Try again in a moment.
        </Banner>
      </Doc>
    );
  }

  const pageUrl = `/campaigns/${campaignId}/wiki/${entryId}`;

  // A kind with no sheet (IS-426): a place, a group, a thing.
  if (!entry.sheet && !SHEET_KINDS.has(entry.entry_type)) {
    const kind = (ENTRY_TYPE_LABELS[entry.entry_type] ?? entry.entry_type).toLowerCase();
    return (
      <Doc className={shell} label={`The wiki · ${group} · ${title}`} title={title}>
        <p className="muted">
          {/^[aeiou]/.test(kind) ? "An" : "A"} {kind} has no sheet: a person or a creature does. Its numbers are facts in the margin.
        </p>
        <Link className="btn btn--ghost btn--sm cs__back" to={pageUrl}>
          {OPEN_THE_PAGE}
        </Link>
      </Doc>
    );
  }

  // A person or a creature whose page has no sheet yet ("Make a sheet" is PR 10's).
  if (!entry.sheet) {
    return (
      <Doc className={shell} label={label} title={title}>
        <p className="muted">This page has no sheet yet.</p>
        <Link className="btn btn--ghost btn--sm cs__back" to={pageUrl}>
          {OPEN_THE_PAGE}
        </Link>
      </Doc>
    );
  }

  if (sheetLoad.status === "idle" || sheetLoad.busy) {
    return (
      <Doc className={shell} label={label} title={title}>
        <Busy>{LOADING_THE_SHEET}</Busy>
      </Doc>
    );
  }

  if (sheetLoad.failed || !model) {
    return (
      <Doc className={shell} label={label} title={title}>
        <Banner kind="warn" title={SHEET_WOULD_NOT_LOAD} actions={<Button onClick={sheetLoad.retry}>Try again</Button>}>
          The page is still here. Try again in a moment.
        </Banner>
        <Link className="btn btn--ghost btn--sm cs__back" to={pageUrl}>
          {OPEN_THE_PAGE}
        </Link>
      </Doc>
    );
  }

  const { sheet, definition } = sheetLoad.result;
  const canEdit = Boolean(sheet.access?.can_edit);
  const pageEditUrl = entry.can_edit ? `${pageUrl}/edit` : null;
  const identity = identityLine(model, playedBy);

  return (
    <Doc className={shell} label={label}>
      <div className="cs__titlerow">
        <h1>{heading}</h1>
        {/* The save state goes here in PR 10; a sheet that cannot be changed has none. */}
        <Actions campaignId={campaignId} entryId={entryId} sheetId={sheet.id} onPrint={() => setPrinting(true)} />
      </div>
      {identity && <p className="doc__lead">{identity}</p>}
      <div className="cs">
        {!canEdit && (
          <Banner icon="lock" title={`${possessive(playedBy ?? heading)} sheet`}>
            {sheet.entity_kind === "character"
              ? `You can read what the party sees. ${possessive(heading)} player and the GM change it.`
              : "You can read what the party sees. The GM changes it."}
          </Banner>
        )}

        {pages.length > 1 && (
          <nav aria-label="Pages of the sheet" className="cs__pages">
            <ul className="wiz">
              {pages.map((p) => (
                <li key={p.id} className={p.id === current?.id ? "is-on" : undefined}>
                  <Link to={`?page=${p.id}`} aria-current={p.id === current?.id ? "page" : undefined} replace>
                    {p.page}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        )}

        {printing
          ? pages.map((p) => (
              <SheetPageBody key={p.id} model={model} page={p} me={user?.id ?? null} pageEditUrl={null} playedBy={playedBy} headed />
            ))
          : current && <SheetPageBody model={model} page={current} me={user?.id ?? null} pageEditUrl={pageEditUrl} playedBy={playedBy} />}

        <Foot definition={definition} notices={sheet.notices} />
      </div>
    </Doc>
  );
}
