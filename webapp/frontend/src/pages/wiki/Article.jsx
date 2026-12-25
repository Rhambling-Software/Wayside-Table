/**
 * Article — a wiki page, as this reader reads it (WIKI-3, lane 8 PR P2,
 * #734). Replaced the read half of `WikiArticle.jsx`; the editor at
 * `/wiki/:entryId/edit` is `Editor.jsx` (lane 8 PR P3).
 *
 * The body renders through P1's `WikiText`, which never filters — the server
 * already did, in `entry.text` (lane 8 PR 1's `render_for`). **This
 * component must never hide a block itself**: every `:::` aside reaching
 * `WikiText` is already one this reader may see, GM blocks included when the
 * reader is a GM or is the one the block names.
 *
 * "See it as…" (IS-128) is the same rule the other way: it refetches from
 * the server with `?as_user=`, so the preview is the server's own answer for
 * that reader, never a client-side re-filter of the GM's own copy. A player
 * or — lane 8 PR P3, now the editor needs the roster for `:::for` — a
 * character can be chosen (`?as_character=`: whoever plays them now).
 *
 * W3 (the article's error screen): a page outside the reader's audience
 * answers "This page isn't shared with you", saying nothing else about it —
 * no title, no kind — matching the rec in the survey, not the drawing's
 * literal wording, and unlike Discussions' plain "not found" for a thread.
 *
 * Kept from lane 7: the Read · Talk · History tab bar (`ArticleTabs`,
 * T8(a)). History is now its own page (`/history`), not the same page's
 * inline panel the old page used, so the tab is a plain link here.
 */

import { useCallback, useContext, useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Icon,
  KV,
  List,
  Menu,
  MenuGroup,
  MenuItem,
  Section,
  useAsync,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { AuthContext } from "../../hooks/authContext.js";
import { MakeSheetButton, mayMakeSheet } from "../sheet/MakeSheet.jsx";
import { BlockSection, hasPageBlock } from "../sheet/BlockSection.jsx";
import { isBlock } from "../sheet/Block.jsx";
import { useRouted } from "../session/useRouted.js";
import { ArticleTabs } from "../discussions/ArticleTalk.jsx";
import { useTalkCount } from "../discussions/useTalk.js";
import {
  fetchLoreDraft,
  fetchLoreEntry,
  fetchLoreEntryCustody,
  fetchMembers,
  undeleteLoreEntry,
} from "../../api/campaigns.js";
import { fetchSessions } from "../../api/sessions.js";
import { fetchReferenceEntry } from "../../api/contentPacks.js";
import { fetchCalendar } from "../../api/worldCalendar.js";
import { worldText } from "../../wiki/TimelineWorld.jsx";
import { WikiText } from "../../wiki/WikiText.jsx";
import { RecapText } from "../../wiki/RecapText.jsx";
import { Picture } from "../../wiki/Picture.jsx";
import { HAS_PRONOUNS, infoboxRows } from "../../wiki/infobox.js";
import { mapHref, mapImageUrl, mapThumbUrl } from "../../api/maps.js";
import QuestFacts from "./QuestFacts.jsx";
import OnTheMap from "./OnTheMap.jsx";
import { displayTitle } from "../../wiki/PreviewCard.jsx";
import { GROUP_ICON, groupOfType } from "../../wiki/entryGroups.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { OPEN_THE_SHEET, WIKI, sessionLabel } from "../../vocabulary.js";
import { ArticleMore, DeletedBanner } from "./ArticleMore.jsx";
import SendToFoundry from "../../components/SendToFoundry.jsx";
import { FormerNames } from "./FormerNames.jsx";
import { rosterFromMembers } from "../discussions/talk.js";
import { ArticleHandout } from "./ArticleHandout.jsx";
import "./Article.css";

/* ── "See it as…" (IS-128, GM only) ────────────────────────────────────── */

function SeeItAs({ members, failed, onRetry, viewingAs, onPick, onReset }) {
  const [open, setOpen] = useState(false);
  const players = members.filter((m) => m.role !== "gm");
  const characters = players
    .flatMap((m) => (m.characters ?? []).map((c) => ({ id: c.id, name: c.name, by: m.display_name })))
    .sort((a, b) => a.name.localeCompare(b.name));
  return (
    <Menu
      open={open}
      onOpen={() => {
        setOpen(true);
        if (failed) onRetry();
      }}
      onClose={() => setOpen(false)}
      label="See it as"
      empty={failed ? "The players didn’t load. Close this and open it to try again." : "No other players at this table."}
      trigger={({ ref, props }) => (
        <button type="button" ref={ref} className="btn btn--sm" {...props}>
          <Icon name="view-as" />
          {viewingAs ? `Seeing it as ${viewingAs.name}` : "See it as…"}
        </button>
      )}
    >
      {characters.length > 0 && (
        <MenuGroup>
          <li role="none" className="seeas__cap">A character</li>
          {characters.map((c) => (
            <MenuItem key={`c-${c.id}`} onSelect={() => onPick({ asCharacter: c.id })}>
              {c.name} <span className="faint">· {c.by}</span>
            </MenuItem>
          ))}
        </MenuGroup>
      )}
      <MenuGroup last={!viewingAs}>
        {characters.length > 0 && (
          <li role="none" className="seeas__cap">
            A player
          </li>
        )}
        {players.map((m) => (
          <MenuItem key={m.user_id} onSelect={() => onPick({ asUser: m.user_id })}>
            {m.display_name}
          </MenuItem>
        ))}
      </MenuGroup>
      {viewingAs && (
        <MenuGroup last>
          <MenuItem onSelect={onReset}>Back to your own view</MenuItem>
        </MenuGroup>
      )}
    </Menu>
  );
}

/* ── References (footnotes), numbered as the server allows this reader ──── */

function refLabel(ref) {
  switch (ref.kind) {
    case "url": {
      let host = ref.url;
      try {
        host = new URL(ref.url).hostname;
      } catch {
        /* not a parseable URL; fall back to showing it verbatim */
      }
      return (
        <a href={ref.url} target="_blank" rel="noopener noreferrer">
          {ref.title || host}
        </a>
      );
    }
    case "session":
      return ref.session_id ? (
        <Link to={`/sessions/${ref.session_id}`}>{ref.title ?? "A session"}</Link>
      ) : (
        ref.title ?? "A session"
      );
    case "thread":
    case "post":
      return ref.title ?? "A discussion";
    case "rule":
      return ref.title ?? ref.note ?? "A rule";
    default:
      return ref.note ?? ref.label;
  }
}

function References({ references }) {
  if (!references?.length) return null;
  return (
    <div className="leaf__refs">
      <ol>
        {references.map((ref) => (
          <li key={ref.label} id={`wtx-fn-${ref.label}`}>
            {refLabel(ref)}
          </li>
        ))}
      </ol>
    </div>
  );
}

/* ── Relationships, read only (WK-069/70/85; editing is P3's editor) ────── */

function Relationships({ campaignId, entryId, relationships }) {
  const outgoing = relationships.filter((r) => r.from_entry_id === entryId);
  const incoming = relationships.filter((r) => r.to_entry_id === entryId);
  if (outgoing.length === 0 && incoming.length === 0) return null;
  return (
    <Section title="Relationships">
      <List>
        {outgoing.map((r) => (
          <li key={r.id}>
            <span className="faint">{r.relation_label}:</span>{" "}
            <Link className="linkish" to={`/campaigns/${campaignId}/wiki/${r.to_entry_id}`}>
              {r.to_entry_title}
            </Link>
          </li>
        ))}
        {incoming.map((r) => (
          <li key={`in-${r.id}`}>
            <span className="faint">{r.inverse_label || `← ${r.relation_label}`}:</span>{" "}
            <Link className="linkish" to={`/campaigns/${campaignId}/wiki/${r.from_entry_id}`}>
              {r.from_entry_title}
            </Link>
          </li>
        ))}
      </List>
    </Section>
  );
}

function Appearances({ sessions }) {
  if (!sessions?.length) return null;
  return (
    <Section title="Appearances">
      <List>
        {sessions.map((s) => (
          <li key={s.id}>
            <Link className="linkish" to={`/sessions/${s.id}`}>
              {s.canonical_name ?? s.title ?? sessionLabel(s)}
            </Link>
          </li>
        ))}
      </List>
    </Section>
  );
}

function MentionedIn({ campaignId, mentionedIn }) {
  if (!mentionedIn?.length) return null;
  return (
    <Section title="Mentioned in">
      <List>
        {mentionedIn.map((m) => (
          <li key={m.id}>
            <Link className="linkish" to={`/campaigns/${campaignId}/wiki/${m.id}`}>
              {m.title}
            </Link>
          </li>
        ))}
      </List>
    </Section>
  );
}

/** An event's place in the world: its date, or its age in italics (#126). */
function WorldWhen({ definition, event }) {
  const w = worldText(definition, event);
  if (!w) return null;
  return <div className="list__sub tl__when">{w.age ? <em>{w.text}</em> : w.text}</div>;
}

function Timeline({ campaignId, events }) {
  const dated = Boolean(events?.some((e) => e.world_date));
  const cal = useAsync(() => fetchCalendar(campaignId));
  const { run: loadCal } = cal;
  useEffect(() => {
    if (dated) loadCal();
  }, [dated, loadCal, campaignId]);
  const definition = cal.status === "done" ? (cal.result?.definition ?? null) : null;
  if (!events?.length) return null;
  return (
    <Section title="Timeline">
      <List>
        {events.map((e) => (
          <li key={e.id}>
            <div className="list__main">
              <div className="list__title">{e.title}</div>
              <WorldWhen definition={definition} event={e} />
              {e.details && <div className="list__sub">{e.details}</div>}
            </div>
          </li>
        ))}
      </List>
    </Section>
  );
}

/* ── The margin: picture, facts, stats, custody, "Played by" ─────────────── */

function Custody({ campaignId, entryId }) {
  const load = useAsync(() => fetchLoreEntryCustody(campaignId, entryId));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run]);
  if (load.status !== "done" || !load.result?.length) return null;
  return (
    <div>
      <h3>Who has had it</h3>
      <List>
        {load.result.map((row) => (
          <li key={row.id}>{row.holder_name ?? row.note ?? "—"}</li>
        ))}
      </List>
    </div>
  );
}

/* IS-123: a page made from a rules entry ("Make it ours") says which. */
function BasedOn({ campaignId, referenceId }) {
  const [found, setFound] = useState({ id: null, name: null });
  useEffect(() => {
    if (!referenceId) return undefined;
    const ctrl = new AbortController();
    fetchReferenceEntry(referenceId, { campaignId, signal: ctrl.signal })
      .then((r) => setFound({ id: referenceId, name: r?.name ?? null }))
      .catch(() => {});
    return () => ctrl.abort();
  }, [campaignId, referenceId]);
  if (!referenceId || found.id !== referenceId || !found.name) return null;
  return (
    <div>
      <h3>From the rules</h3>
      <p>
        Based on rules entry <b>{found.name}</b>
      </p>
    </div>
  );
}

/** The map as the box's picture: its thumbnail (the whole image until the tiles are cut), a "Map" chip and the way in (#1279, D321). */
function MapFigure({ campaignId, map, caption }) {
  const [full, setFull] = useState(false);
  const [gone, setGone] = useState(false);
  const href = mapHref(campaignId, map.id);
  return (
    <figure className="ib__fig">
      {!gone && (
        <Link className="ib__map" to={href} tabIndex={-1} aria-hidden="true">
          <img
            src={full ? mapImageUrl(campaignId, map) : mapThumbUrl(campaignId, map)}
            alt=""
            loading="lazy"
            onError={() => (full ? setGone(true) : setFull(true))}
          />
          <span className="chip ib__mapchip">Map</span>
        </Link>
      )}
      {caption && <figcaption className="ib__cap">{caption}</figcaption>}
      <Link className="linkish ib__open" to={href} aria-label={`Open the map ${map.name}`}>
        Open the map ›
      </Link>
    </figure>
  );
}

function InfoValue({ row, links, campaignId }) {
  if (row.href) return <Link to={row.href}>{row.text}</Link>;
  // A fact that points at a page by id (a picked page, or Fill it in's new one) is a link
  // when the page's answer lists it among those this reader may open.
  if (row.related && (links ?? []).some((l) => String(l.id) === String(row.related))) {
    return <Link to={`/campaigns/${campaignId}/wiki/${row.related}`}>{row.text}</Link>;
  }
  if (row.stored) return <RecapText text={row.text} links={links} />;
  return row.text;
}

/** The page's name in a bar, its kind, the picture or map with a caption, then the facts that are filled (#1279, D319 to D322). */
function Infobox({ campaignId, entry, typeLabel, isGm, links }) {
  const rows = infoboxRows(entry);
  const name = displayTitle(entry);
  const caption = entry.image_caption || "";
  return (
    <div className="ib" role="group" aria-label={`${name}: facts`}>
      <div className="ib__bar">{name}</div>
      <div className="ib__type">{entry.facts?.type_label ?? typeLabel}</div>
      {entry.image_map ? (
        <MapFigure campaignId={campaignId} map={entry.image_map} caption={caption} />
      ) : (
        entry.image_url && (
          <figure className="ib__fig">
            <div className="ib__pic">
              <Picture src={entry.image_url} alt={caption} />
            </div>
            {caption && <figcaption className="ib__cap">{caption}</figcaption>}
          </figure>
        )
      )}
      {rows.length > 0 && (
        <dl className="ib__dl leaf__facts">
          {rows.map((r) => (
            <div key={r.key} className={`ib__row${isGm && r.gm ? " ib__row--gm" : ""}`}>
              <dt>
                {r.label}
                {isGm && r.gm && <Chip kind="gm">GMs only</Chip>}
              </dt>
              <dd>
                <InfoValue row={r} links={links} campaignId={campaignId} />
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

function Margin({ campaignId, entry, isGm, links, typeLabel, roster }) {
  // The article's own answer for this reader (`links`), as the pages they may
  // open: a fact's name that is wanted, shared or hidden is its plain words.
  const factLinks = (links ?? [])
    .filter((l) => l.state === "page")
    .map((l) => ({ target: l.title, id: l.entry_id, campaign_id: campaignId }));
  // A sheet's block is drawn in the page itself (lane 11 PR 12, IS-419); the
  // margin keeps an old stat envelope's figures only.
  const statValues = isBlock(entry.stats) ? {} : (entry.stats?.values ?? {});
  return (
    <aside className="leaf__side">
      <Infobox campaignId={campaignId} entry={entry} typeLabel={typeLabel} isGm={isGm} links={factLinks} />
      {entry.unidentified && !isGm && <Chip kind="warn">Unidentified</Chip>}
      {Object.keys(statValues).length > 0 && (
        <div>
          <h3>Stat block</h3>
          <KV rows={Object.entries(statValues).map(([k, v]) => [k, String(v)])} />
        </div>
      )}
      {entry.entry_type === "artifact" && <Custody campaignId={campaignId} entryId={entry.id} />}
      <BasedOn campaignId={campaignId} referenceId={entry.source_reference_entry_id} />
      {entry.aliases?.length > 0 && (
        <div>
          <h3>Also called</h3>
          <p>{entry.aliases.map((a) => a.alias).join(", ")}</p>
        </div>
      )}
      <FormerNames
        campaignId={campaignId}
        entryId={entry.id}
        names={entry.former_names}
        isGm={isGm}
        roster={roster}
      />
      <OnTheMap campaignId={campaignId} entryId={entry.id} />
    </aside>
  );
}

/* ── The page ─────────────────────────────────────────────────────────────── */

export default function Article() {
  const { id: campaignId, entryId } = useParams();
  const navigate = useNavigate();
  // What an approved draft's stat block had that this page's sheet didn't take.
  const statsLeftOut = useLocation().state?.statsLeftOut ?? [];
  const routed = useRouted();
  const { gm: isGm } = useIsGm(campaignId);
  // Read straight from the context: a page that only asks who is looking does not need the provider.
  const me = useContext(AuthContext)?.user ?? null;
  const talkCount = useTalkCount(campaignId, { kind: "wiki", id: entryId });

  // Who “See it as” is showing: `{asUser}` or `{asCharacter}`, or null.
  const [asWho, setAsWho] = useState(null);
  const asUser = asWho?.asUser ?? null;
  const asCharacter = asWho?.asCharacter ?? null;
  const [members, setMembers] = useState([]);
  const [rosterFailed, setRosterFailed] = useState(false);
  const [rosterAttempt, setRosterAttempt] = useState(0);
  const [sessions, setSessions] = useState([]);
  const [currentDraft, setCurrentDraft] = useState(null);
  // Which page (and "see it as") the last delete's Undo banner belongs to —
  // compared against the current one below, rather than a plain boolean an
  // effect would have to reach back and clear on every navigation (adjusted
  // during render, as `Group.jsx`'s own reset does).
  const [deletedFor, setDeletedFor] = useState(null);
  const articleKey = `${campaignId}|${entryId}|${asUser ?? ""}|${asCharacter ?? ""}`;
  const deleted = deletedFor === articleKey;

  const load = useAsync(() =>
    fetchLoreEntry(campaignId, entryId, asCharacter ? { asCharacter } : { asUser }),
  );
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId, entryId, asUser, asCharacter]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchMembers(campaignId), fetchSessions(campaignId)])
      .then(([m, s]) => {
        if (!cancelled) {
          setMembers(m);
          setSessions(s);
          setRosterFailed(false);
        }
      })
      .catch(() => !cancelled && setRosterFailed(true));
    return () => {
      cancelled = true;
    };
  }, [campaignId, rosterAttempt]);

  // The page says whether it has a draft (`has_draft`, a GM's read), so a page
  // with none does not ask: GET /draft answers 404 for "none", and that 404
  // was in the console of every GM's page load. An older answer without the
  // field still asks.
  const hasDraft = load.status === "done" ? (load.result?.has_draft ?? null) : false;
  useEffect(() => {
    if (!isGm || hasDraft === false) return undefined;
    let cancelled = false;
    fetchLoreDraft(campaignId, entryId)
      .then((d) => !cancelled && setCurrentDraft(d))
      .catch(() => !cancelled && setCurrentDraft(null));
    return () => {
      cancelled = true;
    };
  }, [isGm, campaignId, entryId, hasDraft]);

  const handleUndo = useCallback(async () => {
    await undeleteLoreEntry(campaignId, entryId);
    setDeletedFor(null);
    run();
  }, [campaignId, entryId, run]);

  if (load.status === "idle" || load.busy) {
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Busy>Loading the page…</Busy>
      </Doc>
    );
  }

  if (load.failed) {
    const status = load.error?.status;
    if (status === 403) {
      return (
        <Doc className="qb qb-wiki" label={WIKI} title="This page isn’t shared with you">
          <p className="muted">You don’t have a way to see this page.</p>
          <Link className="btn" to={`/campaigns/${campaignId}/wiki`}>
            Back to the wiki
          </Link>
        </Doc>
      );
    }
    if (status === 404) {
      return (
        <Doc className="qb qb-wiki" label={WIKI} title="This page isn’t here">
          <p className="muted">It may have been deleted or never existed.</p>
          <Link className="btn" to={`/campaigns/${campaignId}/wiki`}>
            Back to the wiki
          </Link>
        </Doc>
      );
    }
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Banner kind="warn" title="This page didn’t load" actions={<Button onClick={load.retry}>Try again</Button>}>
          Nothing about it has changed.
        </Banner>
      </Doc>
    );
  }

  const { entry, relationships, sessions: appearances, viewing_as: viewingAsRaw, mentioned_in, links, references } = load.result;
  const viewingAs = viewingAsRaw ? { name: viewingAsRaw.name, id: viewingAsRaw.user_id } : null;
  const group = groupOfType(entry.entry_type);
  // A quest is a page kind of its own (lane 8 PR 4), made from the quest log
  // rather than picked from the new page's kinds, so it isn't in that list.
  const typeLabel = ENTRY_TYPE_LABELS[entry.entry_type] ?? (entry.entry_type === "quest" ? "Quest" : entry.entry_type);
  const canHistory = isGm || entry.viewer_owner_role === "primary";

  const resolveLink = (title) => {
    const l = (links ?? []).find((x) => x.title.toLowerCase() === title.toLowerCase());
    if (!l) return null;
    if (l.state === "page") return { kind: "page", href: `/campaigns/${campaignId}/wiki/${l.entry_id}` };
    if (l.state === "wanted") return { kind: "wanted", title: l.title };
    // D72: a name two pages share opens the page that lists both.
    if (l.state === "name") return { kind: "page", href: `/campaigns/${campaignId}/wiki/name/${encodeURIComponent(l.title)}` };
    return null; // "plain": text
  };

  return (
    <Doc
      className="qb qb-wiki"
      label={`${WIKI} · ${typeLabel}`}
      title={displayTitle(entry)}
      lead={entry.summary || undefined}
      meta={
        <div className="row-wrap" style={{ alignItems: "center" }}>
          {entry.pronouns && !HAS_PRONOUNS.has(entry.entry_type) && <span className="faint">({entry.pronouns})</span>}
          <Icon name={GROUP_ICON[group] ?? "wiki"} />
          {isGm && (
            <SeeItAs
              members={members}
              failed={rosterFailed}
              onRetry={() => setRosterAttempt((n) => n + 1)}
              viewingAs={viewingAs}
              onPick={setAsWho}
              onReset={() => setAsWho(null)}
            />
          )}
          {isGm && !viewingAs && (
            <ArticleMore
              campaignId={campaignId}
              entry={entry}
              sessions={sessions}
              currentDraft={hasDraft === false ? null : currentDraft}
              navigate={navigate}
              onDeleted={() => setDeletedFor(articleKey)}
            />
          )}
          {/* Every page can go to Foundry: an NPC or a creature as an actor
              (#9, D343), anything else as a journal (#13, D362). The server
              chooses from the page's type. */}
          {isGm && !viewingAs && (
            <SendToFoundry
              campaignId={campaignId}
              sourceType="lore_entry"
              sourceId={entry.id}
              name={entry.title}
              journal={!(entry.entry_type === "npc" || entry.entry_type === "creature")}
            />
          )}
          {/* A page with a sheet (lane 11, D202): the numbers are on the sheet,
              which is not this page's text. Not while seeing it as someone:
              the sheet answers for the signed-in reader, not the preview. */}
          {/* A GM's creature block has its own row below (Edit the block). */}
          {entry.sheet && !viewingAs && !(isGm && hasPageBlock(entry)) && (
            <Link className="btn btn--sm" to={`/campaigns/${campaignId}/wiki/${entryId}/sheet`}>
              {OPEN_THE_SHEET}
            </Link>
          )}
          {/* A person or a creature with no sheet yet: the GM makes one, and so does a character's player. */}
          {!viewingAs && mayMakeSheet(entry, { isGm, members, userId: me?.id ?? null }) && (
            <MakeSheetButton
              campaignId={campaignId}
              entryId={entryId}
              size="sm"
              onMade={() => navigate(`/campaigns/${campaignId}/wiki/${entryId}/sheet`)}
            />
          )}
          {(entry.can_edit || entry.edit_as === "suggest") && !viewingAs && (
            <Link className="btn btn--sm" to={`/campaigns/${campaignId}/wiki/${entryId}/edit`}>
              {entry.can_edit ? "Edit" : "Suggest a change"}
            </Link>
          )}
        </div>
      }
    >
      <div className="qb art-tabs-bed art-tabs-bed--read">
        <ArticleTabs
          campaignId={campaignId}
          entryId={entryId}
          active="read"
          talk={talkCount}
          history={canHistory}
          routed={routed}
        />
      </div>

      {deleted && <DeletedBanner campaignId={campaignId} entry={entry} onUndo={handleUndo} />}
      {statsLeftOut.length > 0 && (
        <Banner kind="warn" title="Part of the stat block wasn’t saved">
          These no longer fit this page’s sheet: {statsLeftOut.join(", ")}. The rest of the draft is saved.
        </Banner>
      )}
      {viewingAs && (
        <Banner kind="info" title={`Seeing it as ${viewingAs.name}`}>
          This is the page as {viewingAs.name} reads it. Nothing here changes until you go back to your own view.
        </Banner>
      )}

      <div className="leaf">
        <div className="leaf__main">
          {/* A handout's file (WIKI-14, P6): a handout is a document page
              with a file (IS-095). Not while seeing it as someone: the files
              route answers for the reader, not for the preview. */}
          {entry.entry_type === "document" && !viewingAs && <ArticleHandout campaignId={campaignId} entry={entry} isGm={isGm} sessions={sessions} />}
          {/* A quest's own facts (#925, D242). Not while seeing it as
              someone: its objectives are read for the reader, not the
              preview. */}
          {entry.entry_type === "quest" && !viewingAs && (
            <QuestFacts campaignId={campaignId} entryId={entry.id} isGm={isGm} sessions={sessions} onChanged={load.retry} />
          )}
          {/* The block, in the system's order (IS-419). Not while seeing it as
              someone: its actions are the signed-in GM's. */}
          {!viewingAs && <BlockSection campaignId={campaignId} entry={entry} isGm={isGm} sessions={sessions} />}
          <WikiText
            text={entry.text}
            resolveLink={resolveLink}
            campaignId={campaignId}
            wantedHref={(title) => `/campaigns/${campaignId}/wiki/new?title=${encodeURIComponent(title)}`}
          />
          <References references={references} />
          <Relationships campaignId={campaignId} entryId={entry.id} relationships={relationships} />
          <Appearances sessions={appearances} />
          <MentionedIn campaignId={campaignId} mentionedIn={mentioned_in} />
          <Timeline campaignId={campaignId} events={entry.timeline_events} />
        </div>
        <Margin
          campaignId={campaignId}
          entry={entry}
          isGm={isGm}
          links={links}
          typeLabel={typeLabel}
          roster={rosterFromMembers(members, me?.id ?? null)}
        />
      </div>
    </Doc>
  );
}
