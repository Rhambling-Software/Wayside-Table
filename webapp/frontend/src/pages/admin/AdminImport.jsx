/** ADMIN-9 · Import a campaign — legacy content, new address (`?tab=import` → here). */

import { AdminImportSection } from "../Admin.jsx";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminImport() {
  return (
    <AdminDoc section="Import a campaign" lead="Bring in a Quest Board export as a new campaign.">
      <LegacyCard>
        <AdminImportSection />
      </LegacyCard>
    </AdminDoc>
  );
}
