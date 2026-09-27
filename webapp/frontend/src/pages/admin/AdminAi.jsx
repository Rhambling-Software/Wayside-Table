/**
 * ADMIN-4 · AI models — legacy content, new address (4c splits `BotSettings`'s
 * 49 fields into AI models, AI usage & speed and Discord, per address). Both
 * old tabs that fed it, `bot` and `lore`, redirect here (§2.1).
 */

import { BotSettings, LorePipelineSection } from "../Admin.jsx";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminAi() {
  return (
    <AdminDoc
      section="AI models"
      lead="The transcriber and the summariser, what they can do, and whether campaigns may bring their own."
    >
      <LegacyCard>
        <BotSettings />
      </LegacyCard>
      <LegacyCard style={{ marginTop: "var(--sp-5)" }}>
        <LorePipelineSection />
      </LegacyCard>
    </AdminDoc>
  );
}
