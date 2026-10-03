/**
 * ADMIN-15 · About this server (IS-385, IS-387, IS-388, IS-389, IS-390,
 * IS-397, IS-438, D63, D68).
 *
 * What the public pages say about this server: its name, who runs it and how
 * to reach them, the words above the standard privacy policy, and whether the
 * front door shows this server's numbers. The administrator's guide is a link
 * out to the project's wiki, never a page in the app.
 *
 * **The drawing's one "How to reach them" field, against two stored ones.**
 * The server keeps `contact_email` and `contact_url` separately
 * (`settings_service.SiteAbout`); the PUT accepts either shape in one typed
 * value and files it by whether it looks like a link (`_split_contact`). This
 * page follows the drawing: one field, whichever the administrator typed.
 */

import { useState } from "react";
import { Link } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Field,
  Form,
  FormActions,
  Icon,
  Section,
  Textarea,
  Toggle,
  useAsync,
} from "../../ui/index.js";
import { fetchServerOwner, fetchSiteAbout, saveSiteAbout } from "../../api/admin.js";
import { AdminDoc } from "./AdminDoc.jsx";

/** The editable local form, seeded once from what loaded (`useState(() =>
 *  …)`) — mounted only once the load has answered, so there is nothing to
 *  resync later: a save's own response is read straight back into it. */
function AboutForm({ about, ownerName }) {
  const seed = (a) => ({
    server_name: a.server_name,
    operator_name: a.operator_name,
    // Whichever of the two the server holds; both empty is a fresh server.
    contact: a.contact_url || a.contact_email || "",
    blurb: a.blurb,
    privacy_words: a.privacy_words,
    show_numbers: a.show_numbers,
  });
  const [form, setForm] = useState(() => seed(about));
  const save = useAsync((body) => saveSiteAbout(body));

  const fresh = !form.operator_name && !form.contact;
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  return (
    <Form
      onSubmit={() =>
        save.run({
          server_name: form.server_name,
          operator_name: form.operator_name,
          contact: form.contact,
          blurb: form.blurb,
          privacy_words: form.privacy_words,
          show_numbers: form.show_numbers,
        })
      }
    >
      <Section first title={<><Icon name="home" /> This server</>}>
        <Field
          label="Its name"
          value={form.server_name}
          onChange={set("server_name")}
          hint="On the front door, in the browser tab, and at the foot of every email."
        />
        <Field
          label="Run by"
          value={form.operator_name}
          onChange={set("operator_name")}
          placeholder="A name people can write to"
        />
        <Field
          label="How to reach them"
          value={form.contact}
          onChange={set("contact")}
          placeholder="An email address, or a link"
        />
        <Field
          label="What it is for"
          value={form.blurb}
          onChange={set("blurb")}
          placeholder="for a few groups of friends"
          hint={
            <>
              Optional, and one line. It finishes the sentence on the front door: “
              <b>{form.server_name || "Quest Board"}</b> is run by {form.operator_name || "you"}
              <span className="faint">, …</span>”. Left empty, the sentence simply ends after who runs it.
            </>
          }
        />
        {fresh && (
          <p className="form__hint">
            <Icon name="warning" /> <b>No contact yet.</b> The front door, the privacy page and Licences &
            notices say so until there is one.
          </p>
        )}
        <Toggle
          label="Show this server's numbers on the front door"
          hint="Campaigns running, sessions played, and how long it has run. Never a campaign's name or a person's."
          checked={form.show_numbers}
          onChange={(v) => setForm((f) => ({ ...f, show_numbers: v }))}
        />
      </Section>

      <Section title={<><Icon name="lock" /> The privacy policy</>}>
        <p className="muted" style={{ marginTop: 0, maxWidth: "64ch" }}>
          Every server starts from the same text: what is kept, for how long, who can see it, and how to have
          it removed. What you write here goes above it, in your own voice.
        </p>
        <Textarea
          label="In your words"
          value={form.privacy_words}
          onChange={set("privacy_words")}
          rows={4}
          hint={<>Optional. <Link to="/privacy">Read the page as a visitor sees it</Link>.</>}
        />
      </Section>

      <Section title={<><Icon name="rules" /> Running this server</>}>
        <p style={{ margin: 0 }}>
          The administrator's guide — backups, restoring, the AI models, moving servers — lives with the
          project, not in the app: the project's wiki.
        </p>
        <p style={{ margin: "var(--sp-3) 0 0" }}>
          {ownerName ? (
            <>
              <b>{ownerName} owns this server.</b>
            </>
          ) : (
            <b>This server has no owner yet.</b>
          )}{" "}
          The owner cannot be removed as an administrator or deleted, and hands the server on from{" "}
          <Link className="textlink" to="/admin/users">Users</Link>.
        </p>
      </Section>

      {save.status === "done" && <Banner kind="quiet" title="Saved">The public pages say this from now.</Banner>}
      {save.failed && (
        <Banner kind="warn" title="Not saved">
          The server did not answer, so the public pages are as they were. Try again.
        </Banner>
      )}
      <FormActions>
        <Button type="submit" variant="primary" busy={save.busy}>
          {save.busy ? "Saving…" : "Save"}
        </Button>
      </FormActions>
    </Form>
  );
}

export default function AdminAbout() {
  const load = useAsync(fetchSiteAbout, { immediate: true });
  const owner = useAsync(fetchServerOwner, { immediate: true });

  return (
    <AdminDoc
      section="About this server"
      lead="What the public pages say about this server, and where its administrator's guide is. The retention lines on the privacy page are not here: they follow Recording & retention."
    >
      {load.failed ? (
        <Banner kind="warn" title="This could not be loaded" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed. Try again in a moment.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <AboutForm
          about={load.result}
          ownerName={owner.status === "done" ? owner.result.owner_name : null}
        />
      )}
    </AdminDoc>
  );
}
