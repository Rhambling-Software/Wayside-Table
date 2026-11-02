/**
 * The preview beside the table (D53, IS-380, IS-023, IS-177; the drawing's
 * `preview`), opened from a Find hit that is a wiki page or a rules entry.
 *
 * It draws the entry's whole face — the same `CardFace` a shelf card uses,
 * fed a snapshot built the way the server would build one, so what is shown
 * here is what "the card it became" looks like a moment later. **Spotlight**
 * and **Show the table** put it there straight away; all three actions —
 * those two and **Add to the shelf** — first make sure it *is* a card
 * (add-then-act, idempotent per source per session), filed into the scene
 * being shown (D130). Once it is on the shelf, the panel says so instead of
 * offering to add it again, and stays open so a GM can spotlight or show it
 * a second time without reopening Find.
 *
 * A card already on the shelf needs no fetch at all: its own snapshot, from
 * `cards`, is what draws here — the same object the board already has.
 *
 * **`Peek` is the preview without the table** (#1020): the panel, the read
 * and the face, with whoever opened it saying how it closes and what can be
 * done with the entry. `Preview` is `Peek` with the table's three actions;
 * the prep sheet's Rules & bestiary and Wiki drawers (`prep/tools/Lookups.jsx`)
 * are `Peek` with Insert and a way back to the results. One component, so a
 * creature reads the same before it is inserted as it does beside the table.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Banner, Busy, Button, Chip, Icon } from "../../ui/index.js";
import { fetchLoreEntry } from "../../api/campaigns.js";
import { fetchReferenceEntry } from "../../api/contentPacks.js";
import { titleOf, displayTitle } from "./cardKinds.js";
import { addShelfCard } from "../../api/shelf.js";
import { CardFace } from "./CardFace.jsx";
import { isBlock } from "../sheet/Block.jsx";
import { SHOW_THE_TABLE } from "../../vocabulary.js";
import { displayTitle, kindOf } from "./cardKinds.js";

/** A raw lore entry, shaped the way `_lore_snapshot` would shape it. */
function loreToSnapshot(entry) {
  return {
    kind: "lore",
    entry_type: entry.entry_type,
    title: entry.title,
    summary: (entry.summary || entry.body || "").trim(),
    pronouns: entry.pronouns ?? null,
    stats: entry.stats ?? null,
    links: entry.links ?? [],
  };
}

/** The article's resolved names as the pages this reader may open, the shape
 * `RecapText` draws links from (the page's own `links` also lists wanted and
 * shared names, which are words here). */
const pageLinks = (links, campaignId) =>
  (links ?? [])
    .filter((l) => l.state === "page")
    .map((l) => ({ target: l.title, id: l.entry_id, campaign_id: campaignId }));

/** A raw reference entry, shaped the way `_rule_snapshot` would shape it. */
function referenceToSnapshot(entry) {
  return {
    kind: "rule",
    title: entry.name,
    summary: (entry.summary || entry.body_md || "").trim(),
    entry_kind: entry.kind,
    level: entry.level,
    traits: entry.traits ?? [],
    stats: entry.stats ?? null,
  };
}

/** What the panel is called: where the entry is from. */
export const peekLabel = (kind) => (kind === "wiki" ? "From the wiki" : "From the rules");

/**
 * The panel: one wiki page or rules entry, read and drawn as the card it
 * would be.
 *
 * @param target     { kind: "wiki" | "rule", id }
 * @param known      a snapshot already in hand (a shelf card's own), or null
 *                   to read the entry
 * @param close      what goes at the end of the head: the way out
 * @param onKeyDown  keys pressed anywhere in the panel (a drawer's Escape)
 * @param named      false when what opened it already names the entry (a dialog
 *                   whose title is the name, #1033): only its kind is said here
 * @param unchanged  what a read that failed left alone, in the opener's words
 * @param children   (snapshot) => what can be done with it, under the face
 */
export function Peek({
  target,
  campaignId,
  known = null,
  statLabel,
  close,
  onKeyDown,
  named = true,
  unchanged = "Nothing on the shelf changed.",
  children,
}) {
  const { kind, id } = target;
  // Focus comes here when it opens: where the panel sits below what opened
  // it (under the board at 1100px and narrower; in a drawer) it scrolls into
  // view rather than opening out of sight, and a screen reader hears what
  // opened. Each new entry takes it again.
  const ref = useRef(null);
  useEffect(() => {
    ref.current?.focus();
  }, [kind, id]);

  const [state, setState] = useState({ id: null, entry: null, error: null });
  const [attempt, setAttempt] = useState(0);
  const has = Boolean(known);

  useEffect(() => {
    if (has) return undefined;
    let gone = false;
    // The wiki's read is the article view's: the entry is under `entry`, beside
    // its relationships and sessions.
    const fetcher =
      kind === "wiki"
        ? fetchLoreEntry(campaignId, id).then((article) => ({
            ...article.entry,
            links: pageLinks(article.links, campaignId),
          }))
        : fetchReferenceEntry(id, { campaignId });
    fetcher
      .then((entry) => !gone && setState({ id, entry, error: null }))
      .catch((error) => !gone && setState({ id, entry: null, error }));
    return () => {
      gone = true;
    };
  }, [has, kind, id, campaignId, attempt]);

  const snapshot =
    known ??
    (state.id === id && state.entry
      ? kind === "wiki"
        ? loreToSnapshot(state.entry)
        : referenceToSnapshot(state.entry)
      : null);
  const loadFailed = !known && state.id === id && state.error;
  const label = peekLabel(kind);

  // Brought into view where it scrolls (#1020): in a drawer the panel opens
  // under a search box and can end below the fold of the Tools sheet, with
  // its Insert out of sight. Once when it opens, and once more when the
  // entry has arrived and the panel has grown to its real height — not on
  // every render, or pressing a button inside would move the page.
  // `nearest` moves nothing when it already fits, and it is instant (D237).
  const drawn = Boolean(snapshot) || Boolean(loadFailed);
  useEffect(() => {
    ref.current?.scrollIntoView?.({ block: "nearest", behavior: "instant" });
  }, [kind, id, drawn]);

  return (
    // The panel takes focus (above) and hears the keys of what is inside it;
    // it is a region, not a control, and has nothing of its own to press.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <section ref={ref} className="peek" aria-label={label} tabIndex={-1} onKeyDown={onKeyDown}>
      <div className="peek__head">
        <span className="label">{label}</span>
        <span className="grow" />
        {close}
      </div>
      {loadFailed ? (
        <Banner
          kind="warn"
          title="This would not load"
          actions={
            <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </Button>
          }
        >
          {unchanged}
        </Banner>
      ) : !snapshot ? (
        <div className="fb fb--state">
          <Busy>Loading…</Busy>
        </div>
      ) : (
        <>
          <p className="peek__title">
            {named && <b>{displayTitle({ snapshot })}</b>} <span className="faint">{kindOf({ snapshot })}</span>
          </p>
          <CardFace card={{ snapshot, links: snapshot.links }} open stage statLabel={statLabel} />
          {children?.(snapshot)}
        </>
      )}
    </section>
  );
}

/**
 * @param target      { kind: "wiki" | "rule", id }
 * @param cards       the session's shelf cards, to say whether this source is
 *                     already one of them and, if so, draw its own snapshot
 * @param sceneId      where "Add to the shelf" files it (D130); null for
 *                     Unfiled
 * @param onAdded(card) a card was added or restored
 * @param onStage(id)   Spotlight
 * @param onShowTable(card) Show the table
 */
export function Preview({
  target,
  cards,
  campaignId,
  sessionId,
  sceneId,
  spotForNew,
  statLabel,
  onAdded,
  onStage,
  onShowTable,
  onClose,
}) {
  const { kind, id } = target;
  const already = useMemo(
    () =>
      cards.find((c) => (kind === "wiki" ? c.lore_entry_id === id : c.reference_entry_id === id)) ?? null,
    [cards, kind, id],
  );

  const [busy, setBusy] = useState(null);
  const [actError, setActError] = useState(null);
  const [said, setSaid] = useState("");

  const ensure = useCallback(async () => {
    if (already) return already;
    // Beside the last card on screen (#980); none when there is no board.
    const position = spotForNew?.() ?? null;
    const card = await addShelfCard(sessionId, {
      card_kind: kind === "wiki" ? "lore" : "rule",
      ...(kind === "wiki" ? { lore_entry_id: id } : { reference_entry_id: id }),
      ...(sceneId ? { scene_id: sceneId } : {}),
      ...(position ? { position } : {}),
    });
    onAdded(card);
    return card;
  }, [already, sessionId, kind, id, sceneId, spotForNew, onAdded]);

  // D318: another copy of a rule already on the shelf, announced by its number.
  const addAnother = async () => {
    setBusy("another");
    setActError(null);
    setSaid("");
    try {
      const position = spotForNew?.() ?? null;
      const card = await addShelfCard(sessionId, {
        card_kind: "rule",
        reference_entry_id: id,
        another: true,
        ...(sceneId ? { scene_id: sceneId } : {}),
        ...(position ? { position } : {}),
      });
      onAdded(card);
      setSaid(`${displayTitle(card)} added to the shelf.`);
    } catch {
      setActError("It was not added to the shelf. Try again.");
    } finally {
      setBusy(null);
    }
  };

  const act = (which, after) => async () => {
    setBusy(which);
    setActError(null);
    try {
      const card = await ensure();
      after?.(card);
    } catch {
      setActError("It was not added to the shelf. Try again.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <Peek
      target={target}
      campaignId={campaignId}
      known={already?.snapshot ?? null}
      statLabel={statLabel}
      close={
        <Button size="sm" variant="ghost" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </Button>
      }
    >
      {(snapshot) => (
        <>
          <div className="row-wrap">
            <Button size="sm" busy={busy === "spotlight"} onClick={act("spotlight", (card) => onStage(card.id))}>
              <Icon name="spotlight" /> Spotlight
            </Button>
            <Button size="sm" busy={busy === "show"} onClick={act("show", onShowTable)}>
              <Icon name="reveal" /> {isBlock(snapshot.stats) ? SHOW_THE_TABLE : "Show the table"}
            </Button>
            {already ? (
              <>
                <Chip kind="on" icon="good">
                  On the shelf
                </Chip>
                {kind === "rule" && (
                  <Button
                    size="sm"
                    busy={busy === "another"}
                    aria-label={`Add another ${titleOf(already) || "copy"}`}
                    onClick={addAnother}
                  >
                    <Icon name="add" /> Add another
                  </Button>
                )}
              </>
            ) : (
              <Button size="sm" busy={busy === "add"} onClick={act("add")}>
                <Icon name="add" /> Add to the shelf
              </Button>
            )}
          </div>
          <p className="sr-only" role="status" aria-live="polite">
            {said}
          </p>
          {actError && (
            <p className="form__hint" role="alert">
              <Icon name="warning" /> {actError}
            </p>
          )}
          {kind === "rule" && already && (
            <p className="faint peek__hint">
              Added as a card. Players see only its name and what you write for them.
            </p>
          )}
        </>
      )}
    </Peek>
  );
}
