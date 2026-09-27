/** ADMIN-7 · Backup — legacy content, new address (4b rebuilds it, with C). */

import { BackupSection } from "../Admin.jsx";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminBackup() {
  return (
    <AdminDoc section="Backup" lead="When the instance backs itself up, where to, and how the last runs went.">
      <LegacyCard>
        <BackupSection />
      </LegacyCard>
    </AdminDoc>
  );
}
