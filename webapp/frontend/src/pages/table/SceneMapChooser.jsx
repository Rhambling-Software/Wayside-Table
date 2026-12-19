/**
 * Choosing the Foundry map a scene pairs with (#689, D383, D386; the drawing's
 * `mapPicker`).
 *
 * The maps are the connected world's. One map pairs with one scene, so a map
 * that another scene has says so, and choosing it here moves it.
 */

import { useState } from "react";
import { Button, Icon, Modal } from "../../ui/index.js";

export function SceneMapChooser({ scene, world, maps, onCancel, onPair }) {
  const [chosen, setChosen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const pair = async () => {
    if (!chosen || busy) return;
    setBusy(true);
    setError(null);
    const failed = await onPair(chosen);
    // On success the parent closes this; on a failure it says why.
    if (failed) {
      setBusy(false);
      setError(failed);
    }
  };

  return (
    <Modal
      open
      onClose={onCancel}
      title={`Pair a Foundry map with ${scene.name}`}
      actions={
        <>
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} disabled={!chosen} onClick={pair}>
            Pair the map
          </Button>
        </>
      }
    >
      <p className="muted" style={{ margin: 0 }}>
        The maps in your Foundry world, <i>{world}</i>.
      </p>
      <ul className="list" role="radiogroup" aria-label="Foundry maps">
        {maps.map((m) => {
          const elsewhere = m.scene_id && m.scene_id !== scene.id ? m.scene_name : null;
          return (
            <li key={m.id}>
              <label className="list__main" style={{ display: "flex", gap: "var(--sp-2)", alignItems: "center" }}>
                <input
                  type="radio"
                  name="foundry-map"
                  checked={chosen === m.id}
                  onChange={() => setChosen(m.id)}
                />
                <span>
                  <span className="list__title">{m.name}</span>
                  {elsewhere && (
                    <span className="list__sub" style={{ display: "block" }}>
                      Paired with {elsewhere}. Choosing it here moves it.
                    </span>
                  )}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {error && (
        <p className="scn__err" role="alert">
          <Icon name="warning" /> {error}
        </p>
      )}
    </Modal>
  );
}
