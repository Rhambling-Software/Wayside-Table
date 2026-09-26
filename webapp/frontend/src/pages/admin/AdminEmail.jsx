/** ADMIN-3 · Email — legacy content, new address (`?tab=settings` → here). */

import { NotificationSettings } from "../Admin.jsx";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminEmail() {
  return (
    <AdminDoc section="Email" lead="The mail server the instance sends from.">
      <LegacyCard>
        <NotificationSettings />
      </LegacyCard>
    </AdminDoc>
  );
}
