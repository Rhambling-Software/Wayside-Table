/**
 * Health — Wiki health, the GM's five kinds of loose end (WIKI-16, lane 8 PR
 * P4, #734, 6c:766-780; WJ `health`, `wiki.js:1294-1306`).
 * `/campaigns/:id/wiki/health`.
 *
 * `GET /wiki/health` (lane 8 PR 2b, GM-only) sends the five lists, each
 * capped at a hundred: wanted pages (IS-055), unlinked mentions (IS-056),
 * possible duplicates (IS-057), orphans (IS-058) and stale pages (IS-059).
 * Every row carries its fix:
 *
 *   Wanted        Create — a new page with the name filled in (WIKI-8)
 *   Unlinked      Link it — makes the link, in one press (D301, #1157):
 *                 `POST /lore/:from/link-mention {to}` writes `[[…]]` over
 *                 the first plain mention, as the GM's own edit. The row
 *                 becomes one quiet line, "Linked in {page}." with an Undo
 *                 (the page's History put-back, refused if the page changed
 *                 since); a mention that is gone says so and the row goes.
 *   Pictures      Bring it in (#1181) - `POST /lore/:id/bring-pictures-in`
 *   still on      downloads the page's outside pictures once and rewrites its
 *   other sites   text to the stored copies, as the GM's own edit. The row
 *                 becomes the same quiet line with an Undo as Link it's, and
 *                 says if any picture could not be fetched and why.
 *   Duplicates    Merge (IS-060) — `POST /lore/:a/merge {from: b}` starts a
 *                 merge draft on the page that stays, which opens here next;
 *                 or Keep both
 *   Orphans       Find a home — the page, where it can be linked from
 *   Stale         Review — the page, in the editor
 *
 * **Keep both is kept on this device.** The server has no record of "these
 * two are different", so a GM's Keep both is remembered in this browser, per
 * campaign, and the pair comes back on another device. Said in the report.
 *
 * The front page folds the five counts away (WIKI-1); this is the whole
 * list. Deleted articles is reached from its foot. A player is told it is
 * the GM's, and nothing is fetched.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Banner, Busy, Button, Doc, Icon, InlineError, Stop, useAsync } from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import {
  bringPicturesIn,
  fetchLoreTrash,
  fetchWikiHealth,
  linkWikiMention,
  restoreLoreVersion,
  startLoreMerge,
} from "../../api/campaigns.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import "./Suggestions.css";

const SHOWN = 8;

/* ── Keep both, on this device ───────────────────────────────────────────── */

const keptKey = (campaignId) => `qb:wiki-health:kept:${campaignId}`;
const pairKey = (a, b) => [a, b].sort().join("|");

function readKept(campaignId) {
  try {
    const raw = localStorage.getItem(keptKey(campaignId));
    const list = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(list) ? list : []);
  } catch {
    return new Set();
  }
}

function writeKept(campaignId, set) {
  try {
    localStorage.setItem(keptKey(campaignId), JSON.stringify([...set]));
  } catch {
    /* storage unavailable: kept for this visit only */
  }
}

/* ── One list ────────────────────────────────────────────────────────────── */

/** The most rows the server puts in one list (`_LIST_CAP` in `wiki_health.py`). */
const LIST_CAP = 100;

function HealthSection({ title, why, rows, render, count = rows.length >= LIST_CAP ? `${LIST_CAP}+` : rows.length }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, SHOWN);
  const id = `health-${title.toLowerCase().replace(/\W+/g, "-")}`;
  return (
    <section className="health__sec" aria-labelledby={id}>
      <h2 className="health__h" id={id}>
        <span className="health__n tnum" aria-hidden="true">
          {count}
        </span>
        <span>
          <b>{title}</b>
          <span className="sr-only"> · {count}</span>
          <span className="health__why">{why}</span>
        </span>
      </h2>
      {rows.length > 0 && <ul className="health__list">{shown.map(render)}</ul>}
      {rows.length > SHOWN && (
        <div className="health__more">
          <Button size="sm" variant="ghost" onClick={() => setAll((v) => !v)} aria-expanded={all}>
            {all ? "Show fewer" : `and ${rows.length - SHOWN}${rows.length >= LIST_CAP ? " or" : ""} more`}
          </Button>
        </div>
      )}
    </section>
  );
}

/* ── An unlinked mention, once Link it has been pressed ──────────────────── */

const mentionKey = (u) => `${u.from.id}>${u.to.id}`;

/** The quiet line that replaces a row. Focus goes to its Undo (the Link it
 * button it replaces is gone), or to the line itself when it has none. */
function MentionLine({ line, from, undoing, onUndo, undoLabel, children }) {
  const ref = useRef(null);
  const hasUndo = Boolean(line.undo);
  // On arrival, and again when the Undo goes (it was the focused thing).
  useEffect(() => {
    ref.current?.focus();
  }, [hasUndo]);
  return (
    <>
      <span className="health__what" role="status" tabIndex={-1} ref={line.undo ? null : ref}>
        {children ?? line.text}
      </span>
      {line.undo && (
        <span className="health__acts">
          <Button ref={ref} size="sm" busy={undoing} onClick={onUndo} aria-label={undoLabel ?? `Undo: linked in ${from.title}`}>
            Undo
          </Button>
        </span>
      )}
    </>
  );
}

/* ── The page ────────────────────────────────────────────────────────────── */

export default function Health() {
  const { id: campaignId } = useParams();
  const navigate = useNavigate();
  const { gm, known, failed: roleFailed, retry: retryRole } = useIsGm(campaignId);
  const at = (suffix) => `/campaigns/${campaignId}${suffix}`;

  const health = useAsync(() => fetchWikiHealth(campaignId));
  const trash = useAsync(() => fetchLoreTrash(campaignId));
  const { run: loadHealth } = health;
  const { run: loadTrash } = trash;
  useEffect(() => {
    if (!known || !gm) return;
    loadHealth();
    loadTrash();
  }, [known, gm, loadHealth, loadTrash, campaignId]);

  const [kept, setKept] = useState({ id: null, set: new Set() });
  const keptNow = useMemo(() => (kept.id === campaignId ? kept.set : readKept(campaignId)), [kept, campaignId]);
  const keepBoth = useCallback(
    (a, b) => {
      const next = new Set(keptNow);
      next.add(pairKey(a, b));
      writeKept(campaignId, next);
      setKept({ id: campaignId, set: next });
    },
    [keptNow, campaignId],
  );

  const [merging, setMerging] = useState(null);
  const [mergeError, setMergeError] = useState(null); // {key, message}
  // Link it: which rows are mid-press, what became of the ones pressed
  // ({text, undo?: {versionId, pageVersionId}}), and any row's own error.
  const [linking, setLinking] = useState(() => new Set());
  const [undoing, setUndoing] = useState(() => new Set());
  const [lines, setLines] = useState({});
  const [linkError, setLinkError] = useState({});
  // Bring it in, the same way: which pages are mid-press, what became of the
  // ones pressed, and any page's own error.
  const [bringing, setBringing] = useState(() => new Set());
  const [bringUndoing, setBringUndoing] = useState(() => new Set());
  const [brought, setBrought] = useState({});
  const [bringError, setBringError] = useState({});
  // The report read again after a change (so the counts and Orphans are
  // right), kept apart from `health` because reloading that would draw the
  // page's spinner over the line the GM is reading.
  const [fresh, setFresh] = useState(null);
  const reread = useCallback(async () => {
    try {
      setFresh(await fetchWikiHealth(campaignId));
    } catch {
      /* the report on screen stays: it was right a moment ago */
    }
  }, [campaignId]);
  const mark = (setter, key, on) =>
    setter((prev) => {
      const next = new Set(prev);
      if (on) next.add(key);
      else next.delete(key);
      return next;
    });

  if (known && !gm) {
    return (
      <Doc className="qb qb-wiki">
        <Stop
          label={WIKI}
          voice="You have strayed from the path"
          plain="Wiki health is the GM’s: the loose ends of the whole wiki, for tidying."
          actions={
            <Link className="btn btn--primary" to={at("/wiki")}>
              Back to the wiki
            </Link>
          }
        />
      </Doc>
    );
  }

  if (!roleFailed && (!known || health.status === "idle" || health.busy)) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title="Wiki health">
        <Busy>Looking for loose ends…</Busy>
      </Doc>
    );
  }

  if (roleFailed || health.failed) {
    return (
      <Doc className="qb qb-wiki" label={WIKI} title="Wiki health">
        <Banner kind="warn" title="Wiki health didn’t load" actions={<Button onClick={roleFailed ? retryRole : health.retry}>Try again</Button>}>
          Nothing in the wiki has changed.
        </Banner>
      </Doc>
    );
  }

  const h = fresh ?? health.result ?? {};
  const wanted = h.wanted ?? [];
  const reported = h.unlinked_mentions ?? [];
  // A row Link it was pressed on stays as its line, where it was, even once
  // the report no longer lists it.
  const unlinked = [...reported];
  for (const [key, line] of Object.entries(lines)) {
    if (!reported.some((u) => mentionKey(u) === key)) unlinked.splice(Math.min(line.at ?? 0, unlinked.length), 0, line.u);
  }
  const orphans = h.orphans ?? [];
  const reportedPictures = h.outside_pictures ?? [];
  // As with Link it: a page Bring it in was pressed on stays as its line.
  const outsidePages = [...reportedPictures];
  for (const [id, line] of Object.entries(brought)) {
    if (!reportedPictures.some((p) => p.id === id)) outsidePages.splice(Math.min(line.at ?? 0, outsidePages.length), 0, line.p);
  }
  const duplicates = (h.possible_duplicates ?? []).filter((d) => !keptNow.has(pairKey(d.a.id, d.b.id)));
  const stale = h.stale ?? [];
  const clean = !wanted.length && !unlinked.length && !outsidePages.length && !orphans.length && !duplicates.length && !stale.length;

  const page = (p) => (
    <Link className="linkish" to={at(`/wiki/${p.id}`)}>
      {p.title}
    </Link>
  );
  const kind = (p) => ENTRY_TYPE_LABELS[p.entry_type] ?? p.entry_type;

  const merge = async (d) => {
    const key = pairKey(d.a.id, d.b.id);
    if (merging) return;
    setMerging(key);
    setMergeError(null);
    try {
      await startLoreMerge(campaignId, d.a.id, d.b.id);
      navigate(at(`/wiki/${d.a.id}/draft`));
    } catch (e) {
      setMergeError({
        key,
        message:
          e?.status === 409
            ? `${d.a.title} already has a draft. Finish or throw that one away first.`
            : "The merge didn’t start. Both pages are as they were. Try again.",
      });
      setMerging(null);
    }
  };

  const linkIt = async (u) => {
    const key = mentionKey(u);
    if (linking.has(key)) return;
    mark(setLinking, key, true);
    setLinkError((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    const at = Math.max(0, unlinked.findIndex((x) => mentionKey(x) === key));
    try {
      const done = await linkWikiMention(campaignId, u.from.id, u.to.id);
      setLines((prev) => ({
        ...prev,
        [key]: { u, at, linked: true, undo: { versionId: done.undo_version_id, pageVersionId: done.version_id } },
      }));
    } catch (e) {
      if (e?.status === 409 || e?.status === 404) {
        // The mention, or a page, is gone since the report.
        setLines((prev) => ({
          ...prev,
          [key]: { u, at, text: e.status === 404 ? "That page is gone." : e.message || "That mention is gone; the page has changed." },
        }));
      } else {
        setLinkError((prev) => ({
          ...prev,
          [key]: e?.status === 422 && e.message ? e.message : "Not linked. Try again.",
        }));
      }
    } finally {
      mark(setLinking, key, false);
      reread();
    }
  };

  const undoLink = async (u) => {
    const key = mentionKey(u);
    const line = lines[key];
    if (!line?.undo || undoing.has(key)) return;
    mark(setUndoing, key, true);
    try {
      await restoreLoreVersion(campaignId, u.from.id, line.undo.versionId, { ifVersionId: line.undo.pageVersionId });
      setLines((prev) => ({ ...prev, [key]: { ...line, linked: false, text: "Put back.", undo: null } }));
    } catch (e) {
      const text =
        e?.status === 409
          ? `${u.from.title} has changed since. See its History.`
          : e?.status === 404
            ? "That page is gone."
            : "Not put back. Try again.";
      setLines((prev) => ({
        ...prev,
        [key]: { ...line, linked: false, text, undo: e?.status === 409 || e?.status === 404 ? null : line.undo },
      }));
    } finally {
      mark(setUndoing, key, false);
      reread();
    }
  };

  const bringIn = async (p) => {
    if (bringing.has(p.id)) return;
    mark(setBringing, p.id, true);
    setBringError((prev) => {
      const next = { ...prev };
      delete next[p.id];
      return next;
    });
    const at = Math.max(0, outsidePages.findIndex((x) => x.id === p.id));
    try {
      const done = await bringPicturesIn(campaignId, p.id);
      setBrought((prev) => ({
        ...prev,
        [p.id]: {
          p,
          at,
          done,
          undo: { versionId: done.undo_version_id, pageVersionId: done.version_id },
        },
      }));
    } catch (e) {
      if (e?.status === 409 || e?.status === 404) {
        setBrought((prev) => ({
          ...prev,
          [p.id]: { p, at, text: e.status === 404 ? "That page is gone." : e.message || "Those pictures are gone; the page has changed." },
        }));
      } else {
        setBringError((prev) => ({
          ...prev,
          [p.id]: [422, 429, 503].includes(e?.status) && e.message ? e.message : "Not brought in. Try again.",
        }));
      }
    } finally {
      mark(setBringing, p.id, false);
      reread();
    }
  };

  const undoBring = async (p) => {
    const line = brought[p.id];
    if (!line?.undo || bringUndoing.has(p.id)) return;
    mark(setBringUndoing, p.id, true);
    try {
      await restoreLoreVersion(campaignId, p.id, line.undo.versionId, { ifVersionId: line.undo.pageVersionId });
      setBrought((prev) => ({ ...prev, [p.id]: { ...line, done: null, text: "Put back.", undo: null } }));
    } catch (e) {
      const text =
        e?.status === 409
          ? `${p.title} has changed since. See its History.`
          : e?.status === 404
            ? "That page is gone."
            : "Not put back. Try again.";
      setBrought((prev) => ({
        ...prev,
        [p.id]: { ...line, done: null, text, undo: e?.status === 409 || e?.status === 404 ? null : line.undo },
      }));
    } finally {
      mark(setBringUndoing, p.id, false);
      reread();
    }
  };

  const pictures = (n) => `${n} ${n === 1 ? "picture" : "pictures"}`;

  const trashCount = trash.status === "done" ? (trash.result ?? []).length : null;

  return (
    <Doc className="qb qb-wiki" label={WIKI} title="Wiki health">
      {clean ? (
        <p className="muted">Nothing to tidy: every link goes somewhere, and every page is linked from another.</p>
      ) : (
        <div className="health">
          <HealthSection
            title="Wanted pages"
            why="Linked, but nobody has written them."
            rows={wanted}
            render={(w) => (
              <li key={w.title}>
                <span className="health__what">
                  <b>{w.title}</b>{" "}
                  <span className="faint">
                    · {w.count} {w.count === 1 ? "page links" : "pages link"} to it
                  </span>
                </span>
                <span className="health__acts">
                  <Link className="btn btn--sm" to={at(`/wiki/new?title=${encodeURIComponent(w.title)}`)}>
                    Create
                  </Link>
                </span>
              </li>
            )}
          />
          <HealthSection
            title="Unlinked mentions"
            why="A page’s name appears in text without a link."
            rows={unlinked}
            count={unlinked.filter((u) => !lines[mentionKey(u)]).length}
            render={(u) => {
              const key = mentionKey(u);
              const line = lines[key];
              if (line) {
                return (
                  <li key={key}>
                    <MentionLine line={line} from={u.from} undoing={undoing.has(key)} onUndo={() => undoLink(u)}>
                      {line.linked ? <>Linked in {page(u.from)}.</> : null}
                    </MentionLine>
                  </li>
                );
              }
              return (
                <li key={key}>
                  <span className="health__what">
                    “{u.to.title}” in {page(u.from)}
                  </span>
                  <span className="health__acts">
                    <Button
                      size="sm"
                      onClick={() => linkIt(u)}
                      busy={linking.has(key)}
                      aria-label={`Link it: ${u.to.title} in ${u.from.title}`}
                    >
                      Link it
                    </Button>
                  </span>
                  {linkError[key] && <InlineError>{linkError[key]}</InlineError>}
                </li>
              );
            }}
          />
          <HealthSection
            title="Pictures still on other sites"
            why="Readers see a link, not the picture. Bringing one in copies it to this server."
            rows={outsidePages}
            count={outsidePages.filter((p) => !brought[p.id]).length}
            render={(p) => {
              const line = brought[p.id];
              if (line) {
                const done = line.done;
                return (
                  <li key={p.id}>
                    <MentionLine
                      line={line}
                      from={p}
                      undoing={bringUndoing.has(p.id)}
                      onUndo={() => undoBring(p)}
                      undoLabel={`Undo: pictures brought in on ${p.title}`}
                    >
                      {done ? (
                        <>
                          Brought in {pictures(done.brought_in.length)} on {page(p)}.
                          {done.remaining > 0 && (
                            <> {done.remaining === 1 ? "1 is" : `${done.remaining} are`} still on other sites.</>
                          )}
                          {done.failed.length > 0 && (
                            <span className="faint">
                              {" "}
                              {done.failed.length === 1 ? "1" : done.failed.length} couldn’t be brought in:{" "}
                              {done.failed[0].detail}
                            </span>
                          )}
                        </>
                      ) : null}
                    </MentionLine>
                  </li>
                );
              }
              const hosts = [...new Set((p.pictures ?? []).map((x) => x.host))];
              return (
                <li key={p.id}>
                  <span className="health__what">
                    {page(p)}{" "}
                    <span className="faint">
                      · {pictures(p.count)} on {hosts.join(", ")}
                      {p.count > (p.pictures ?? []).length ? " and more" : ""}
                    </span>
                  </span>
                  <span className="health__acts">
                    <Button
                      size="sm"
                      onClick={() => bringIn(p)}
                      busy={bringing.has(p.id)}
                      aria-label={`Bring it in: ${pictures(p.count)} on ${p.title}`}
                    >
                      Bring it in
                    </Button>
                  </span>
                  {bringError[p.id] && <InlineError>{bringError[p.id]}</InlineError>}
                </li>
              );
            }}
          />
          <HealthSection
            title="Orphans"
            why="Nothing links to these pages."
            rows={orphans}
            render={(o) => (
              <li key={o.id}>
                <span className="health__what">
                  {page(o)} <span className="faint">· {kind(o)}</span>
                </span>
                <span className="health__acts">
                  <Link className="btn btn--sm" to={at(`/wiki/${o.id}`)} aria-label={`Find a home for ${o.title}`}>
                    Find a home
                  </Link>
                </span>
              </li>
            )}
          />
          <HealthSection
            title="Possible duplicates"
            why="2 pages that may be 1 thing."
            rows={duplicates}
            render={(d) => {
              const key = pairKey(d.a.id, d.b.id);
              return (
                <li key={key}>
                  <span className="health__what">
                    {page(d.a)} and “{d.b.title}”{" "}
                    <span className="faint">
                      · {d.exact ? "the same name" : "nearly the same name"}; {kind(d.a)} and {kind(d.b)}
                    </span>
                  </span>
                  <span className="health__acts">
                    <Button
                      size="sm"
                      onClick={() => merge(d)}
                      busy={merging === key}
                      disabled={Boolean(merging) && merging !== key}
                      aria-label={`Merge ${d.b.title} into ${d.a.title}`}
                    >
                      Merge
                    </Button>
                    <Button size="sm" onClick={() => keepBoth(d.a.id, d.b.id)} disabled={Boolean(merging)} aria-label={`Keep both ${d.a.title} and ${d.b.title}`}>
                      Keep both
                    </Button>
                  </span>
                  {mergeError?.key === key && <InlineError>{mergeError.message}</InlineError>}
                </li>
              );
            }}
          />
          <HealthSection
            title="Stale"
            why="Not updated since a session they appeared in."
            rows={stale}
            render={(s) => (
              <li key={s.id}>
                <span className="health__what">
                  {page(s)} <span className="faint">· in Session {s.appeared_in_session}, and not updated since</span>
                </span>
                <span className="health__acts">
                  <Link className="btn btn--sm" to={at(`/wiki/${s.id}/edit`)} aria-label={`Review ${s.title}`}>
                    Review
                  </Link>
                </span>
              </li>
            )}
          />
        </div>
      )}
      <p className="faint health__foot">
        <Icon name="wiki" />{" "}
        <Link className="linkish" to={at("/wiki/deleted")}>
          Deleted articles{trashCount != null ? ` · ${trashCount}` : ""}
        </Link>
      </p>
    </Doc>
  );
}
