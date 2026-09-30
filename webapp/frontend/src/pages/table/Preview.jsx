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
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Banner, Busy, Button, Chip, Icon } from "../../ui/index.js";
import { fetchLoreEntry } from "../../api/campaigns.js";
import { fetchReferenceEntry } from "../../api/contentPacks.js";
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
  };
}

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
  // Opened from Find, which is a dialog: focus comes here, so where the aside
  // sits under the board (1100px and narrower) the preview scrolls into view
  // rather than opening out of sight, and a screen reader hears what opened.
  // Each new entry takes it again.
  const ref = useRef(null);
  useEffect(() => {
    ref.current?.focus();
  }, [kind, id]);
  const already = useMemo(
    () =>
      cards.find((c) => (kind === "wiki" ? c.lore_entry_id === id : c.reference_entry_id === id)) ?? null,
    [cards, kind, id],
  );

  const [state, setState] = useState({ id: null, entry: null, error: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (already) return undefined;
    let gone = false;
    // The wiki's read is the article view's: the entry is under `entry`, beside
    // its relationships and sessions.
    const fetcher =
      kind === "wiki"
        ? fetchLoreEntry(campaignId, id).then((article) => article.entry)
        : fetchReferenceEntry(id, { campaignId });
    fetcher
      .then((entry) => !gone && setState({ id, entry, error: null }))
      .catch((error) => !gone && setState({ id, entry: null, error }));
    return () => {
      gone = true;
    };
  }, [already, kind, id, campaignId, attempt]);

  const snapshot = already
    ? already.snapshot
    : state.id === id && state.entry
      ? kind === "wiki"
        ? loreToSnapshot(state.entry)
        : referenceToSnapshot(state.entry)
      : null;
  const loadFailed = !already && state.id === id && state.error;

  const [busy, setBusy] = useState(null);
  const [actError, setActError] = useState(null);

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

  const label = kind === "wiki" ? "From the wiki" : "From the rules";

  return (
    <section ref={ref} className="peek" aria-label={label} tabIndex={-1}>
      <div className="peek__head">
        <span className="label">{label}</span>
        <span className="grow" />
        <Button size="sm" variant="ghost" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </Button>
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
          Nothing on the shelf changed.
        </Banner>
      ) : !snapshot ? (
        <div className="fb fb--state">
          <Busy>Loading…</Busy>
        </div>
      ) : (
        <>
          <p className="peek__title">
            <b>{displayTitle({ snapshot })}</b> <span className="faint">{kindOf({ snapshot })}</span>
          </p>
          <CardFace card={{ snapshot }} open stage statLabel={statLabel} />
          <div className="row-wrap">
            <Button size="sm" busy={busy === "spotlight"} onClick={act("spotlight", (card) => onStage(card.id))}>
              <Icon name="spotlight" /> Spotlight
            </Button>
            <Button size="sm" busy={busy === "show"} onClick={act("show", onShowTable)}>
              <Icon name="reveal" /> {isBlock(snapshot.stats) ? SHOW_THE_TABLE : "Show the table"}
            </Button>
            {already ? (
              <Chip kind="on" icon="good">
                On the shelf
              </Chip>
            ) : (
              <Button size="sm" busy={busy === "add"} onClick={act("add")}>
                <Icon name="add" /> Add to the shelf
              </Button>
            )}
          </div>
          {!already && actError && (
            <p className="form__hint" role="alert">
              <Icon name="warning" /> {actError}
            </p>
          )}
          {kind === "rule" && already && (
            <p className="faint peek__hint">
              Added as a card. Show it and the players see only its name and what you write for them.
            </p>
          )}
        </>
      )}
    </section>
  );
}
