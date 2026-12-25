/**
 * Handouts (WIKI-14, lane 8 page P6, #734; the drawing's `handouts`,
 * 6d:637-676, and WJ `handouts`, `wiki.js:1215-1243`).
 *
 * A handout is a `document` page with a file attached (IS-095), shown through
 * the same reveal Table mode uses (IS-096, lane 8 PR 5's `…/reveals`).
 *
 * **The GM's page** lists every handout by session with who each went to, the
 * ones not shown yet first ("Not revealed yet · GM prep"), and a reveal with no
 * session is "Between sessions" (W8). "Show it" and "Take it back" are here,
 * and on the handout's own page.
 *
 * **A player's page** lists what was shown to her, by session, from the
 * server's own `GET /campaigns/{cid}/handouts` (#916): each piece of a torn
 * letter on its own line, "Only you" on the ones for her alone (IS-097). A
 * live reveal also opens the handout's page to her, so every title is a link.
 * The handouts she added herself follow, and "Add one" is there where the
 * campaign's Who may edit lets her write pages directly (IS-099); hers start
 * as just her and the GMs (§3.8).
 *
 * Files are only ever read through the authorised files route (W7).
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import {
  AudiencePill,
  Banner,
  Busy,
  Button,
  Chip,
  Doc,
  Field,
  Icon,
  InlineError,
  Label,
  Modal,
  useAsync,
} from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useRoster } from "../discussions/useTalk.js";
import { createLoreEntry, uploadLoreAttachment } from "../../api/campaigns.js";
import { fetchEveryPage } from "../../wiki/everyPage.js";
import { fetchSessions } from "../../api/sessions.js";
import {
  createHandoutReveal,
  fetchAttachments,
  fetchHandoutReveals,
  fetchMyHandouts,
  fetchWikiSettings,
  revokeHandoutReveal,
} from "../../api/handouts.js";
import { RevealDialog, TakeBackDialog, isJustYou, kindTag, whenShown } from "../../wiki/handouts.jsx";
import { focusIfLost, rowPlace } from "../../utils/focusSoon.js";
import "../../wiki/handouts.css";

/** A handout's own link, wherever on the page its tile now is. */
const tileLink = (entryId) => document.querySelector(`[data-handout="${entryId}"]`);

/** Every document page this reader can read that carries a file, with its
 *  files and — for a GM — its live reveals. */
async function loadHandouts(campaignId, gm) {
  const docs = await fetchEveryPage(campaignId, { entryType: "document" }, { cache: false });
  const rows = await Promise.all(
    (Array.isArray(docs) ? docs : []).map(async (entry) => {
      const attachments = await fetchAttachments(campaignId, entry.id, { cache: false });
      if (!attachments?.length) return null;
      const reveals = gm ? await fetchHandoutReveals(campaignId, entry.id) : [];
      return { entry, attachments, reveals: reveals ?? [] };
    }),
  );
  return rows.filter(Boolean);
}

/** A player's: the server's groups of what was shown to her, one tile per
 *  handout with each piece shown to her in that group, then the ones she
 *  added herself and has not been shown back. */
async function loadForPlayer(campaignId, me) {
  const [groups, docs] = await Promise.all([
    fetchMyHandouts(campaignId),
    fetchEveryPage(campaignId, { entryType: "document" }, { cache: false }),
  ]);
  const shownIds = new Set();
  const shown = (Array.isArray(groups) ? groups : []).map((g) => {
    const byEntry = new Map();
    for (const h of g.handouts ?? []) {
      shownIds.add(h.lore_entry_id);
      if (!byEntry.has(h.lore_entry_id)) {
        byEntry.set(h.lore_entry_id, {
          entry: { id: h.lore_entry_id, title: h.title },
          attachments: h.files ?? [],
          shown: [],
        });
      }
      byEntry.get(h.lore_entry_id).shown.push({ id: h.reveal_id, piece_label: h.piece_label, audience: h.audience });
    }
    return { key: g.session_id ?? "between", label: playerGroupLabel(g), items: [...byEntry.values()] };
  });
  const own = (Array.isArray(docs) ? docs : []).filter((d) => d.created_by === me && !shownIds.has(d.id));
  const mine = (
    await Promise.all(
      own.map(async (entry) => {
        const attachments = await fetchAttachments(campaignId, entry.id, { cache: false });
        return attachments?.length ? { entry, attachments, shown: [], own: true } : null;
      }),
    )
  ).filter(Boolean);
  return { groups: shown.filter((g) => g.items.length), mine };
}

function playerGroupLabel(g) {
  if (!g.session_id) return "Between sessions";
  if (g.session_number == null) return g.session_title || "A session";
  return g.session_title ? `Session ${g.session_number} · ${g.session_title}` : `Session ${g.session_number}`;
}

/** The GM's groups: not shown yet first, then each session (or "between
 *  sessions") newest reveal first. A handout shown in pieces sits in each
 *  group it was shown in, with that group's pieces. */
function groupForGm(handouts, sessions) {
  const prep = [];
  const groups = new Map();
  for (const h of handouts) {
    if (!h.reveals.length) {
      prep.push({ ...h, shown: [] });
      continue;
    }
    const bySession = new Map();
    for (const r of h.reveals) {
      const key = r.session_id ?? "between";
      if (!bySession.has(key)) bySession.set(key, []);
      bySession.get(key).push(r);
    }
    for (const [key, shown] of bySession) {
      if (!groups.has(key)) groups.set(key, { key, latest: 0, items: [] });
      const g = groups.get(key);
      g.items.push({ ...h, shown });
      for (const r of shown) g.latest = Math.max(g.latest, Date.parse(r.revealed_at) || 0);
    }
  }
  const ordered = [...groups.values()].sort((a, b) => b.latest - a.latest);
  return {
    prep,
    groups: ordered.map((g) => ({
      ...g,
      label: g.key === "between" ? "Between sessions" : groupLabel(g.key, sessions),
    })),
  };
}

function groupLabel(sessionId, sessions) {
  const s = (sessions ?? []).find((x) => x.id === sessionId);
  const name = whenShown(sessionId, sessions);
  return s?.title && s.number != null ? `${name} · ${s.title}` : name;
}

/* ── One tile ─────────────────────────────────────────────────────────── */

function Tile({ campaignId, handout, gm, me, onShow, onTakeBack }) {
  const { entry, attachments, shown } = handout;
  // A handout shown to a player may be a page with no file of its own: its
  // text is the handout. It is listed all the same, as a page.
  const att = attachments[0] ?? null;
  const prep = gm && !shown?.length;
  return (
    <li className={prep ? "hout hout--prep" : "hout"}>
      <span className={`hout__thumb hout__thumb--${att?.kind ?? "text"}`} aria-hidden="true">
        <Icon name="handouts" />
      </span>
      <div className="hout__body">
        <div className="hout__title">
          <Link className="linkish" data-handout={entry.id} to={`/campaigns/${campaignId}/wiki/${entry.id}`}>
            {entry.title}
          </Link>
        </div>
        <div className="hout__meta">
          <span className="hout__tag">{att ? kindTag(att) : "Page"}</span>
        </div>
        {gm ? (
          prep ? (
            <div className="hout__vis">
              <span className="faint">Not revealed</span>
              <Button size="sm" onClick={() => onShow(handout)}>
                Show it
              </Button>
            </div>
          ) : (
            <ul className="hout__shown">
              {shown.map((r) => (
                <li key={r.id}>
                  {r.piece_label && <b>{r.piece_label}</b>}
                  <span className="faint">Revealed to</span>
                  <AudiencePill audience={r.audience} me={me} />
                  <Button
                    size="sm"
                    variant="ghost"
                    data-rowact="takeback"
                    onClick={(e) => onTakeBack(handout, r, rowPlace(e.currentTarget, () => tileLink(entry.id)))}
                  >
                    Take it back
                  </Button>
                </li>
              ))}
            </ul>
          )
        ) : handout.own ? (
          <div className="hout__vis">
            <span className="faint">Added by you</span>
            <AudiencePill audience={entry.audience} me={me} />
          </div>
        ) : (
          <ul className="hout__shown">
            {shown.map((r) => (
              <li key={r.id}>
                {r.piece_label && <b>{r.piece_label}</b>}
                {isJustYou(r.audience, me) ? (
                  <Chip kind="on">Only you</Chip>
                ) : (
                  <AudiencePill audience={r.audience} me={me} />
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  );
}

/* ── A new handout / Add one ──────────────────────────────────────────── */

function NewHandoutDialog({ open, onClose, onMade, campaignId, gm }) {
  const [title, setTitle] = useState("");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [made, setMade] = useState(null);

  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setTitle("");
      setFile(null);
      setError(null);
      setMade(null);
    }
  }

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      // Made once: a file that failed to attach is attached to the same page
      // on the next try, never to a second one.
      const entry =
        made ??
        (await createLoreEntry(campaignId, {
          entry_type: "document",
          title: title.trim(),
          body: "",
          // A GM's handout starts as GM prep, until it is shown (§3.8).
          // Hers: just her and the GMs (§3.8, #916).
          audience: { kind: gm ? "gm" : "mine" },
        }));
      setMade(entry);
      await uploadLoreAttachment(campaignId, entry.id, file);
      onMade?.(entry);
      onClose();
    } catch (err) {
      setError(err?.message || "Wayside Table couldn’t add it. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const why = !title.trim() ? "Give it a name." : !file ? "Choose a file." : undefined;
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={gm ? "A new handout" : "Add a handout"}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={save} busy={busy} why={why}>
            Add it
          </Button>
        </>
      }
    >
      <Field label="Its name" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} disabled={Boolean(made)} />
      <Field
        label="The file"
        type="file"
        accept="image/*,application/pdf,text/plain"
        hint="An image, a PDF or plain text."
        onChange={(e) => setFile(e.target.files?.[0] ?? null)}
      />
      {!gm && <p className="faint" style={{ margin: 0 }}>Only you and the GMs can read it.</p>}
      {error && <InlineError>{error}</InlineError>}
    </Modal>
  );
}

/* ── The page ─────────────────────────────────────────────────────────── */

export default function Handouts() {
  const { id: campaignId } = useParams();
  const { gm, known, failed: roleFailed, retry: retryRole } = useIsGm(campaignId);
  const { user } = useAuth();
  const me = user?.id ?? null;
  const roster = useRoster(gm ? campaignId : null, me);

  const [sessions, setSessions] = useState([]);
  const [mayCreate, setMayCreate] = useState(null);
  const [showing, setShowing] = useState(null);
  const [taking, setTaking] = useState(null);
  const [takeBusy, setTakeBusy] = useState(false);
  const [takeError, setTakeError] = useState(null);
  const [adding, setAdding] = useState(false);

  const load = useAsync(() => (gm ? loadHandouts(campaignId, true) : loadForPlayer(campaignId, me)), { keep: true });
  const { run } = load;
  useEffect(() => {
    if (known) run();
  }, [run, known, gm, campaignId, me]);

  useEffect(() => {
    let gone = false;
    fetchSessions(campaignId)
      .then((s) => !gone && setSessions(Array.isArray(s) ? s : []))
      .catch(() => {});
    fetchWikiSettings(campaignId)
      .then((s) => !gone && setMayCreate(s?.viewer_may_create ?? null))
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, [campaignId]);

  const takeBack = useCallback(async () => {
    setTakeBusy(true);
    setTakeError(null);
    try {
      await revokeHandoutReveal(campaignId, taking.reveal.id);
      setTaking(null);
      await run();
      taking.moveOn();
    } catch (err) {
      setTakeError(err?.message || "Wayside Table couldn’t take it back. Try again.");
    } finally {
      setTakeBusy(false);
    }
  }, [campaignId, taking, run]);

  const handouts = useMemo(() => (gm && Array.isArray(load.result) ? load.result : []), [gm, load.result]);
  const grouped = useMemo(
    () => (gm ? groupForGm(handouts, sessions) : Array.isArray(load.result) ? null : load.result),
    [gm, handouts, sessions, load.result],
  );
  // A GM's answer is a list and a player's is not, so an answer kept from
  // before the role changed isn't drawn as the other's.
  const loaded = Boolean(load.result) && Array.isArray(load.result) === gm;
  const empty = gm ? !handouts.length : !grouped?.groups.length && !grouped?.mine.length;

  // "Add one" only where a player's page is a page and not a suggestion: a
  // suggestion cannot carry a file (D233).
  const canAdd = gm || mayCreate === "edit";

  const head = {
    className: "qb qb-wiki",
    label: "The wiki",
    title: "Handouts",
    lead: gm
      ? "Everything you have shown the table, by session, and who each one went to."
      : "Everything shown to you. Some were for you alone.",
    meta: canAdd ? (
      <Button variant="ghost" size="sm" onClick={() => setAdding(true)}>
        <Icon name="add" /> {gm ? "A new handout" : "Add one"}
      </Button>
    ) : undefined,
  };

  const notLoaded = roleFailed || load.failed;
  let body;
  if (!loaded) {
    body = notLoaded ? null : <Busy>Loading the handouts…</Busy>;
  } else if (empty) {
    body = <p className="muted">{gm ? "No handouts yet." : "Nothing has been shown to you yet."}</p>;
  } else if (gm) {
    body = (
      <div className="houts">
        {grouped.prep.length > 0 && (
          <section className="houts__group houts__group--prep" aria-labelledby="houts-prep">
            <div className="houts__h">
              <Label id="houts-prep">Not revealed yet</Label> <Chip kind="gm">GM prep</Chip>
            </div>
            <ul className="houts__tiles">
              {grouped.prep.map((h) => (
                <Tile key={h.entry.id} campaignId={campaignId} handout={h} gm me={me} onShow={setShowing} />
              ))}
            </ul>
          </section>
        )}
        {grouped.groups.map((g) => (
          <section key={g.key} className="houts__group" aria-labelledby={`houts-${g.key}`}>
            <div className="houts__h">
              <Label id={`houts-${g.key}`}>{g.label}</Label>
            </div>
            <ul className="houts__tiles">
              {g.items.map((h) => (
                <Tile
                  key={h.entry.id}
                  campaignId={campaignId}
                  handout={h}
                  gm
                  me={me}
                  onShow={setShowing}
                  onTakeBack={(handout, reveal, moveOn) => {
                    setTakeError(null);
                    setTaking({ handout, reveal, moveOn });
                  }}
                />
              ))}
            </ul>
          </section>
        ))}
      </div>
    );
  } else {
    body = (
      <div className="houts">
        {grouped.groups.map((g) => (
          <section key={g.key} className="houts__group" aria-labelledby={`houts-${g.key}`}>
            <div className="houts__h">
              <Label id={`houts-${g.key}`}>{g.label}</Label>
            </div>
            <ul className="houts__tiles">
              {g.items.map((h) => (
                <Tile key={h.entry.id} campaignId={campaignId} handout={h} gm={false} me={me} />
              ))}
            </ul>
          </section>
        ))}
        {grouped.mine.length > 0 && (
          <section className="houts__group" aria-labelledby="houts-mine">
            <div className="houts__h">
              <Label id="houts-mine">Added by you</Label>
            </div>
            <ul className="houts__tiles">
              {grouped.mine.map((h) => (
                <Tile key={h.entry.id} campaignId={campaignId} handout={h} gm={false} me={me} />
              ))}
            </ul>
          </section>
        )}
      </div>
    );
  }

  return (
    <Doc {...head}>
      <div className="houts-page">
        {notLoaded && (
          <Banner kind="warn" title="The handouts didn’t load" actions={<Button onClick={roleFailed ? retryRole : load.retry}>Try again</Button>}>
            Nothing has been lost.
          </Banner>
        )}
        {body}
      </div>

      {gm && showing && (
        <RevealDialog
          open
          onClose={() => setShowing(null)}
          onShown={async () => {
            const { id } = showing.entry;
            await run();
            // Its tile has moved to the session it was shown in.
            focusIfLost(() => tileLink(id));
          }}
          campaignId={campaignId}
          entry={showing.entry}
          attachment={showing.attachments[0]}
          roster={roster}
          sessions={sessions}
          create={createHandoutReveal}
        />
      )}
      {gm && (
        <TakeBackDialog
          reveal={taking?.reveal ?? null}
          title={taking?.handout.entry.title ?? ""}
          busy={takeBusy}
          error={takeError}
          onClose={() => setTaking(null)}
          onConfirm={takeBack}
        />
      )}
      {canAdd && (
        <NewHandoutDialog open={adding} onClose={() => setAdding(false)} onMade={() => run()} campaignId={campaignId} gm={gm} />
      )}
    </Doc>
  );
}
