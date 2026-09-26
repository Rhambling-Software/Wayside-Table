/**
 * ADMIN-5/6 · Recording & retention — legacy content, new address (4b rebuilds
 * it). `RetentionSection` (the policy) and `RecordingsSection` (what is on
 * disk) were two tabs; `?tab=retention` and `?tab=recordings` both land here
 * (old tabs → new addresses, §2.1), since D8 already folded them into one
 * page's worth of concern.
 */

import { RecordingsSection, RetentionSection } from "../Admin.jsx";
import { AdminDoc, LegacyCard } from "./AdminDoc.jsx";

export default function AdminRecording() {
  return (
    <AdminDoc
      section="Recording & retention"
      lead="How long audio and transcripts are kept, and every recording on disk."
    >
      <LegacyCard>
        <RetentionSection />
      </LegacyCard>
      <LegacyCard style={{ marginTop: "var(--sp-5)" }}>
        <RecordingsSection />
      </LegacyCard>
    </AdminDoc>
  );
}
