/**
 * Showing a card to the table (TB-047 to TB-052, IS-007, IS-031, IS-096; the
 * drawing's `revealModal`).
 *
 * A card is the GM's until it is shown. This composes what the table will see
 * and picks where. **A target appears only when it can work** (D36): the
 * players' screens always can; Discord only when the campaign has a server
 * and a channel for it — exactly the server's own test — and not greyed out
 * otherwise, absent. The shared screen is a target while one is paired to the session (D115, #1552).
 *
 * The box opens with what the table would see: what the GM wrote for this
 * card, else the server's safe default (read-aloud text, the wiki summary;
 * never the GM's notes). Left alone or blank, the default is asked for rather
 * than sent, so a wiki page is read as it is at that moment (#1658). What the
 * GM writes is saved on the card, so the next reveal opens with it (TB-052).
 *
 * The one error that stays here is the 422 — nothing safe to show, or a
 * target that cannot be reached — because it can be fixed here (TB-050); any
 * other closes the dialog and is said on the page.
 */

import { useState } from "react";
import { Button, Check, Icon, Modal, Target } from "../../ui/index.js";
import { revealShelfCard } from "../../api/shelf.js";
import { displayTitle } from "./cardKinds.js";

export const PLAYERS = "players";
export const DISCORD = "discord";
export const SCREEN = "screen";

/** Whether the campaign can post to Discord: a server and a channel (D36). */
export const canDiscord = (campaign) => Boolean(campaign?.guild_id && campaign?.notification_channel_id);

export function RevealModal({ card, sessionId, campaign, screenPaired = false, onRevealed, onFailed, onClose }) {
  const discord = canDiscord(campaign);
  const [text, setText] = useState(card.player_text || card.default_player_text || "");
  const [targets, setTargets] = useState(() => [
    PLAYERS,
    ...(discord ? [DISCORD] : []),
    // A paired screen is there to be shown things, so it starts ticked.
    ...(screenPaired ? [SCREEN] : []),
  ]);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(null);
  const title = displayTitle(card);

  const toggle = (name, on) =>
    setTargets((prev) => (on ? [...new Set([...prev, name])] : prev.filter((t) => t !== name)));

  const show = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const reveal = await revealShelfCard(sessionId, card.id, {
        // Null means "the server's safe default", not "show nothing".
        playerText: text.trim() && text !== card.default_player_text ? text : null,
        targets,
      });
      setBusy(false);
      onRevealed(card, reveal);
      onClose();
    } catch (e) {
      setBusy(false);
      if (e?.status === 422) {
        setProblem(
          !text.trim()
            ? "There’s nothing for the players to see yet. Write what they see, and Quest Board shows it instead of the card."
            : e.message,
        );
      } else {
        onClose();
        onFailed(`${title} was not shown. ${e?.message || "Something went wrong on our side."}`);
      }
    }
  };

  return (
    <Modal
      open
      onClose={busy ? undefined : onClose}
      className="modal--wide"
      title={
        <>
          <Icon name="reveal" /> Show {title} to the table
        </>
      }
      actions={
        <>
          <Button onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button
            variant="primary"
            busy={busy}
            why={targets.length === 0 ? "Choose where to show it." : undefined}
            onClick={show}
          >
            {busy ? "Showing…" : "Show to the table"}
          </Button>
        </>
      }
    >
      <div className="form__row">
        <label className="form__lab" htmlFor={`reveal-${card.id}`}>
          What they see
        </label>
        <textarea
          id={`reveal-${card.id}`}
          className="field note"
          rows={3}
          value={text}
          placeholder={
            card.default_player_text ? "Leave it blank for the card’s read-aloud text or summary" : undefined
          }
          aria-invalid={problem ? true : undefined}
          aria-describedby={`reveal-${card.id}-hint`}
          onChange={(e) => setText(e.target.value)}
        />
        <p className="form__hint" id={`reveal-${card.id}-hint`} role={problem ? "alert" : undefined}>
          {problem ? (
            <>
              <Icon name="warning" /> <b>{problem}</b>
            </>
          ) : (
            "Players see only this. They don’t see the rest of the card or your notes."
          )}
        </p>
      </div>
      <fieldset className="choices">
        <legend className="form__lab">Show it on</legend>
        <Check
          label="Players’ screens"
          hint="Everyone with Quest Board open at the table."
          checked={targets.includes(PLAYERS)}
          onChange={(on) => toggle(PLAYERS, on)}
        />
        <Target can={discord}>
          <Check
            label="Discord"
            hint="The bot posts it in the campaign’s Discord channel."
            checked={targets.includes(DISCORD)}
            onChange={(on) => toggle(DISCORD, on)}
          />
        </Target>
        <Target can={screenPaired}>
          <Check
            label="The shared screen"
            hint="The TV or tablet paired to this session."
            checked={targets.includes(SCREEN)}
            onChange={(on) => toggle(SCREEN, on)}
          />
        </Target>
      </fieldset>
    </Modal>
  );
}
