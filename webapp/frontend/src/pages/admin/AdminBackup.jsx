/**
 * ADMIN-7 · Backup (AD-089 to AD-098, IS-081, IS-396).
 *
 * A copy made on a schedule: the database, the uploaded media (on by default,
 * D143) and, if asked for, the recordings (off by default). **Back up
 * now does not ask first** (D12/AD-096): running one loses nothing, so it
 * queues immediately and the running row shows in the list below, polled
 * every 3 s until it settles.
 *
 * **D143.** Uploaded images (maps, portraits, handouts) are in the nightly
 * backup, on by default, since #795/IS-396 built the media archive
 * (`include_media`) — the drawing's own "Uploaded images are not in the
 * backup" line is gone rather than ported, because it would now be false.
 *
 * The remote is write-only for its credentials (#795): the field only ever
 * shows a redacted placeholder once one is set, and sending that placeholder
 * straight back keeps it unchanged.
 */

import { useState } from "react";
import { Banner, Busy, Button, Chip, Field, Form, FormActions, Icon, Section, Toggle, useAsync, useLeaveGuard } from "../../ui/index.js";
import { usePoll } from "../../shell/usePoll.js";
import { fetchBackupConfig, fetchBackupLogs, saveBackupConfig, triggerBackup } from "../../api/sessions.js";
import { whyNot } from "../../utils/plainError.js";
import { readNumber } from "../../utils/readNumber.js";
import { fileSize } from "../../utils/fileSize.js";
import { useUnsavedForm } from "../../hooks/useUnsavedForm.js";
import { AdminDoc } from "./AdminDoc.jsx";

const STATUS = {
  pending: { label: "Running", kind: "warn" },
  success: { label: "Done", kind: "default" },
  failed: { label: "Failed", kind: "live" },
};

function fmtWhen(iso) {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
}

function LastRuns({ load }) {
  const logs = load.result;
  return (
    <Section title={<><Icon name="recap" /> The last runs</>}>
      {load.failed && (
        <Banner kind="warn" title="Wayside Table couldn’t load the last runs" actions={<Button size="sm" onClick={load.retry}>Try again</Button>} />
      )}
      {!logs ? (
        !load.failed && <Busy>Loading…</Busy>
      ) : logs.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>No backups have run yet.</p>
      ) : (
        <div className="tscroll" role="region" aria-label="Backups that have run" tabIndex={0}>
          <table className="atbl">
            <thead>
              <tr>
                <th>Started</th>
                <th>How it went</th>
                <th>Size</th>
                <th>Where</th>
              </tr>
            </thead>
            <tbody>
              {logs.map((log) => {
                const st = STATUS[log.status] ?? { label: log.status, kind: "default" };
                return (
                  <tr key={log.id}>
                    <td>{fmtWhen(log.started_at)}</td>
                    <td>
                      <Chip kind={st.kind}>{st.label}</Chip>
                      {log.error_message && <span className="atbl__sub2 bad">{log.error_message}</span>}
                    </td>
                    <td>{log.size_bytes == null ? "—" : fileSize(log.size_bytes)}</td>
                    <td>
                      {log.destination}
                      {log.remote_destination && (
                        <span className="atbl__sub2">{log.destination ? "· " : ""}{log.remote_destination}</span>
                      )}
                      {!log.destination && !log.remote_destination && "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function BackupForm({ config: initial }) {
  // Both re-seeded from a save's own response, the same way AboutForm reads
  // its save straight back — `credentials_set`/`rclone_available` and the
  // remote's redacted display are the server's to say, not this form's to
  // remember from before the edit that just changed them.
  const [config, setConfig] = useState(initial);
  const [form, setForm] = useState(() => ({
    enabled: initial.enabled,
    destination_path: initial.destination_path,
    retention_count: String(initial.retention_count),
    remote: initial.remote ?? "",
    include_audio: initial.include_audio,
    include_media: initial.include_media,
  }));
  const [dirty, settle] = useUnsavedForm(form);
  useLeaveGuard(dirty, "Backup");
  const [keepError, setKeepError] = useState(null);
  const set = (key) => (value) => {
    // "Saved" isn't true of a form edited since.
    if (save.status === "done") save.reset();
    setForm((f) => ({ ...f, [key]: value }));
  };
  const save = useAsync(async (retention_count) => {
    const updated = await saveBackupConfig({
      enabled: form.enabled,
      destination_path: form.destination_path,
      retention_count,
      remote: form.remote,
      include_audio: form.include_audio,
      include_media: form.include_media,
    });
    setConfig(updated);
    // As the server shows it, unless it was changed meanwhile (#1682).
    setForm((f) => (f.remote === form.remote ? { ...f, remote: updated.remote ?? "" } : f));
    settle({ ...form, remote: updated.remote ?? "" });
  });
  // Asked again while a backup runs, so the last answer stays drawn (#1682).
  const logs = useAsync(fetchBackupLogs, { immediate: true, keep: true });
  const run = useAsync(triggerBackup);

  const running = logs.result?.[0]?.status === "pending";
  usePoll(logs.retry, 3000, { on: running });

  const submit = () => {
    const keep = readNumber(form.retention_count, { min: 1 });
    setKeepError(keep.error ?? null);
    if (!keep.error) save.run(keep.value);
  };

  const handleRunNow = async () => {
    await run.run();
    logs.retry();
  };

  return (
    <>
      <Form noValidate onSubmit={submit}>
        <Section
          first
          title={<><Icon name="clock" /> When and where</>}
        >
          <Toggle
            label="Back up every night"
            hint="At 3:00 AM UTC."
            checked={form.enabled}
            onChange={set("enabled")}
          />
          <Field
            label="On this machine, in"
            value={form.destination_path}
            onChange={(e) => set("destination_path")(e.target.value)}
            hint="A folder inside the worker’s container."
          />
          <Field
            label="Keep the last"
            type="number"
            min="1"
            style={{ maxWidth: "6rem" }}
            value={form.retention_count}
            error={keepError}
            onChange={(e) => {
              setKeepError(null);
              set("retention_count")(e.target.value);
            }}
          />
          <Field
            label="And somewhere else"
            value={form.remote}
            onChange={(e) => set("remote")(e.target.value)}
            placeholder="b2:qb-offsite"
            hint={
              <>
                An rclone destination. Without one, a disk failure takes the backups with the server.
                {config.credentials_set && " Credentials are set on this remote; leave it as shown to keep them."}
                {form.remote && config.rclone_available === false && (
                  <>
                    {" "}
                    <Icon name="warning" /> rclone isn’t installed in this image, so nothing will reach it. Wayside Table is
                    making only the copy on this machine.
                  </>
                )}
              </>
            }
          />
          <Toggle
            label="Include the recordings"
            hint="Off by default: audio is large. For a session whose transcription failed, the audio is the only record there is."
            checked={!!form.include_audio}
            onChange={set("include_audio")}
          />
          <Toggle
            label="Include uploaded media"
            hint="Maps, portraits and handouts. On by default: they are usually small next to audio, and often the only copy."
            checked={!!form.include_media}
            onChange={set("include_media")}
          />
          {save.status === "done" && !keepError && (
            <Banner kind="quiet" title="Saved">The next backup runs at 3:00 AM UTC.</Banner>
          )}
          {save.failed && (
            <Banner kind="warn" title="Not saved">
              {whyNot(save.error, "save this")}
            </Banner>
          )}
          {run.failed && (
            <Banner kind="warn" title="The backup didn’t start">{whyNot(run.error, "start it")}</Banner>
          )}
          <FormActions>
            <Button type="submit" variant="primary" busy={save.busy}>
              {save.busy ? "Saving…" : "Save"}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              style={{ marginLeft: "auto" }}
              busy={run.busy}
              disabled={running}
              onClick={handleRunNow}
            >
              {running ? "Backing up…" : "Back up now"}
            </Button>
          </FormActions>
          {running && (
            <Banner kind="quiet" icon="clock" title="A backup is running">
              It shows below, and says when it is done.
            </Banner>
          )}
        </Section>
      </Form>
      <LastRuns load={logs} />
    </>
  );
}

export default function AdminBackup() {
  const load = useAsync(fetchBackupConfig, { immediate: true });

  return (
    <AdminDoc
      section="Backup"
      lead="A copy of everything, made on a schedule. A backup that only lives on this machine dies with it."
    >
      {load.failed ? (
        <Banner kind="warn" title="Wayside Table couldn’t load this page" actions={<Button size="sm" onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      ) : load.status !== "done" ? (
        <Busy>Loading backup settings…</Busy>
      ) : (
        <BackupForm config={load.result} />
      )}
    </AdminDoc>
  );
}
