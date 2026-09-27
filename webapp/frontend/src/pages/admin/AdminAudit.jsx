/** ADMIN-10 · Audit log — legacy content, new address (`?tab=auditlog` → here). */

import { AuditLogSection } from "../Admin.jsx";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminAudit() {
  return (
    <AdminDoc section="Audit log" lead="Who did what, and when.">
      <LegacyCard>
        <AuditLogSection />
      </LegacyCard>
    </AdminDoc>
  );
}
