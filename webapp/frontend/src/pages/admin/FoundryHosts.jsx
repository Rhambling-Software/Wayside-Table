/**
 * Trusted Foundry hosts (#1428): the Foundry servers on an administrator's own
 * network that Quest Board may fetch character portraits from. One host per
 * line. The server holds the list to what it accepts and answers with what it
 * stored; this shows that back.
 */

import { useState } from "react";
import { Banner, Busy, Button, Form, FormActions, Section, Textarea, useAsync } from "../../ui/index.js";
import { fetchFoundryHosts, saveFoundryHosts } from "../../api/admin.js";

/** Strings for the Wording Review. */
export const FOUNDRY_HOSTS_LABEL = "Trusted Foundry hosts";
export const FOUNDRY_HOSTS_HINT =
  "Foundry servers on your own network that Quest Board may fetch character portraits from.";

const toLines = (hosts) => hosts.join("\n");
const toHosts = (text) =>
  text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

function HostsForm({ initial }) {
  const [text, setText] = useState(toLines(initial.hosts));
  const save = useAsync(async () => {
    const stored = await saveFoundryHosts(toHosts(text));
    setText(toLines(stored.hosts));
    return stored;
  });

  return (
    <Form onSubmit={() => !save.busy && save.run()}>
      <Textarea
        rows={4}
        label={FOUNDRY_HOSTS_LABEL}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="foundry.example.lan"
        hint={FOUNDRY_HOSTS_HINT}
      />
      {save.status === "done" && <Banner kind="quiet" title="Saved" />}
      {save.failed && (
        <Banner kind="warn" title="Not saved">
          {save.error?.message || "The server did not answer, so nothing changed. Try again."}
        </Banner>
      )}
      <FormActions>
        <Button type="submit" busy={save.busy}>
          {save.busy ? "Saving…" : "Save"}
        </Button>
      </FormActions>
    </Form>
  );
}

export default function FoundryHosts() {
  const load = useAsync(fetchFoundryHosts, { immediate: true });
  return (
    <Section title="Foundry">
      {load.failed ? (
        <Banner kind="warn" title="The hosts could not be loaded" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <HostsForm initial={load.result} />
      )}
    </Section>
  );
}
