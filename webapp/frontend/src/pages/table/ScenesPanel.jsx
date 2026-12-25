/**
 * Scenes in this campaign (IS-318, IS-319, D33; the drawing's `scenesPanel`).
 *
 * A scene is the campaign's, and lasts beyond tonight: "the docks are the
 * docks next month too". Here a GM names one before it has anything in it
 * (IS-319), renames one in place — an ordinary edit, saved when the field is
 * left or Enter is pressed — puts them in the scene bar's order, and deletes
 * one. **Deleting is immediate, with an Undo** (D12): the server keeps the
 * scene (a soft delete), its cards read as Unfiled but remember it, and the
 * undo files them all back.
 *
 * **Pairing with a Foundry map** (#689, D383, D386) is done here and only
 * here. A row says "Paired with <map> · Unpair", or, when the world no longer
 * has that map, "Foundry no longer has its map, <name> · Pair another map".
 * "Pair a Foundry map" is there only while a world is open and has maps (D36:
 * no link to nowhere); a pairing already made still shows, and can be undone,
 * with no world open. A scene's count is tonight's cards, as the bar's is.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Banner, Button, Icon, Modal } from "../../ui/index.js";
import { createScene, fetchScenes, updateScene } from "../../api/scenes.js";
import { fetchFoundryMaps, pairSceneMap, unpairSceneMap } from "../../api/sceneMaps.js";
import { SceneMapChooser } from "./SceneMapChooser.jsx";

const tonight = (n) => (n === 0 ? "Empty" : `${n} ${n === 1 ? "card" : "cards"} tonight`);

/** Why a name was refused, in the server's words where it has them. */
function refused(e) {
  if ((e?.status === 409 || e?.status === 422) && e.message) return e.message;
  return "Wayside Table couldn’t save the name. Try again.";
}

/**
 * What a row says of its map, after "3 cards tonight": paired, gone from the
 * world, or the way to pair one. Nothing while no world is open and nothing is
 * paired.
 */
function Pairing({ scene, maps, canPair, onChoose, onUnpair }) {
  const paired = scene.foundry_scene_id;
  if (paired) {
    const live = maps?.connected ? maps.maps.find((m) => m.id === paired) : null;
    const name = live?.name ?? scene.foundry_scene_name ?? "";
    if (maps?.connected && !live) {
      return (
        <>
          {" · "}
          <Icon name="warning" /> Foundry no longer has its map, <i>{name}</i>
          {canPair && (
            <>
              {" · "}
              <button type="button" className="linkish" onClick={() => onChoose(scene)}>
                Pair another map
              </button>
            </>
          )}
        </>
      );
    }
    return (
      <>
        {" · "}
        <Icon name="map" /> Paired with <b>{name}</b>
        {" · "}
        <button type="button" className="linkish" onClick={() => onUnpair(scene)}>
          Unpair
        </button>
      </>
    );
  }
  if (!canPair) return null;
  return (
    <>
      {" · "}
      <button type="button" className="linkish" onClick={() => onChoose(scene)}>
        Pair a Foundry map
      </button>
    </>
  );
}

function SceneRow({ scene, n, first, last, busy, maps, canPair, onRename, onMove, onDelete, onChoose, onUnpair }) {
  const [name, setName] = useState(scene.name);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  // A rename that came back from the server (cleaned) is what the field shows.
  const [was, setWas] = useState(scene.name);
  if (scene.name !== was) {
    setWas(scene.name);
    setName(scene.name);
  }

  const commit = async () => {
    const next = name.trim();
    if (!next) {
      // A scene has a name; an empty field is a slip, not a request.
      setName(scene.name);
      setError(null);
      return;
    }
    if (next === scene.name) {
      setError(null);
      return;
    }
    setSaving(true);
    setError(null);
    const failed = await onRename(scene, next);
    setSaving(false);
    if (failed) setError(failed);
  };

  const label = scene.name || "Untitled scene";
  return (
    <li className="scn__row" data-scene-id={scene.id}>
      <div className="scn__main">
        <input
          className="field"
          aria-label={`Scene name: ${label}`}
          value={name}
          maxLength={120}
          readOnly={saving}
          aria-invalid={error ? true : undefined}
          onChange={(e) => setName(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commit();
            } else if (e.key === "Escape" && name !== scene.name) {
              // Put the name back; Escape again closes the panel.
              e.preventDefault();
              setName(scene.name);
              setError(null);
            }
          }}
        />
        <span className="scn__meta">
          {saving ? (
            <>
              <span className="spin" aria-hidden="true" /> Saving…
            </>
          ) : (
            <>
              {tonight(n)}
              <Pairing
                scene={scene}
                maps={maps}
                canPair={canPair}
                onChoose={onChoose}
                onUnpair={async (sc) => {
                  const failed = await onUnpair(sc);
                  setError(failed);
                }}
              />
            </>
          )}
        </span>
        {error && (
          <span className="scn__err" role="alert">
            <Icon name="warning" /> {error}
          </span>
        )}
      </div>
      <span className="scn__acts">
        {/* At the end of the list these stay where focus is — a button that
            vanished from the tab order under the finger would drop focus —
            and say they can go no further by being off, which the row's
            place already makes plain. */}
        <Button
          size="sm"
          variant="ghost"
          aria-label={`Move ${label} up`}
          aria-disabled={first || undefined}
          onClick={() => !first && onMove(scene, -1)}
        >
          <span aria-hidden="true">↑</span>
        </Button>
        <Button
          size="sm"
          variant="ghost"
          aria-label={`Move ${label} down`}
          aria-disabled={last || undefined}
          onClick={() => !last && onMove(scene, 1)}
        >
          <span aria-hidden="true">↓</span>
        </Button>
        <Button size="sm" variant="ghost" busy={busy} aria-label={`Delete ${label}`} onClick={() => onDelete(scene)}>
          Delete
        </Button>
      </span>
    </li>
  );
}

/** A scene being named for the first time: made on Enter or on leaving the field. */
function NewSceneRow({ onMake, onCancel }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const ref = useRef(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);

  const commit = async () => {
    const next = name.trim();
    if (!next) {
      onCancel();
      return;
    }
    if (busy) return;
    setBusy(true);
    setError(null);
    const failed = await onMake(next);
    setBusy(false);
    if (failed) setError(failed);
  };

  return (
    <li className="scn__row">
      <div className="scn__main">
        <input
          ref={ref}
          className="field"
          aria-label="New scene name"
          placeholder="A new scene"
          value={name}
          maxLength={120}
          readOnly={busy}
          aria-invalid={error ? true : undefined}
          onChange={(e) => setName(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commit();
            } else if (e.key === "Escape") {
              e.preventDefault();
              onCancel();
            }
          }}
        />
        <span className="scn__meta">
          {busy ? (
            <>
              <span className="spin" aria-hidden="true" /> Making it…
            </>
          ) : (
            "Empty"
          )}
        </span>
        {error && (
          <span className="scn__err" role="alert">
            <Icon name="warning" /> {error}
          </span>
        )}
      </div>
    </li>
  );
}

export function ScenesPanel({
  campaignId,
  sessionId,
  scenes,
  counts,
  setScenes,
  notice,
  deletingId,
  undoing,
  onDelete,
  onUndo,
  onRetry,
  onClose,
}) {
  const [adding, setAdding] = useState(false);
  const [moveError, setMoveError] = useState(null);
  // The connected world's maps, read when the panel opens and after a pairing.
  // A failed read is "no world": nothing about maps is offered (D36).
  const [maps, setMaps] = useState(null);
  const [choosing, setChoosing] = useState(null);
  const loadMaps = useCallback(
    () =>
      fetchFoundryMaps(campaignId)
        .then((d) => setMaps(d?.connected ? d : null))
        .catch(() => setMaps(null)),
    [campaignId],
  );
  useEffect(() => {
    loadMaps();
  }, [loadMaps]);
  const canPair = maps?.connected === true && maps.maps.length > 0;
  // A deleted scene's row, and its Delete button with it, is gone: focus goes
  // to the Undo that brings it back rather than falling to the page.
  // And once it is back, to its name.
  const undoRef = useRef(null);
  const listRef = useRef(null);
  const lastDeleted = useRef(null);
  const deletedId = notice?.undoScene?.id ?? null;
  useEffect(() => {
    if (deletedId) {
      lastDeleted.current = deletedId;
      undoRef.current?.focus();
    } else if (lastDeleted.current) {
      listRef.current?.querySelector(`[data-scene-id="${lastDeleted.current}"] input`)?.focus();
      lastDeleted.current = null;
    }
  }, [deletedId]);

  const rename = async (scene, name) => {
    try {
      const saved = await updateScene(campaignId, scene.id, { name });
      setScenes((prev) => prev.map((s) => (s.id === scene.id ? { ...s, ...saved } : s)));
      return null;
    } catch (e) {
      return refused(e);
    }
  };

  const make = async (name) => {
    try {
      const made = await createScene(campaignId, { name });
      setScenes((prev) => (prev.some((s) => s.id === made.id) ? prev : [...prev, made]));
      setAdding(false);
      return null;
    } catch (e) {
      return refused(e);
    }
  };

  /** A paired scene takes the map; whichever scene held it lets go (one map, one scene). */
  const applyPairing = (saved) =>
    setScenes((prev) =>
      prev.map((s) => {
        if (s.id === saved.id) return { ...s, ...saved };
        if (saved.foundry_scene_id && s.foundry_scene_id === saved.foundry_scene_id) {
          return { ...s, foundry_scene_id: null, foundry_scene_name: null };
        }
        return s;
      }),
    );

  const pairMap = async (mapId) => {
    try {
      applyPairing(await pairSceneMap(campaignId, choosing.id, mapId));
      setChoosing(null);
      loadMaps();
      return null;
    } catch (e) {
      return refused(e);
    }
  };

  const unpair = async (scene) => {
    try {
      applyPairing(await unpairSceneMap(campaignId, scene.id));
      loadMaps();
      return null;
    } catch (e) {
      return refused(e);
    }
  };

  /**
   * One place up or down. The bar's order is `sort`, so the whole list is
   * numbered afresh and only the scenes whose number changed are saved —
   * which also settles two scenes that shared a number.
   */
  const move = async (scene, dir) => {
    const at = scenes.findIndex((s) => s.id === scene.id);
    const to = at + dir;
    if (at < 0 || to < 0 || to >= scenes.length) return;
    const before = scenes;
    const order = [...scenes];
    [order[at], order[to]] = [order[to], order[at]];
    const next = order.map((s, i) => ({ ...s, sort: i }));
    setScenes(next);
    setMoveError(null);
    const changed = next.filter((s) => before.find((b) => b.id === s.id)?.sort !== s.sort);
    try {
      await Promise.all(changed.map((s) => updateScene(campaignId, s.id, { sort: s.sort })));
    } catch {
      // Some of them may have been saved, so the order is read, not assumed.
      const now = await fetchScenes(campaignId, { sessionId }).catch(() => null);
      setScenes(Array.isArray(now) ? now : before);
      setMoveError(
        Array.isArray(now)
          ? `Wayside Table couldn’t finish moving ${scene.name}. This is the order now. Try again.`
          : `Wayside Table couldn’t move ${scene.name}. Reload the page to see the order it has now.`,
      );
    }
  };

  return (
    <>
    <Modal
      open
      onClose={onClose}
      title="Scenes in this campaign"
      className="modal--wide"
      actions={
        <Button variant="primary" onClick={onClose}>
          Close
        </Button>
      }
    >
      <p className="muted scn__intro">A scene stays in the campaign after this session.</p>
      {/* A delete, with its Undo, or what did not work — the page's own
          banner, shown here too because this dialog covers the page. */}
      {notice && (
        <Banner
          kind={notice.kind}
          title={notice.title}
          actions={
            notice.undoScene ? (
              <Button ref={undoRef} size="sm" busy={undoing} onClick={onUndo}>
                Undo
              </Button>
            ) : notice.retry ? (
              <Button size="sm" onClick={onRetry}>
                Try again
              </Button>
            ) : null
          }
        >
          {notice.text}
        </Banner>
      )}
      {moveError && (
        <Banner kind="warn" title="Wayside Table couldn’t reorder the scenes">
          {moveError}
        </Banner>
      )}
      {scenes.length > 0 || adding ? (
        <ul className="scn" ref={listRef}>
          {scenes.map((s, i) => (
            <SceneRow
              key={s.id}
              scene={s}
              n={counts.get(s.id) ?? 0}
              first={i === 0}
              last={i === scenes.length - 1}
              busy={deletingId === s.id}
              maps={maps}
              canPair={canPair}
              onRename={rename}
              onMove={move}
              onDelete={onDelete}
              onChoose={setChoosing}
              onUnpair={unpair}
            />
          ))}
          {adding && <NewSceneRow onMake={make} onCancel={() => setAdding(false)} />}
        </ul>
      ) : (
        <p className="faint scn__none">This campaign has no scenes yet.</p>
      )}
      {!adding && (
        <Button size="sm" variant="ghost" className="scn__new" onClick={() => setAdding(true)}>
          <Icon name="add" /> New scene
        </Button>
      )}
      <p className="form__hint">
        <Icon name="good" /> Deleting a scene keeps its cards. They go to “Unfiled”, and Undo files them back.
      </p>
    </Modal>
    {choosing && canPair && (
      <SceneMapChooser
        scene={choosing}
        world={maps.world}
        maps={maps.maps}
        onCancel={() => setChoosing(null)}
        onPair={pairMap}
      />
    )}
    </>
  );
}
