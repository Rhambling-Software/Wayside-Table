/**
 * ADMIN-11 · Content packs, instance scope — legacy content, new address
 * (4d rebuilds it onto lane 3's `CampaignSettingsPacks.jsx` pieces).
 */

import { useEffect, useState } from "react";
import ContentPacks from "../../components/ContentPacks.jsx";
import { fetchAdminUsers } from "../../api/auth.js";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminPacks() {
  // Who imported a pack (#553): the pack API returns `imported_by` as a bare
  // id, and this page has every account on the instance in hand — the same
  // trade the legacy page made.
  const [importerNames, setImporterNames] = useState({});

  useEffect(() => {
    let alive = true;
    fetchAdminUsers()
      .then((users) => {
        if (alive) setImporterNames(Object.fromEntries(users.map((u) => [u.id, u.effective_display_name])));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, []);

  return (
    <AdminDoc section="Content packs" lead="Rules and bestiary content every campaign here can look things up in.">
      <LegacyCard>
        <ContentPacks scope="instance" isAdmin importerNames={importerNames} />
      </LegacyCard>
    </AdminDoc>
  );
}
