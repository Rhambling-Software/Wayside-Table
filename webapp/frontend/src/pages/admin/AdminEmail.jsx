/**
 * ADMIN-3 · Email (AD-018 to AD-029).
 *
 * `NotificationSettings` without the Discord webhook, which D67 removed
 * outright rather than moving here. The password is never sent back, and
 * — per A10/D147 — the test sends through exactly what is typed, saved or
 * not, so a wrong password is caught before it is saved rather than after.
 *
 * **Runs inline** (`POST /admin/settings/notifications/test-email`), and
 * answers `{sent, error}` with the SMTP server's own refusal, instead of
 * queuing a Celery task whose outcome nobody sees again.
 */

import { useState } from "react";
import { Banner, Busy, Button, Chip, Field, Form, FormActions, Icon, Section, Toggle, useAsync, useLeaveGuard } from "../../ui/index.js";
import { fetchNotificationSettings, saveNotificationSettings, sendTestEmail } from "../../api/sessions.js";
import { whyNot } from "../../utils/plainError.js";
import { readNumber } from "../../utils/readNumber.js";
import { useUnsavedForm } from "../../hooks/useUnsavedForm.js";
import { AdminDoc } from "./AdminDoc.jsx";

function EmailForm({ settings }) {
  const [form, setForm] = useState(() => ({
    host: settings.smtp.host || "",
    port: String(settings.smtp.port || 587),
    username: settings.smtp.username || "",
    password: "",
    from_address: settings.smtp.from_address || "",
    use_tls: settings.smtp.use_tls !== false,
    codes: String(settings.sign_in_codes_an_hour ?? ""),
  }));
  // Null on a server where nobody signs in with an emailed code.
  const sendsCodes = settings.sign_in_codes_an_hour != null;
  // Whoever has the mail server can read every code, so it is the owner's to change.
  const locked = settings.can_change_smtp === false;
  const [dirty, settle] = useUnsavedForm(form);
  useLeaveGuard(dirty, "Email");
  const [saved, setSaved] = useState(settings.smtp);
  const configured = saved.configured;
  // A password is kept only for the server it was saved for (#1623).
  const moved = form.host.trim().toLowerCase() !== (saved.host || "").toLowerCase();
  const set = (key) => (value) => {
    // "Saved" isn't true of a form edited since.
    if (save.status === "done") save.reset();
    setForm((f) => ({ ...f, [key]: value }));
  };

  const [portError, setPortError] = useState(null);
  /** Runs `then` with the port as a number, or says on the box why it can't. */
  const withPort = (then) => {
    const port = readNumber(form.port, { min: 1, max: 65535 });
    setPortError(port.error ?? null);
    if (!port.error) then(port.value);
  };

  const [codesError, setCodesError] = useState(null);
  /** The number of codes in the box, or undefined after saying why it can't be saved. */
  const readCodes = () => {
    const codes = readNumber(form.codes, { min: 10, max: 10000 });
    setCodesError(codes.error ?? null);
    return codes.value;
  };
  const submit = () => {
    const codes = sendsCodes ? readCodes() : null;
    withPort((port) => codes !== undefined && save.run(port, codes));
  };

  const save = useAsync(async (port, codes) => {
    const smtp = { ...form, port };
    delete smtp.codes;
    const updated = await saveNotificationSettings({
      ...(locked ? {} : { smtp }),
      ...(sendsCodes ? { sign_in_codes_an_hour: codes } : {}),
    });
    setSaved(updated.smtp);
    // Emptied once it is stored, unless another was typed meanwhile (#1682).
    setForm((f) => (f.password === form.password ? { ...f, password: "" } : f));
    settle({ ...form, password: "" });
  });
  const test = useAsync((port) =>
    sendTestEmail({
      host: form.host,
      port,
      username: form.username,
      password: form.password,
      from_address: form.from_address,
      use_tls: form.use_tls,
    }),
  );

  return (
    <Form onSubmit={submit}>
      <Section
        first
        title={<><Icon name="invite" /> The mail server</>}
        head={configured ? <Chip kind="on">Set up</Chip> : <Chip>Not set up</Chip>}
      >
        {locked && (
          <p className="form__hint">
            Only the server’s owner can change the mail server, because sign-in codes go through it.
          </p>
        )}
        <Field
          label="Server"
          disabled={locked}
          placeholder="smtp.example.com"
          value={form.host}
          onChange={(e) => set("host")(e.target.value)}
        />
        <Field
          label="Port"
          disabled={locked}
          type="number"
          style={{ maxWidth: "7rem" }}
          value={form.port}
          error={portError}
          onChange={(e) => {
            setPortError(null);
            set("port")(e.target.value);
          }}
        />
        <Field
          label="User name"
          disabled={locked}
          autoComplete="off"
          value={form.username}
          onChange={(e) => set("username")(e.target.value)}
        />
        <Field
          label="Password"
          disabled={locked}
          type="password"
          autoComplete="new-password"
          placeholder={saved.password_set && !moved ? "A password is set. Leave blank to keep it." : ""}
          hint={saved.password_set && moved ? "The saved password is for the old server. Saving removes it, so type one if this server needs it." : undefined}
          value={form.password}
          onChange={(e) => set("password")(e.target.value)}
        />
        <Field
          label="Sent from"
          disabled={locked}
          type="email"
          placeholder="wayside@example.com"
          value={form.from_address}
          onChange={(e) => set("from_address")(e.target.value)}
        />
        <Toggle label="Use STARTTLS" disabled={locked} checked={form.use_tls} onChange={set("use_tls")} />
        {sendsCodes && (
          <Field
            label="Sign-in codes an hour"
            type="number"
            style={{ maxWidth: "7rem" }}
            hint="The most this server emails in an hour, to everyone together. It stops someone using your mail server to send thousands."
            value={form.codes}
            error={codesError}
            onChange={(e) => {
              setCodesError(null);
              set("codes")(e.target.value);
            }}
          />
        )}

        {save.status === "done" && !portError && !codesError && <Banner kind="quiet" title="Saved" />}
        {save.failed && (
          <Banner kind="warn" title="Not saved">
            {whyNot(save.error, "save this")}
          </Banner>
        )}
        {test.status === "done" && (
          test.result.sent ? (
            <Banner kind="quiet" title="Sent">Check your inbox.</Banner>
          ) : (
            <Banner kind="warn" title="Not sent">{test.result.error}</Banner>
          )
        )}
        {test.status === "done" && test.result.detail && <p className="form__hint">{test.result.detail}</p>}
        {test.failed && <Banner kind="warn" title="Not sent">{whyNot(test.error, "send the test")}</Banner>}

        <FormActions>
          <Button type="submit" variant="primary" busy={save.busy}>
            {save.busy ? "Saving…" : "Save"}
          </Button>
          <Button
            type="button"
            busy={test.busy}
            onClick={() => withPort(test.run)}
            why={!form.host.trim() ? "Set up a mail server first." : undefined}
          >
            {test.busy ? "Sending…" : "Send me a test"}
          </Button>
        </FormActions>
        <p className="form__hint">The test uses what is typed here, saved or not.</p>
      </Section>
    </Form>
  );
}

export default function AdminEmail() {
  const load = useAsync(fetchNotificationSettings, { immediate: true });

  return (
    <AdminDoc
      section="Email"
      lead="The mail server Wayside Table sends from: invites, reminders and recaps. Without one, nobody gets email and the option doesn’t appear for them."
    >
      {load.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading…</Busy>
      ) : (
        <EmailForm settings={load.result} />
      )}
    </AdminDoc>
  );
}
