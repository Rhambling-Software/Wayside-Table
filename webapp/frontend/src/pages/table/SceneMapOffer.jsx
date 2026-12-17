/**
 * Foundry moved the players, and the table offers that scene (#689, D383; the
 * drawing's `mapOffer`).
 *
 * When the GM activates a Foundry map that is paired with one of the
 * campaign's scenes, the scene bar says so and offers to show that scene. It
 * never switches by itself, and only the GM's table asks: the route is the
 * GM's. "Not now" dismisses it until Foundry activates a map again, which is a
 * new `at`.
 */

import { useCallback, useState } from "react";
import { Banner, Button } from "../../ui/index.js";
import { fetchSceneOffer } from "../../api/sceneMaps.js";
import { usePoll } from "../../shell/usePoll.js";

export const OFFER_EVERY = 8_000;

/**
 * The offer for a session's table, and a way to put it away. A failed read
 * keeps what it had: the offer is a courtesy, never an error.
 */
export function useSceneMapOffer(sessionId) {
  const [offer, setOffer] = useState(null);
  const [dismissedAt, setDismissedAt] = useState(null);
  const ask = useCallback(() => {
    if (!sessionId) return;
    fetchSceneOffer(sessionId)
      .then((d) => setOffer(d?.offer ?? null))
      .catch(() => {});
  }, [sessionId]);
  usePoll(ask, OFFER_EVERY, { on: Boolean(sessionId) });
  const dismiss = useCallback(() => setDismissedAt(offer?.at ?? null), [offer]);
  return { offer: offer && offer.at !== dismissedAt ? offer : null, dismiss };
}

export function SceneMapOffer({ offer, onShow, onDismiss }) {
  return (
    <Banner
      icon="map"
      title={
        <>
          Foundry is showing the players <b>{offer.map_name}</b>
        </>
      }
      actions={
        <>
          <Button size="sm" onClick={onShow}>
            Show {offer.scene_name}
          </Button>
          <Button size="sm" variant="ghost" onClick={onDismiss}>
            Not now
          </Button>
        </>
      }
    >
      That map is paired with {offer.scene_name}.
    </Banner>
  );
}
