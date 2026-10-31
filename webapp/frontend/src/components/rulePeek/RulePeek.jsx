/**
 * RulePeek — a rules entry, opened in place (#1033).
 *
 * The campaign's search finds rules, and the app has no page for one: a rule
 * is read where it was found. This is that, for the three places a search hit
 * can be chosen from outside the table and the prep sheet — the app bar's
 * panel, the wiki's own box, and the page of results.
 *
 * It is the preview the table and the prep drawers already use
 * (`pages/table/Preview.jsx`'s `Peek`: the entry read through the same
 * endpoint, drawn as the card it would be — a rule as its text, a creature as
 * its block), in a dialog rather than beside a board or inside a drawer.
 * Nothing about it is prep's or the table's: `Peek` needs the entry and the
 * campaign and nothing else, so nothing had to be taken out of either.
 *
 * The dialog is named for the rule — its title is the rule's name — so `Peek`
 * is told not to say the name a second time (`named={false}`) and keeps only
 * what kind of thing it is. Closing it is the `Modal`'s: Escape or Close, and
 * focus goes back to the row it was opened from.
 *
 * Loaded on demand (`useRulePeek.jsx`): the card's face brings the stat-block
 * renderer with it, and the frame is on every screen.
 */

import { Button, Chip, Modal } from "../../ui/index.js";
import { Peek } from "../../pages/table/Preview.jsx";
import "./RulePeek.css";

export default function RulePeek({ rule, campaignId, onClose }) {
  return (
    <Modal
      open
      onClose={onClose}
      title={rule.title}
      className="rule-peek"
      stickyFoot
      actions={<Button onClick={onClose}>Close</Button>}
    >
      <Peek
        target={{ kind: "rule", id: rule.id }}
        campaignId={campaignId}
        named={false}
        unchanged="Nothing has changed."
      >
        {() =>
          rule.gm ? (
            <div>
              <Chip kind="gm" icon="gm-only">
                GMs only
              </Chip>
            </div>
          ) : null
        }
      </Peek>
    </Modal>
  );
}
