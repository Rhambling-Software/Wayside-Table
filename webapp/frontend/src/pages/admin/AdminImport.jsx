/**
 * ADMIN-9 · Import a campaign (AD-129 to AD-133).
 *
 * Restoring a Wayside Table export on someone else's behalf — the same form as
 * Home's New campaign → Import a file (D46), which is why its fields and its
 * success banner come from `components/ImportCampaignForm.jsx` rather than
 * being redrawn here. The one difference is what success offers next: an
 * administrator need not be a member of what they just imported, so instead
 * of opening the campaign this opens its Members, where the unlinked
 * players the import left behind can start being matched (AD-130).
 *
 * The file is read by the server's worker after the upload (#1054): the form
 * says so while it is (`ImportUnderWay`, IS-492) and finds the import again
 * if the page was left meanwhile (`useCampaignImport`).
 *
 * Under it, the largest file an import takes (IS-486, #991 part 2, D273): a
 * number of megabytes the server enforces as the upload arrives, here and on
 * Home's import alike. A number outside the range, or not whole, leaves Save
 * off and says why, in the app's words and not the browser's; the server
 * holds the number to the range as well, and the field shows what it stored.
 */

import { useState } from "react";
import { Banner, Busy, Button, Field, Form, FormActions, Section, useAsync, useLeaveGuard } from "../../ui/index.js";
import { fetchImportLimit, saveImportLimit } from "../../api/admin.js";
import { landWhole } from "../../utils/landSave.js";
import { whyNot } from "../../utils/plainError.js";
import {
  ImportedBanner,
  ImportFailedBanner,
  ImportFields,
  ImportUnderWay,
} from "../../components/ImportCampaignForm.jsx";
import { useCampaignImport } from "../../components/useCampaignImport.js";
import { AdminDoc } from "./AdminDoc.jsx";

/** Megabytes as a person says them: "1,024 MB (1 GB)", "1,536 MB (1.5 GB)". */
function inWords(mb) {
  const gb = mb / 1024;
  const size = `${mb.toLocaleString("en-US")} MB`;
  return gb >= 1 ? `${size} (${Number(gb.toFixed(2))} GB)` : size;
}

function LimitForm({ initial }) {
  const [limit, setLimit] = useState(initial);
  const [typed, setTyped] = useState(String(initial.mb));
  useLeaveGuard(typed !== String(limit.mb), "the largest import");
  const wanted = Number(typed);
  const usable =
    typed.trim() !== "" && Number.isInteger(wanted) && wanted >= limit.min_mb && wanted <= limit.max_mb;
  const range = `${limit.min_mb.toLocaleString("en-US")} to ${limit.max_mb.toLocaleString("en-US")}`;
  const save = useAsync(async () => {
    const stored = await saveImportLimit(wanted);
    setLimit(stored);
    setTyped((now) => landWhole(now, typed, String(stored.mb)));
    return stored;
  });

  return (
    <Form noValidate onSubmit={() => usable && !save.busy && save.run()}>
      <Field
        label="Largest import"
        type="number"
        inputMode="numeric"
        min={limit.min_mb}
        max={limit.max_mb}
        step="1"
        style={{ maxWidth: "8rem" }}
        value={typed}
        onChange={(e) => {
          // "Saved" isn't true of a form edited since.
          if (save.status === "done") save.reset();
          setTyped(e.target.value);
        }}
        hint={`In megabytes, from ${range}. A bigger export file is refused, here and on Home’s import. Now ${inWords(limit.mb)}.`}
      />
      {save.status === "done" && (
        <Banner kind="quiet" title="Saved">
          An import now takes a file of up to {inWords(save.result.mb)}.
        </Banner>
      )}
      {save.failed && (
        <Banner kind="warn" title="Not saved">
          {whyNot(save.error, "save this")}
        </Banner>
      )}
      <FormActions>
        <Button type="submit" busy={save.busy} why={!usable ? `Type a whole number from ${range}.` : undefined}>
          {save.busy ? "Saving…" : "Save"}
        </Button>
      </FormActions>
    </Form>
  );
}

export default function AdminImport() {
  const [file, setFile] = useState(null);
  const runImport = useCampaignImport();
  const imported = runImport.imported;
  const limit = useAsync(fetchImportLimit, { immediate: true });

  return (
    <AdminDoc
      section="Import a campaign"
      lead="A Wayside Table export, brought in as a new campaign. Same as New campaign → Import a file on Home, but on someone else’s behalf."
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
          ) : runImport.underWay ? (
            <ImportUnderWay phase={runImport.phase} lost={runImport.lost} onRetry={runImport.retry} />
          ) : (
            <>
              <ImportFields onFile={setFile} />
              {runImport.failed && <ImportFailedBanner error={runImport.error} />}
              <FormActions>
                <Button
                  type="submit"
                  variant="primary"
                  busy={runImport.sending}
                  why={!file ? "Choose a .zip file first." : undefined}
                >
                  {runImport.sending ? "Importing…" : "Import it"}
                </Button>
              </FormActions>
            </>
          )}
        </Form>
      </Section>

      <Section title="How large a file">
        {limit.failed ? (
          <Banner
            kind="warn"
            title="Wayside Table couldn’t load the limit"
            actions={
              <Button size="sm" onClick={limit.retry}>
                Try again
              </Button>
            }
          >
            Nothing has changed. Importing still works.
          </Banner>
        ) : limit.status !== "done" ? (
          <Busy>Loading the limit…</Busy>
        ) : (
          <LimitForm initial={limit.result} />
        )}
      </Section>
    </AdminDoc>
  );
}
