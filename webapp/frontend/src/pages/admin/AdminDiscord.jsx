/**
 * ADMIN-4 · Discord — legacy content, new address.
 *
 * **Departure.** The old "bot" tab drew AI models and Discord as one 49-field
 * form (`BotSettings`); there was never a Discord tab of its own to redirect
 * here (§2.1's old-tab column is empty for it). Until page 4c splits that form
 * along the new addresses, this section shares `AdminAi.jsx`'s interim mount
 * rather than drawing nothing — the bot's address, its key and (after A2)
 * its identity are all fields inside it already. Saving here and saving on
 * AI models write the same settings object, so nothing is lost either way;
 * it just reads oddly labelled "AI models" until 4c. Recorded in the PR
 * description as a question for the reviewer, with the alternative being an
 * empty placeholder page, which seemed the worse of the two.
 */

import { BotSettings } from "../Admin.jsx";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminDiscord() {
  return (
    <AdminDoc section="Discord" lead="The bot: where it runs, its token, and its key.">
      <LegacyCard>
        <BotSettings />
      </LegacyCard>
    </AdminDoc>
  );
}
