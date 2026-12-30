/**
 * SheetPage — a character's (or a creature's) sheet (lane 11 PR 9, #737;
 * contract §3.9), read, and since PR 10 edited: "Edit" for anyone the server
 * says may (`access.can_edit`). Since PR 11 the hot half is changed here too —
 * hit points, tracks, conditions, Cast, Rest… — by whoever the server says may
 * (`access.can_rest`: the character's player, the GM), with no version, and
 * the page keeps asking whether it moved elsewhere (`hot.js`).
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
 * `values` and `derivations` are the server's. While the sheet is edited the
 * JS evaluator works out what the draft changes (`live.js`) so a derived
 * number moves as it is typed; the next save's answer replaces it. The one
 * thing read here on its own is a page's own `when` (does the Spells page
 * exist), in `model.js`.
 *
 * Editing saves itself (`useSheetEditor`, D40): the header says where the
 * sheet stands, and there is no Save button.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  InlineError,
  Icon,
  Menu,
  MenuGroup,
  MenuItem,
  SaveState,
  useAsync,
} from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";
import { useCampaignRules, useCampaignSystemKey, useIsGm } from "../../hooks/useCampaignRole.js";
import { useDeclareCampaign } from "../../components/CampaignContext.jsx";
import { fetchLoreEntry, fetchMembers } from "../../api/campaigns.js";
import {
  applySheetUpgrade,
  fetchSheet,
  fetchSheetDefinition,
  offerLevel,
  restoreSheetVersion,
  sheetExportUrl,
  takeLevelBack,
} from "../../api/sheets.js";
import { groupOfType } from "../../wiki/entryGroups.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { agoText, firstName } from "../discussions/talk.js";
import { useRoster } from "../discussions/useTalk.js";
import { focusIfLost } from "../../utils/focusSoon.js";
import {
  CARRY_ON_WITH,
  DONE_EDITING,
  EDIT_THE_SHEET,
  LEVEL_UP,
  LOADING_THE_SHEET,
  MAKE_A_BLOCK,
  NOT_YET,
  OPEN_THE_PAGE,
  PRINT_THE_SHEET,
  REST,
  SHEET_WOULD_NOT_LOAD,
  TAKE_IT_BACK,
  VERSIONS,
  WIKI,
  convertIntoMenu,
  letLevelUp,
  levelIsWaiting,
  levelIsWaitingFor,
  updatedToVersion,
} from "../../vocabulary.js";
import { SheetPageBody, pageHasGroups } from "./SheetBody.jsx";
import { ConflictPanel } from "./ConflictPanel.jsx";
import { HotStatus } from "./HotStatus.jsx";
import { MakeSheetButton, SHEET_KINDS, mayMakeSheet } from "./MakeSheet.jsx";
import { Versions } from "./Versions.jsx";
import { UpdateToVersion } from "./UpdateToVersion.jsx";
import { makeEd } from "./ed.js";
import { lockTest } from "./locks.js";
import { grouped, makeModel, rowName, visiblePages } from "./model.js";
import { useSheetEditor } from "./useSheetEditor.js";
import { restsOf, useHotHalf } from "./hot.js";
import { RestDialog } from "./RestDialog.jsx";
import { AddFromContent } from "./AddFromContent.jsx";
import { ProjectModal } from "./ProjectModal.jsx";
import { ConvertDraft, ConvertNotice, useConvertOffer } from "./ConvertSheet.jsx";
import { IMPORT_FROM_PATHBUILDER, ImportPathbuilder } from "./ImportPathbuilder.jsx";
import { FoundryStrip, useFoundrySheet } from "./FoundryStrip.jsx";
import { LedgerItems, SuggestedUpdates } from "../../components/SuggestedUpdates.jsx";
import "../../ui/Tabs/Tabs.css";
import "../../components/session/session.css";
import "./Sheet.css";


/* ── The header: who this is ──────────────────────────────────────────────── */

/** "Rogue (Thief) · Human (Versatile) · Sailor · Level 6, 340/1,000 XP · Medium · played by Priya". */
export function identityLine(model, playedBy, { xp = true } = {}) {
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
    // Honey Heist: "Washed-up Grizzly · Muscle", the bear the game rolls up.
    [pick("descriptor"), pick("kind")].filter(Boolean).join(" ") || null,
    pick("role"),
  ];
  const level = model.value("level");
  if (typeof level === "number") {
    const now = model.value("xp.current");
    const next = model.value("xp.next");
    // A campaign that levels by milestones has no XP to show (D204).
    parts.push(
      xp && typeof now === "number" && typeof next === "number"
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

/** "level 6, AC 23, HP 68": what Make a block starts from (IS-421). */
function blockSummary(model) {
  if (!model) return "";
  const first = (...paths) => paths.map((p) => model.value(p)).find((v) => typeof v === "number");
  const parts = [];
  const level = first("level");
  const ac = first("ac", "ac.total");
  const hp = first("hp.max");
  if (level !== undefined) parts.push(`level ${level}`);
  if (ac !== undefined) parts.push(`AC ${ac}`);
  if (hp !== undefined) parts.push(`HP ${hp}`);
  return parts.join(", ");
}

/** Wayside Table JSON: the server sends it as an attachment, so this is a click on a link. */
function download(url) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function Actions({ campaignId, entryId, sheetId, onPrint, canEdit, editing, editPrimary = true, onEdit, onDone, doneBusy, onVersions, onRest, onProject, convertTo, onConvert, onImport }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  return (
    <>
      {canEdit &&
        (editing ? (
          <Button variant="primary" size="sm" busy={doneBusy} onClick={onDone}>
            {DONE_EDITING}
          </Button>
        ) : (
          <Button variant={editPrimary ? "primary" : "default"} size="sm" onClick={onEdit}>
            {EDIT_THE_SHEET}
          </Button>
        ))}
      {onRest && (
        <Button variant="ghost" size="sm" aria-haspopup="dialog" onClick={onRest}>
          {REST}
        </Button>
      )}
      <Menu
        open={open}
        onOpen={() => setOpen(true)}
        onClose={() => setOpen(false)}
        label="More"
        align="right"
        trigger={({ ref, props }) => (
          <button type="button" ref={ref} className="btn btn--sm" {...props}>
            More
          </button>
        )}
      >
        <MenuGroup>
          <MenuItem onSelect={() => navigate(`/campaigns/${campaignId}/wiki/${entryId}`)}>{OPEN_THE_PAGE}</MenuItem>
          {canEdit && <MenuItem onSelect={onVersions}>{VERSIONS}</MenuItem>}
        </MenuGroup>
        <MenuGroup last={!onProject && !convertTo}>
          <MenuItem onSelect={() => download(sheetExportUrl(campaignId, sheetId))}>Export as Wayside Table JSON</MenuItem>
          <MenuItem onSelect={onPrint}>{PRINT_THE_SHEET}</MenuItem>
          {onImport && <MenuItem onSelect={onImport}>{IMPORT_FROM_PATHBUILDER}…</MenuItem>}
        </MenuGroup>
        {(onProject || convertTo) && (
          <MenuGroup last>
            {onProject && <MenuItem onSelect={onProject}>{MAKE_A_BLOCK}</MenuItem>}
            {convertTo && <MenuItem onSelect={onConvert}>{convertIntoMenu(convertTo)}</MenuItem>}
          </MenuGroup>
        )}
      </Menu>
    </>
  );
}

/* ── Level n is waiting (IS-437, D204) ────────────────────────────────────── */

const notYetKey = (sheetId, level) => `qb.level.notyet.${sheetId}.${level}`;
function readNotYet(key) {
  try {
    return window.localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

/**
 * The header's level: "Level 7 is waiting" with Level up and Not yet, once the
 * ledger's XP reaches the next level; a GM's plain Level up at any time (a
 * milestone campaign's GM says when). Not yet is remembered on this device for
 * that level; the Level up stays, quieter.
 *
 * A milestone campaign's GM has a second, quieter choice beside Level up
 * (D255, #1007): "Let Priya level up" marks the next level as waiting, and the
 * player then sees what an XP campaign's player sees at the threshold. Once it
 * is said the header reads "Level 4 is waiting for Priya", with Take it back.
 * The server says who may (`access.can_offer_level`); `offer` is the page's
 * `{ busy, give, takeBack }`.
 */
export function LevelCue({ sheet, to, playedBy = null, offer = null, children = null, off = false }) {
  const adv = sheet?.advancement ?? null;
  const next = adv?.next_level ?? null;
  const key = sheet && next ? notYetKey(sheet.id, next) : null;
  const [dismissed, setDismissed] = useState(null);
  const later = Boolean(key) && (dismissed === key || readNotYet(key));
  // `chip` is the title row's, `acts` the bar's, `primary` whether Level up is
  // the page's one primary action (Edit then steps back). The header passes a
  // render function to place the two; alone, both render in a line.
  let chip = null;
  let acts = null;
  let primary = false;
  if (!off && adv && next && sheet.access?.can_level) {
    if (offer && sheet.access?.can_offer_level) {
      const who = playedBy ? firstName(playedBy) : null;
      chip = adv.level_waiting ? (
        <Chip kind="on" icon="xp">
          {levelIsWaitingFor(next, who)}
        </Chip>
      ) : null;
      acts = (
        <>
          <Link className="btn btn--ghost btn--sm" to={to}>
            {LEVEL_UP}
          </Link>
          {adv.level_waiting ? (
            <Button variant="ghost" size="sm" busy={offer.busy} onClick={offer.takeBack}>
              {TAKE_IT_BACK}
            </Button>
          ) : (
            <Button variant="ghost" size="sm" busy={offer.busy} onClick={offer.give}>
              {letLevelUp(who)}
            </Button>
          )}
        </>
      );
    } else if (adv.level_waiting && !later) {
      primary = true;
      chip = (
        <Chip kind="on" icon="xp">
          {levelIsWaiting(next)}
        </Chip>
      );
      acts = (
        <>
          <Link className="btn btn--primary btn--sm" to={to}>
            {LEVEL_UP}
          </Link>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              try {
                window.localStorage.setItem(key, "1");
              } catch {
                // Not remembered: it asks again next time.
              }
              setDismissed(key);
            }}
          >
            {NOT_YET}
          </Button>
        </>
      );
    } else {
      acts = (
        <Link className="btn btn--ghost btn--sm" to={to}>
          {LEVEL_UP}
        </Link>
      );
    }
  }
  if (typeof children === "function") return children({ chip, acts, primary });
  if (!chip && !acts) return null;
  return (
    <span className="row-wrap cs__level">
      {chip}
      {acts}
    </span>
  );
}

/* ── The foot: the game's printed reminders and where the rules came from ─── */

function Foot({ definition, notices }) {
  const reminders = definition?.reminders ?? [];
  const texts = (notices ?? []).map((n) => n.text).filter(Boolean);
  if (!reminders.length && !texts.length) return null;
  // The rules are there to look up, not to read every time: closed until
  // opened. The licence notice stays outside it, always visible (CC BY 4.0
  // attribution has to be present and reachable).
  return (
    <footer className="cs__foot">
      {reminders.length > 0 && (
        <details className="cs__rules">
          <summary>Rules on this sheet</summary>
          <section aria-label="Reminders" className="cs__rems">
            {reminders.map((r) => (
              <p key={r.title} className="rem">
                <b>{r.title}.</b> {r.text}
              </p>
            ))}
          </section>
        </details>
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
  const { gm: isGm } = useIsGm(campaignId);
  const ai = useCampaignAi(campaignId);
  // Pathbuilder builds are Pathfinder 2e's: a page with no sheet yet offers it only there.
  const campaignSystem = useCampaignSystemKey(campaignId);
  // D&D 5e: the campaign's rules pick the 2014 or the 2024 sheet (#1513).
  const rules = useCampaignRules(campaignId);

  const entryLoad = useAsync(() => fetchLoreEntry(campaignId, entryId));
  const { run: runEntry } = entryLoad;
  useEffect(() => {
    runEntry();
  }, [runEntry, campaignId, entryId]);
  const entry = entryLoad.status === "done" ? entryLoad.result.entry : null;
  // A character still being started is carried on, not read (lane 11 PR 15).
  const starting = entry?.sheet?.status === "creating";
  const hasSheet = Boolean(entry?.sheet) && !starting;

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
  // own answer says so; a failure here only means the header says less. (A
  // player also needs it to know the page is theirs to make a sheet for.)
  const isCharacter = entry?.entry_type === "player_character";
  const membersLoad = useAsync(() => fetchMembers(campaignId));
  const { run: runMembers } = membersLoad;
  useEffect(() => {
    if (isCharacter) runMembers();
  }, [isCharacter, runMembers, campaignId]);
  const members = isCharacter && membersLoad.status === "done" ? membersLoad.result : null;
  const playedBy = isCharacter ? playedByOf(members, entryId) : null;

  // The sheet, as saved and as typed on (`live`): the server's until there is a draft.
  const loaded = sheetLoad.status === "done" ? sheetLoad.result : null;
  const definition = loaded?.definition ?? null;
  const editor = useSheetEditor({ campaignId, entryId, result: loaded });
  const canEdit = Boolean(editor.live?.access?.can_edit);
  const [editing, setEditing] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [seeing, setSeeing] = useState(false);
  const [showVersions, setShowVersions] = useState(false);
  const [resting, setResting] = useState(false);
  const [adding, setAdding] = useState(null);
  const [projecting, setProjecting] = useState(false);
  const [updatedTo, setUpdatedTo] = useState(null);
  // A sheet saved for another game than the campaign's may be converted (#958).
  const [converting, setConverting] = useState(false);
  const convertOffer = useConvertOffer(campaignId, entryId, editor.live);
  const [importing, setImporting] = useState(false);
  const [imported, setImported] = useState(null);
  const navigate = useNavigate();
  const roster = useRoster(editing && canEdit ? campaignId : null, user?.id ?? null);
  const save = editor.state.save;

  // The hot half: written at once, no version; asked after while the page is open.
  // A linked character's play state is Foundry's while a world is open: its
  // hot controls are read-only then, and say so (D369).
  const foundry = useFoundrySheet(campaignId, entryId, Boolean(editor.sheet));
  const foundryLocked = foundry.state?.controls_locked === true;
  const canRest = Boolean(editor.live?.access?.can_rest) && !foundryLocked;
  const hotHand = useHotHalf({
    campaignId,
    sheetId: editor.sheet?.id ?? null,
    rev: editor.sheet?.resources_rev ?? 0,
    onHot: editor.hot,
    onRefused: editor.hotRefused,
    onGone: runEntry,
    enabled: Boolean(editor.sheet),
  });
  const addFrom = useCallback((field) => setAdding({ field }), [setAdding]);

  // A milestone campaign's GM hands the next level to the player, or takes it
  // back (D255): no version, so the answer is the sheet with what is typed kept.
  const { adoptKeeping } = editor;
  const sheetIdNow = editor.sheet?.id ?? null;
  const levelOffer = useAsync(async (send) => {
    const fresh = await send(campaignId, sheetIdNow);
    adoptKeeping(fresh);
    return fresh;
  });
  const { run: runLevelOffer, reset: resetLevelOffer } = levelOffer;
  const offer = useMemo(
    () => ({
      busy: levelOffer.busy,
      give: () => runLevelOffer(offerLevel),
      takeBack: () => runLevelOffer(takeLevelBack),
    }),
    [levelOffer.busy, runLevelOffer],
  );

  // Done editing waits for the save it asked for, and stays if that did not land.
  if (leaving && editing) {
    if (!editor.dirty && save === "saved") {
      setEditing(false);
      setLeaving(false);
    } else if (save === "failed" || save === "conflict") {
      setLeaving(false);
    }
  }
  if (seeing && save !== "conflict") setSeeing(false);

  const model = useMemo(
    () =>
      editor.live && definition && !(definition.views?.sheet_editions && rules === undefined)
        ? makeModel(editor.live, definition, rules ?? null)
        : null,
    [editor.live, definition, rules],
  );
  // A reader who is not sent some fields is not offered a page with nothing left on it.
  const pages = useMemo(() => {
    if (!model) return [];
    const all = visiblePages(model);
    return model.withheld.size ? all.filter((p) => pageHasGroups(model, p)) : all;
  }, [model]);

  // The hot half's hand: what the GM locked is drawn locked for anyone else
  // (the server's `_locked_by`), so it cannot be pressed rather than refused.
  const lockedHere = model && !editor.live?.access?.can_lock ? lockTest(editor.live, definition) : null;
  const hot = canRest ? { ...hotHand, isLocked: (path) => Boolean(lockedHere?.(path)) } : null;
  const wanted = search.get("page");
  const current = pages.find((p) => p.id === wanted) ?? pages[0] ?? null;

  const ed = useMemo(
    () =>
      editing && canEdit && model
        ? makeEd({
            campaignId,
            sheet: editor.live,
            definition,
            state: editor.state,
            actions: {
              edit: editor.edit,
              setLock: editor.setLock,
              setAudience: editor.setAudience,
              editEntry: editor.editEntry,
              removeEntry: editor.removeEntry,
              addFrom,
            },
            roster,
          })
        : null,
    [
      editing,
      canEdit,
      model,
      campaignId,
      editor.live,
      definition,
      editor.state,
      editor.edit,
      editor.setLock,
      editor.setAudience,
      editor.editEntry,
      editor.removeEntry,
      addFrom,
      roster,
    ],
  );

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
          // A page with no sheet has no "Sheet" for the crumb to end on.
          has: Boolean(entry.sheet),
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
        <Doc className={shell} label={WIKI} title="This page isn’t shared with you">
          <p className="muted">You don’t have a way to see this page.</p>
          <Link className="btn" to={`/campaigns/${campaignId}/wiki`}>
            Back to the wiki
          </Link>
        </Doc>
      );
    }
    if (status === 404) {
      return (
        <Doc className={shell} label={WIKI} title="This page isn’t here">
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
          The page is still here.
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

  // Import from Pathbuilder (#958): a GM or the character's player, on a Pathfinder 2e
  // character's page, with a sheet that is theirs to change or with none yet.
  const importDialog = importing ? (
    <ImportPathbuilder
      campaignId={campaignId}
      entryId={entryId}
      onBeforeCommit={
        editor.sheet
          ? async () => {
              const { status, version } = await editor.flush();
              if (status === "failed" || status === "conflict") {
                throw new Error("What you typed is not saved yet. Save it first, then import.");
              }
              return version;
            }
          : undefined
      }
      onStale={editor.adoptKeeping}
      onImported={(answer) => {
        setImporting(false);
        setImported(answer.name || title);
        if (editor.sheet && answer.sheet) editor.adopt(answer.sheet);
        else runEntry();
      }}
      onClose={() => setImporting(false)}
    />
  ) : null;

  // A person or a creature whose page has no sheet yet: the GM makes one, and so
  // does the player of a character.
  if (!entry.sheet) {
    const mayMake = mayMakeSheet(entry, { isGm, members, userId: user?.id ?? null });
    return (
      <Doc className={shell} label={`The wiki · ${group} · ${title}`} title={title}>
        <p className="muted">This page has no sheet yet.</p>
        <div className="row-wrap">
          {mayMake && <MakeSheetButton campaignId={campaignId} entryId={entryId} variant="primary" onMade={() => runEntry()} />}
          {mayMake && isCharacter && campaignSystem === "pf2e" && (
            <Button aria-haspopup="dialog" onClick={() => setImporting(true)}>
              {IMPORT_FROM_PATHBUILDER}…
            </Button>
          )}
          <Link className="btn btn--ghost btn--sm cs__back" to={pageUrl}>
            {OPEN_THE_PAGE}
          </Link>
        </div>
        {importDialog}
      </Doc>
    );
  }

  // A character still being started: its steps are the way to it (Q7).
  if (starting) {
    const carryOn = entry.sheet.can_edit;
    return (
      <Doc className={shell} label={`The wiki · ${group} · ${title}`} title={title}>
        <p className="muted">{carryOn ? `${title} is still being started.` : `${title} is still being started by their player.`}</p>
        <div className="row-wrap">
          {carryOn && (
            <Link className="btn btn--primary" to={`/campaigns/${campaignId}/sheets/${entry.sheet.id}/start`}>
              {CARRY_ON_WITH} {title}
            </Link>
          )}
          <Link className="btn btn--ghost btn--sm cs__back" to={pageUrl}>
            {OPEN_THE_PAGE}
          </Link>
        </div>
      </Doc>
    );
  }

  if (sheetLoad.status === "idle" || sheetLoad.busy || (sheetLoad.status === "done" && !model)) {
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
          The page is still here.
        </Banner>
        <Link className="btn btn--ghost btn--sm cs__back" to={pageUrl}>
          {OPEN_THE_PAGE}
        </Link>
      </Doc>
    );
  }

  const sheet = editor.live;
  const mayImport = isCharacter && canEdit && entry.sheet?.system_key === "pf2e";
  const pageEditUrl = entry.can_edit ? `${pageUrl}/edit` : null;
  // A GM gets "played by" as the way to change it (#1121), so the line leaves it out for them.
  const gmPlayer = isGm && isCharacter && members !== null;
  const identity = identityLine(model, gmPlayer ? null : playedBy, { xp: sheet.advancement?.mode !== "milestone" });
  const gmLinks = [
    gmPlayer && (
      <Link key="player" to={`/campaigns/${campaignId}/members`}>
        {playedBy ? `played by ${playedBy}` : "Choose who plays them"}
      </Link>
    ),
    isGm && editing && (
      <Link key="sees" to={`${pageUrl}/edit`}>
        Who sees this page
      </Link>
    ),
  ].filter(Boolean);
  const theirs = editor.state.current;
  const theirName = theirs?.updated_by?.name ? firstName(theirs.updated_by.name) : undefined;

  // The panel that had focus goes with the choice: focus goes to the save line, which says what happened.
  const choose = (action) => {
    action();
    setTimeout(() => document.getElementById("cs-save")?.focus(), 0);
  };

  const onDone = () => {
    if (!editor.dirty && save === "saved") {
      setEditing(false);
      return;
    }
    setLeaving(true);
    editor.flush();
  };

  // Put a version back: what is typed is saved first, so it is a version to come back to too.
  const onPutBack = async (versionId) => {
    const { status, version } = await editor.flush();
    if (status === "failed" || status === "conflict") {
      throw new Error("What you typed isn’t saved yet. Save it first, then restore a version.");
    }
    const fresh = await restoreSheetVersion(campaignId, sheet.id, versionId, version);
    editor.adopt(fresh);
    return true;
  };

  // Update to version n (D83): what is typed is saved first, so it is in the
  // version the update is made from; then the sheet is read again, because it
  // is on another definition now.
  const onUpdate = async (to) => {
    const { status, version } = await editor.flush();
    if (status === "failed" || status === "conflict") {
      throw new Error("What you typed isn’t saved yet. Save it first, then update the sheet.");
    }
    await applySheetUpgrade(campaignId, sheet.id, to, version);
    setUpdatedTo(to);
    runSheet();
    return true;
  };

  return (
    <Doc className={shell} label={label}>
      <LevelCue sheet={sheet} to={`${pageUrl}/sheet/level-up`} playedBy={playedBy} offer={offer} off={editing}>
        {(cue) => (
          <>
            <div className="cs__titlerow cs__titlerow--start">
              <h1>{heading}</h1>
              {cue.chip && <span className="row-wrap cs__level">{cue.chip}</span>}
            </div>
            <div className="cs__bar">
              {canEdit ? (
                <SaveState
                  id="cs-save"
                  tabIndex={-1}
                  blank
                  // A refused save put the field back: the line warns, in words that are true of it.
                  state={editor.state.refusal ? "failed" : save}
                  note={editor.state.refusal ? "Not saved. That part of the sheet is the GM’s to change." : undefined}
                  at={editor.state.savedAt ?? undefined}
                  who={theirName}
                  when={theirs?.updated_at ? agoText(theirs.updated_at) : undefined}
                  onRetry={editor.retry}
                  onSee={() => setSeeing(true)}
                />
              ) : null}
              <span className="row-wrap cs__acts">
                {cue.acts}
                <Actions
                  campaignId={campaignId}
                  entryId={entryId}
                  sheetId={sheet.id}
                  onPrint={() => setPrinting(true)}
                  canEdit={canEdit}
                  editing={editing}
                  editPrimary={!cue.primary}
                  onEdit={() => setEditing(true)}
                  onDone={onDone}
                  doneBusy={leaving}
                  onVersions={() => setShowVersions((v) => !v)}
                  onRest={canRest && restsOf(definition).length > 0 ? () => setResting(true) : null}
                  onProject={editor.live?.access?.can_project ? () => setProjecting(true) : null}
                  convertTo={convertOffer ? convertOffer.to.short_name : null}
                  onConvert={() => setConverting(true)}
                  onImport={mayImport ? () => setImporting(true) : null}
                />
              </span>
            </div>
          </>
        )}
      </LevelCue>
      {(identity || gmLinks.length > 0) && (
        <p className="doc__lead">
          {identity}
          {gmLinks.map((link, i) => (
            <span key={link.key}>
              {identity || i > 0 ? " · " : ""}
              {link}
            </span>
          ))}
        </p>
      )}
      <FoundryStrip
        name={title}
        foundry={foundry}
        campaignId={campaignId}
        entryId={entryId}
        version={editor.sheet?.version}
        onSheet={(out) => editor.adoptKeeping(out.sheet)}
      />
      {/* #1464: what Foundry shows that the party ledger doesn't (the GM's to
          decide), and the ledger's lines this character holds. */}
      {isGm && isCharacter && foundry?.state?.available && (
        <SuggestedUpdates campaignId={campaignId} entryId={entryId} />
      )}
      {isCharacter && <LedgerItems campaignId={campaignId} entryId={entryId} />}
      {model && <HotStatus key={sheet.id} model={model} />}
      <div className="cs">
        {!editing && <ConvertNotice sheet={sheet} offer={convertOffer} needs={ai.writing} onConvert={() => setConverting(true)} />}
        {imported && (
          <Banner
            kind="quiet"
            title="Imported from Pathbuilder"
            actions={
              <Button size="sm" variant="ghost" onClick={() => setImported(null)}>
                Dismiss
              </Button>
            }
          >
            {imported} is on this sheet now.
          </Banner>
        )}
        {editor.state.refusal && <InlineError>{editor.state.refusal}</InlineError>}
        {/* A save refused for something that is no field's own says why here (#1753). */}
        {!editor.state.refusal && save === "failed" && editor.state.message && <InlineError>{editor.state.message}</InlineError>}
        {levelOffer.failed && (
          <InlineError>
            {levelOffer.error?.message || "That didn’t go through. Try again."}{" "}
            <Button size="sm" variant="ghost" aria-label="Dismiss" onClick={resetLevelOffer}>
              <Icon name="close" />
            </Button>
          </InlineError>
        )}
        {updatedTo && (
          <Banner
            kind="quiet"
            title={updatedToVersion(updatedTo)}
            actions={
              canEdit ? (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setShowVersions(true);
                    setUpdatedTo(null);
                  }}
                >
                  {VERSIONS}
                </Button>
              ) : null
            }
          >
            The sheet as it was is kept in its versions, and can be restored.
          </Banner>
        )}
        <UpdateToVersion campaignId={campaignId} sheet={editor.sheet} onUpdate={onUpdate} />
        {hot?.error && (
          <InlineError>
            {hot.error}{" "}
            <Button size="sm" variant="ghost" aria-label="Dismiss" onClick={hot.clearError}>
              <Icon name="close" />
            </Button>
          </InlineError>
        )}
        {seeing && theirs && (
          <ConflictPanel
            who={theirName ?? null}
            model={model}
            server={editor.sheet}
            draft={editor.state.draft}
            current={theirs}
            onKeepMine={() => choose(editor.keepMine)}
            onTakeTheirs={() => choose(editor.takeTheirs)}
          />
        )}

        {canEdit && showVersions && (
          <Versions
            campaignId={campaignId}
            sheetId={sheet.id}
            version={editor.sheet.version}
            onPutBack={onPutBack}
            onClose={() => {
              setShowVersions(false);
              focusIfLost("cs-save");
            }}
          />
        )}

        {pages.length > 1 && (
          <nav aria-label="Pages of the sheet" className="tabs sess-tabs cs__pages">
            {pages.map((p) => (
              <Link
                key={p.id}
                className="tabs__btn"
                to={`?page=${p.id}`}
                aria-current={p.id === current?.id ? "page" : undefined}
                replace
              >
                {p.page}
              </Link>
            ))}
          </nav>
        )}

        {model && !pages.length && model.withheld.size > 0 && <p className="muted">Nothing on this sheet is shared with you.</p>}

        {printing
          ? pages.map((p) => (
              <SheetPageBody key={p.id} model={model} page={p} me={user?.id ?? null} pageEditUrl={null} playedBy={playedBy} headed />
            ))
          : current && (
              <SheetPageBody
                model={model}
                page={current}
                me={user?.id ?? null}
                pageEditUrl={pageEditUrl}
                playedBy={playedBy}
                ed={ed}
                hot={hot}
                identity={current.id === pages[0]?.id}
                linked={foundry.state?.linked_actor === true}
              />
            )}

        {importDialog}
        {projecting && (
          <ProjectModal
            campaignId={campaignId}
            sheetId={sheet.id}
            name={heading}
            summary={blockSummary(model)}
            onMade={(answer) => navigate(`/campaigns/${campaignId}/wiki/${answer.lore_entry_id}`)}
            onClose={() => setProjecting(false)}
          />
        )}
        {converting && convertOffer && (
          <ConvertDraft
            campaignId={campaignId}
            entryId={entryId}
            name={heading}
            offer={convertOffer}
            flush={editor.flush}
            onConverted={() => {
              setConverting(false);
              setEditing(false);
              runSheet();
              runEntry();
            }}
            onClose={() => setConverting(false)}
          />
        )}
        {resting && (
          <RestDialog campaignId={campaignId} sheet={sheet} heading={heading} onHot={editor.hot} onClose={() => setResting(false)} />
        )}
        {adding && canEdit && (
          <AddFromContent
            campaignId={campaignId}
            sheetId={sheet.id}
            definition={definition}
            field={adding.field}
            onBeforeAdd={async () => {
              const { status } = await editor.flush();
              if (status === "failed" || status === "conflict") {
                throw new Error("What you typed is not saved yet. Save it first, then add from the content.");
              }
            }}
            onAdded={editor.adoptKeeping}
            onClose={() => setAdding(null)}
          />
        )}

        <Foot definition={definition} notices={sheet.notices} />
      </div>
    </Doc>
  );
}
