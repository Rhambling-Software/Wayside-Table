/**
 * ADMIN · Files (#1181, Q181 (a), 17 Oct 2026).
 *
 * Every file stored across the server's campaigns, largest first, for an
 * administrator chasing disk. **The list only**: the campaign, the size, who
 * added it, the address it was downloaded from and whether anything uses it.
 * No page title and no picture. An administrator is not a member of the
 * campaigns here, so what is in them stays theirs.
 *
 * **Looking inside is a deliberate act, and it is recorded.** "Preview" shows
 * the thumbnail (or a text file's first lines), "Open" the file at full size;
 * each is a button that makes the server write the audit log and answer with a
 * short-lived address, and the result says it was recorded. The page says so at
 * the top, in the server's own words (`notice`), and the Privacy page repeats
 * it.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { Banner, Busy, Button, Check, Fold, Icon, InlineError, Section, Select, Table } from "../../ui/index.js";
import { fetchAdminCampaigns } from "../../api/admin.js";
import { fetchAdminFiles, openAdminFile } from "../../api/storedFiles.js";
import { fileSize } from "../../utils/fileSize.js";
import { PictureViewer, TextLines, kindWord, when, whyUnused } from "../filesShared.jsx";
import "../filesShared.css";
import { AdminDoc } from "./AdminDoc.jsx";

const PAGE = 100;

const NOTICE =
  "Opening or previewing another campaign’s file is recorded in the audit log. The list below shows sizes and owners only.";

const SORTS = {
  largest: { sort: "size", order: "desc", label: "Largest first" },
  smallest: { sort: "size", order: "asc", label: "Smallest first" },
  newest: { sort: "date", order: "desc", label: "Newest first" },
  oldest: { sort: "date", order: "asc", label: "Oldest first" },
};

const ORIGINS = [
  { value: "", label: "Uploaded or downloaded" },
  { value: "downloaded", label: "Downloaded from an address" },
  { value: "uploaded", label: "Uploaded" },
];

const NO_FILTERS = { campaign: "", origin: "", unused: false };

const keyOf = (f) => `${f.campaign.id}:${f.id}`;
const nameOf = (f) => `${kindWord(f)} from ${f.campaign.name}`;
const files = (n) => `${n} ${n === 1 ? "file" : "files"}`;
const minutes = (s) => {
  const m = Math.max(1, Math.round(s / 60));
  return `${m} ${m === 1 ? "minute" : "minutes"}`;
};

/** What a Preview or an Open gave back, under the buttons. */
function Opened({ f, out, onView }) {
  const preview = out.mode === "preview";
  const nothing = !out.thumbnail_url && !out.text_url && !out.content_url;
  return (
    <div className="files__result" role="status">
      <p>
        <Icon name="lock" /> {preview ? "Previewed" : "Opened"}. {out.notice ?? "Recorded in the audit log."}
      </p>
      {out.thumbnail_url && <img className="files__img" src={out.thumbnail_url} alt={`Preview of ${nameOf(f)}`} />}
      {out.text_url && <TextLines url={out.text_url} label={nameOf(f)} />}
      {preview && nothing && <p className="faint">There is no preview of this file. Open it to see it.</p>}
      {out.content_url &&
        (out.content === "image" ? (
          <Button size="sm" onClick={() => onView(f, out)}>
            View at full size
          </Button>
        ) : (
          <a className="btn btn--sm" href={out.content_url} target="_blank" rel="noopener noreferrer">
            View the file
          </a>
        ))}
      {out.expires_in ? <p className="faint">Works for {minutes(out.expires_in)}.</p> : null}
    </div>
  );
}

export default function AdminFiles() {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [sortKey, setSortKey] = useState("largest");
  const [state, setState] = useState({ status: "loading", data: null, rows: [] });
  const [campaigns, setCampaigns] = useState([]);
  const [acts, setActs] = useState({}); // key -> { busy: mode|null, error, out }
  const [viewing, setViewing] = useState(null);
  const seq = useRef(0);
  const have = useRef(0);

  useEffect(() => {
    let live = true;
    fetchAdminCampaigns({ includeDeleted: true })
      .then((list) => live && setCampaigns(list ?? []))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  const query = useCallback(
    (offset) => ({
      campaign_id: filters.campaign,
      unused: filters.unused,
      downloaded: filters.origin === "" ? "" : filters.origin === "downloaded" ? "true" : "false",
      sort: SORTS[sortKey].sort,
      order: SORTS[sortKey].order,
      limit: PAGE,
      offset: offset || "",
    }),
    [filters, sortKey],
  );

  const load = useCallback(
    async (more = false) => {
      const id = ++seq.current;
      try {
        const offset = more ? have.current : 0;
        const data = await fetchAdminFiles(query(offset));
        if (id !== seq.current) return;
        have.current = (more ? have.current : 0) + data.items.length;
        setState((s) => ({ status: "done", data, rows: more ? [...s.rows, ...data.items] : data.items }));
      } catch (err) {
        if (id === seq.current) setState((s) => ({ ...s, status: "failed", error: err }));
      }
    },
    [query],
  );

  useEffect(() => {
    load();
  }, [load]);

  const open = async (f, mode) => {
    const k = keyOf(f);
    setActs((a) => ({ ...a, [k]: { ...a[k], busy: mode, error: null } }));
    try {
      const out = await openAdminFile(f.campaign.id, f.id, mode);
      setActs((a) => ({ ...a, [k]: { busy: null, error: null, out } }));
      if (mode === "open" && out.content === "image" && out.content_url) setViewing({ f, src: out.content_url });
    } catch (err) {
      setActs((a) => ({
        ...a,
        [k]: { ...a[k], busy: null, error: err?.message || "Wayside Table couldn’t open that. Nothing was recorded." },
      }));
    }
  };

  const active = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);
  const set = (patch) => setFilters((f) => ({ ...f, ...patch }));
  const data = state.data;

  const columns = [
    { key: "campaign", label: "Campaign" },
    { key: "file", label: "File" },
    { key: "size", label: "Size", align: "right" },
    { key: "added", label: "Added by" },
    { key: "from", label: "Downloaded from" },
    { key: "used", label: "Used" },
    { key: "acts", label: "Look inside" },
  ];
  const rows = state.rows.map((f) => {
    const k = keyOf(f);
    const act = acts[k] ?? {};
    return {
      key: k,
      campaign: <b>{f.campaign.name}</b>,
      file: kindWord(f),
      size: fileSize(f.bytes),
      added: [f.added_by?.name, when(f.added_at)].filter(Boolean).join(", ") || <span className="faint">Unknown</span>,
      from: f.source_url ? <span className="files__from">{f.source_url}</span> : <span className="faint">Uploaded</span>,
      used: f.in_use ? "Yes" : whyUnused(f),
      acts: (
        <div>
          <div className="files__acts">
            <Button
              size="sm"
              busy={act.busy === "preview"}
              disabled={Boolean(act.busy)}
              onClick={() => open(f, "preview")}
              aria-label={`Preview ${nameOf(f)}`}
            >
              Preview
            </Button>
            <Button
              size="sm"
              busy={act.busy === "open"}
              disabled={Boolean(act.busy)}
              onClick={() => open(f, "open")}
              aria-label={`Open ${nameOf(f)}`}
            >
              Open
            </Button>
          </div>
          {act.error && <InlineError>{act.error}</InlineError>}
          {act.out && <Opened f={f} out={act.out} onView={(file, out) => setViewing({ f: file, src: out.content_url })} />}
        </div>
      ),
    };
  });

  return (
    <AdminDoc
      section="Files"
      lead="Every picture, map and file stored on this server, largest first. For when the disk runs short."
    >
      <p className="muted">
        <Icon name="lock" /> {data?.notice ?? NOTICE}
      </p>

      {state.status === "loading" ? (
        <Busy>Counting the server’s files…</Busy>
      ) : state.status === "failed" && !data ? (
        <Banner kind="warn" title="Wayside Table couldn’t load the files" actions={<Button size="sm" onClick={() => load()}>Try again</Button>}>
          Nothing has been changed.
        </Banner>
      ) : (
        <>
          <p className="files__total">
            <b>{fileSize(data.total_bytes)}</b> stored across every campaign · {files(data.total)}
            {active ? " match" : ""}
          </p>
          <div className="files__bar">
            <Select
              label="Sort"
              value={sortKey}
              onChange={(e) => setSortKey(e.target.value)}
              options={Object.entries(SORTS).map(([value, s]) => ({ value, label: s.label }))}
            />
          </div>
          <Fold summary={active ? "Filters (on)" : "Filters"} open={active}>
            <div className="files__filters">
              <Select
                label="Campaign"
                value={filters.campaign}
                onChange={(e) => set({ campaign: e.target.value })}
                options={[{ value: "", label: "Every campaign" }, ...campaigns.map((c) => ({ value: c.id, label: c.name }))]}
              />
              <Select label="Came from" value={filters.origin} onChange={(e) => set({ origin: e.target.value })} options={ORIGINS} />
            </div>
            <div className="files__checks">
              <Check label="Not used anywhere" checked={filters.unused} onChange={(unused) => set({ unused })} />
              {active && (
                <Button size="sm" variant="ghost" onClick={() => setFilters(NO_FILTERS)}>
                  Clear the filters
                </Button>
              )}
            </div>
          </Fold>
          {state.status === "failed" && (
            <Banner kind="warn" title="Wayside Table couldn’t refresh the list" actions={<Button size="sm" onClick={() => load()}>Try again</Button>}>
              What is shown may be out of date.
            </Banner>
          )}
          {rows.length === 0 ? (
            <p className="muted">
              {active ? "No files match these filters." : "No files are stored on this server yet."}
            </p>
          ) : (
            <Section first>
              <Table label="Files stored on this server" columns={columns} rows={rows} rowKey={(r) => r.key} />
              {state.rows.length < data.total && (
                <div className="files__more">
                  <Button onClick={() => load(true)}>Show {Math.min(PAGE, data.total - state.rows.length)} more</Button>
                </div>
              )}
            </Section>
          )}
        </>
      )}

      <PictureViewer
        open={Boolean(viewing)}
        onClose={() => setViewing(null)}
        title={viewing ? nameOf(viewing.f) : "Picture"}
        src={viewing?.src}
        alt={viewing ? nameOf(viewing.f) : ""}
      />
    </AdminDoc>
  );
}
