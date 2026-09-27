/**
 * ADMIN-9 · Import a campaign (AD-129 to AD-133).
 *
 * Restoring a Quest Board export on someone else's behalf — the same form as
 * Home's New campaign → Import a file (D46), which is why its fields and its
 * success banner come from `components/ImportCampaignForm.jsx` rather than
 * being redrawn here. The one difference is what success offers next: an
 * administrator need not be a member of what they just imported, so instead
 * of opening the campaign this opens its Members, where the unlinked
 * players the import left behind can start being matched (AD-130).
 */

import { useState } from "react";
import { Banner, Button, Form, FormActions, Section, useAsync } from "../../ui/index.js";
import { importCampaign } from "../../api/campaigns.js";
import { ImportedBanner, ImportFields } from "../../components/ImportCampaignForm.jsx";
import { AdminDoc } from "./AdminDoc.jsx";

export default function AdminImport() {
  const [file, setFile] = useState(null);
  const runImport = useAsync((f) => importCampaign(f));
  const imported = runImport.status === "done" ? runImport.result : null;

  return (
    <AdminDoc
      section="Import a campaign"
      lead="A Quest Board export, brought in as a new campaign. It is the same as New campaign → Import a file on Home, here for doing it on someone else's behalf."
    >
      <Section first>
        <Form onSubmit={() => file && !runImport.busy && runImport.run(file)}>
          {imported ? (
            <ImportedBanner
              imported={imported}
              actions={
                <Button size="sm" href={`/campaigns/${imported.id}/members`}>
                  Open its Members
                </Button>
              }
            />
          ) : (
            <>
              <ImportFields onFile={setFile} />
              {runImport.failed && (
                <Banner kind="warn" title="The file was not imported">
                  Something went wrong on our side. Nothing was saved — try again.
                </Banner>
              )}
              <FormActions>
                <Button
                  type="submit"
                  variant="primary"
                  busy={runImport.busy}
                  why={!file ? "Choose a .zip file first." : undefined}
                >
                  {runImport.busy ? "Importing…" : "Import it"}
                </Button>
              </FormActions>
            </>
          )}
        </Form>
      </Section>
    </AdminDoc>
  );
}
