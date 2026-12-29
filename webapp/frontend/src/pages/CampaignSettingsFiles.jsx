/**
 * Settings → Files (#1181): every picture, map image, handout and attachment a
 * campaign has stored, for its GMs.
 *
 * **What it shows.** The page each file is on, who added it and when, its
 * size, the address it was downloaded from (if it was), and whether anything
 * still uses it. Files nothing uses any more are listed apart, under "Not used
 * anywhere", so they can be cleared. A grid and a table are the same list
 * drawn two ways: the grid for a GM reviewing pictures, the table for one
 * counting bytes.
 *
 * **Previews.** The server says what each file can show (`preview.kind`); a
 * picture or map is its thumbnail, a text file its first lines, a PDF an icon
 * with its page count (the server draws no first page, so none is tried), and
 * anything else an icon. Opening a picture is a viewer with zoom; a PDF or text
 * file opens through its authenticated address in a new tab.
 *
 * **Removing** breaks the text that points at the file, so the dialog shows the
 * lines first and asks. A file nothing uses is removed after a plain question.
 *
 * GM only: a player and a non-member are refused by the server, and the section
 * is absent for them (`settingsSections.js`). Nothing here reaches a player.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "react-router";
import {
  Banner,
  Busy,
  Button,
  Check,
  Fold,
  InlineError,
  Meter,
  Modal,
  Section,
  SectionBoundary,
  Segmented,
  Select,
  Table,
} from "../ui/index.js";
import { SettingsSection, useSettingsAccess } from "./CampaignSettings.jsx";
import { settingsSection } from "../shell/settingsSections.js";
import { fetchCampaignFile, fetchCampaignFiles, removeCampaignFile } from "../api/storedFiles.js";
import { fileSize } from "../utils/fileSize.js";
import { PictureViewer, Preview, fileName, fileTitle, kindWord, when, whyUnused } from "./filesShared.jsx";
import "./filesShared.css";

const SECTION = settingsSection("files");
const LEAD = "Every picture, map and file stored for this campaign, and what’s using it.";

const SORTS = {
  newest: { sort: "date", order: "desc", label: "Newest first" },
  oldest: { sort: "date", order: "asc", label: "Oldest first" },
  largest: { sort: "size", order: "desc", label: "Largest first" },
  smallest: { sort: "size", order: "asc", label: "Smallest first" },
};

const NO_FILTERS = { content: "", source: "", origin: "", addedBy: "", page: "", unused: false, handout: false };

const KINDS = [
  { value: "", label: "All kinds" },
  { value: "image", label: "Pictures" },
  { value: "pdf", label: "PDFs" },
  { value: "text", label: "Text files" },
];
const SOURCES = [
  { value: "", label: "Anywhere" },
  { value: "page_picture", label: "A page’s own picture" },
  { value: "attachment", label: "Pictures and files in text" },
  { value: "map", label: "Map images" },
  { value: "disk", label: "Not recorded on a page" },
];
const ORIGINS = [
  { value: "", label: "Uploaded or downloaded" },
  { value: "uploaded", label: "Uploaded" },
  { value: "downloaded", label: "Downloaded from an address" },
];

/** From here the page says how little room is left (#1149). */
const NEARLY_FULL = 0.9;

const files = (n) => `${n} ${n === 1 ? "file" : "files"}`;

/* ── One file's buttons ──────────────────────────────────────────────────── */

function FileActions({ f, onView, onRemove }) {
  const name = fileTitle(f);
  const isPicture = f.preview?.kind === "image";
  return (
    <div className="files__acts">
      {isPicture ? (
        <Button size="sm" onClick={() => onView(f)} aria-label={`Open ${name}`}>
          Open
        </Button>
      ) : (
        <a
          className="btn btn--sm"
          href={f.view_url}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Open ${name} in a new tab`}
        >
          Open
        </a>
      )}
      <Button size="sm" variant="ghost" onClick={() => onRemove(f)} aria-label={`Remove ${name}`}>
        Remove
      </Button>
    </div>
  );
}

const who = (f) =>
  [f.added_by?.name ? `Added by ${f.added_by.name}` : "Added", when(f.added_at)].filter(Boolean).join(", ");

function UsedOn({ f }) {
  if (!f.in_use) return <>{whyUnused(f)}</>;
  const titles = (f.used_on ?? []).map((u) => u.title);
  if (titles.length === 0) return <>In use</>;
  return <>On {titles.join(", ")}</>;
}

function Card({ f, onView, onRemove }) {
  return (
    <li className="files__card">
      <div className="files__thumb">
        <Preview f={f} />
      </div>
      <div className="files__body">
        <p className="files__name">
          {fileName(f)} <span className="files__sub">· {fileSize(f.bytes)}, {when(f.added_at)}</span>
        </p>
        <p className="files__meta">
          {fileSize(f.bytes)} · {who(f)}
        </p>
        <p className="files__meta">
          <UsedOn f={f} />
        </p>
        {f.source_url && (
          <p className="files__from" title={f.source_url}>
            Downloaded from {f.source_url}
          </p>
        )}
        <FileActions f={f} onView={onView} onRemove={onRemove} />
      </div>
    </li>
  );
}

function Grid({ rows, onView, onRemove }) {
  return (
    <ul className="files__grid">
      {rows.map((f) => (
        <Card key={f.id} f={f} onView={onView} onRemove={onRemove} />
      ))}
    </ul>
  );
}

function FileTable({ rows, onView, onRemove, caption }) {
  const columns = [
    { key: "preview", label: "Preview", bare: true },
    { key: "file", label: "File", bare: true },
    { key: "size", label: "Size", align: "right" },
    { key: "added", label: "Added" },
    { key: "from", label: "Downloaded from" },
    { key: "used", label: "Used" },
    { key: "acts", label: "Actions", bare: true },
  ];
  const data = rows.map((f) => ({
    id: f.id,
    preview: (
      <span className="files__tiny">
        <Preview f={f} />
      </span>
    ),
    file: (
      <>
        {fileName(f)} <span className="files__sub">· {fileSize(f.bytes)}, {when(f.added_at)}</span>
      </>
    ),
    size: fileSize(f.bytes),
    added: who(f),
    from: f.source_url ? <span className="files__from">{f.source_url}</span> : <span className="faint">Uploaded</span>,
    used: <UsedOn f={f} />,
    acts: <FileActions f={f} onView={onView} onRemove={onRemove} />,
  }));
  return <Table label={caption} columns={columns} rows={data} stack rowKey={(r) => r.id} />;
}

function List({ rows, view, onView, onRemove, caption }) {
  return view === "table" ? (
    <FileTable rows={rows} onView={onView} onRemove={onRemove} caption={caption} />
  ) : (
    <Grid rows={rows} onView={onView} onRemove={onRemove} />
  );
}

/* ── Remove ──────────────────────────────────────────────────────────────── */

/**
 * The question before a file goes. A file in use shows the lines of text that
 * would break first (read with a GET, so asking changes nothing); one nothing
 * uses is a plain question.
 */
function RemoveDialog({ campaignId, file, onClose, onRemoved }) {
  const open = Boolean(file);
  // What was read, and what went wrong, are kept with the file they are about,
  // so a different file never shows the last one's lines.
  const [read, setRead] = useState({ id: null, excerpts: null, failed: false });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState({ id: null, message: null });
  const mine = read.id === file?.id;
  const excerpts = mine ? read.excerpts : null;
  const loadFailed = mine && read.failed;
  const error = problem.id === file?.id ? problem.message : null;

  useEffect(() => {
    if (!file || !file.in_use) return undefined;
    let live = true;
    fetchCampaignFile(campaignId, file.id)
      .then((out) => live && setRead({ id: file.id, excerpts: out?.excerpts ?? [], failed: false }))
      .catch(() => live && setRead({ id: file.id, excerpts: null, failed: true }));
    return () => {
      live = false;
    };
  }, [campaignId, file]);

  const remove = async () => {
    setBusy(true);
    setProblem({ id: null, message: null });
    try {
      await removeCampaignFile(campaignId, file.id, { confirm: true });
      onRemoved(file);
    } catch (err) {
      if (err?.status === 404) onRemoved(file);
      else setProblem({ id: file.id, message: err?.message || "Wayside Table couldn’t remove the file. Try again." });
    } finally {
      setBusy(false);
    }
  };

  const inUse = Boolean(file?.in_use);
  return (
    <Modal
      open={open}
      onClose={() => !busy && onClose()}
      tier="confirm"
      title={file ? `Remove ${fileName(file).toLowerCase()}?` : "Remove"}
      consequence={inUse ? "A page or discussion uses this file. Removing it breaks the lines below." : undefined}
      confirmLabel="Remove file"
      confirmVariant="danger"
      busy={busy}
      onConfirm={remove}
    >
      {file && (
        <p>
          {kindWord(file)}, {fileSize(file.bytes)}. You can’t get it back.
        </p>
      )}
      {inUse && !loadFailed && excerpts === null && <Busy>Finding the lines that use it…</Busy>}
      {inUse && loadFailed && <p className="faint">Wayside Table couldn’t read the lines that use it.</p>}
      {excerpts && (
        <ul className="files__excerpts" aria-label="Where this file is used">
          {excerpts.map((page) => (
            <li key={page.id}>
              <b>{page.title}</b>
              {(page.lines ?? []).map((line, i) => (
                <blockquote key={i}>{line}</blockquote>
              ))}
            </li>
          ))}
        </ul>
      )}
      {error && <InlineError>{error}</InlineError>}
    </Modal>
  );
}

/* ── The page ────────────────────────────────────────────────────────────── */

function Files({ campaignId }) {
  const [filters, setFilters] = useState(NO_FILTERS);
  const [sortKey, setSortKey] = useState("newest");
  const [view, setView] = useState("grid");
  const [state, setState] = useState({ status: "loading", data: null });
  const [known, setKnown] = useState({ people: {}, pages: {} });
  const [viewing, setViewing] = useState(null);
  const [removing, setRemoving] = useState(null);
  const [said, setSaid] = useState("");
  const seq = useRef(0);

  const query = useMemo(
    () => ({
      content: filters.content,
      source: filters.source,
      origin: filters.origin,
      added_by: filters.addedBy,
      page: filters.page,
      unused: filters.unused,
      handout: filters.handout,
      sort: SORTS[sortKey].sort,
      order: SORTS[sortKey].order,
    }),
    [filters, sortKey],
  );

  const load = useCallback(async () => {
    const id = ++seq.current;
    try {
      const data = await fetchCampaignFiles(campaignId, query);
      if (id !== seq.current) return;
      setState({ status: "done", data });
      setKnown((k) => {
        const people = { ...k.people };
        const pages = { ...k.pages };
        for (const f of [...data.items, ...data.orphans]) {
          if (f.added_by) people[f.added_by.id] = f.added_by.name;
          if (f.page) pages[f.page.id] = f.page.title;
        }
        return { people, pages };
      });
    } catch (err) {
      if (id === seq.current) setState((s) => ({ status: "failed", data: s.data, error: err }));
    }
  }, [campaignId, query]);

  useEffect(() => {
    load();
  }, [load]);

  const set = (patch) => setFilters((f) => ({ ...f, ...patch }));
  const active = JSON.stringify(filters) !== JSON.stringify(NO_FILTERS);

  if (state.status === "loading") return <Busy>Counting the campaign’s files…</Busy>;
  if (state.status === "failed" && !state.data) {
    return (
      <Banner kind="warn" title="Wayside Table couldn’t load the files" actions={<Button onClick={load}>Try again</Button>}>
        Nothing changed.
      </Banner>
    );
  }

  const data = state.data;
  const items = data.items ?? [];
  const orphans = data.orphans ?? [];
  const shown = items.length + orphans.length;
  const people = Object.entries(known.people).sort((a, b) => a[1].localeCompare(b[1]));
  const pageList = Object.entries(known.pages).sort((a, b) => a[1].localeCompare(b[1]));

  return (
    <>
      {data.limit_bytes > 0 && data.total_bytes >= NEARLY_FULL * data.limit_bytes && (
        <Banner
          kind="warn"
          title={
            data.total_bytes < data.limit_bytes
              ? `This campaign has ${fileSize(data.limit_bytes - data.total_bytes)} left for files`
              : "This campaign has no room left for files"
          }
        >
          To make room, delete files it doesn’t use.
        </Banner>
      )}
      <p className="files__total">
        <b>{fileSize(data.total_bytes)}</b>
        {data.limit_bytes ? ` of ${fileSize(data.limit_bytes)}` : ""} stored, in {files(data.file_count)}
        {data.orphan_bytes > 0 && <> · {fileSize(data.orphan_bytes)} of it not used anywhere</>}
      </p>
      {data.limit_bytes ? (
        <Meter value={data.total_bytes} max={data.limit_bytes} label={`Storage used, of ${fileSize(data.limit_bytes)}`} />
      ) : null}

      {data.file_count === 0 ? (
        <p className="muted">Nobody has added a file yet.</p>
      ) : (
        <>
          <div className="files__bar">
            <Segmented
              label="Show files as"
              value={view}
              onChange={setView}
              options={[
                { value: "grid", label: "Grid" },
                { value: "table", label: "Table" },
              ]}
            />
            <Select
              label="Sort"
              value={sortKey}
              onChange={(e) => setSortKey(e.target.value)}
              options={Object.entries(SORTS).map(([value, s]) => ({ value, label: s.label }))}
            />
          </div>
          <Fold summary={active ? "Filters (on)" : "Filters"} open={active}>
            <div className="files__filters">
              <Select label="Kind" value={filters.content} onChange={(e) => set({ content: e.target.value })} options={KINDS} />
              <Select label="Where" value={filters.source} onChange={(e) => set({ source: e.target.value })} options={SOURCES} />
              <Select label="Came from" value={filters.origin} onChange={(e) => set({ origin: e.target.value })} options={ORIGINS} />
              <Select
                label="Added by"
                value={filters.addedBy}
                onChange={(e) => set({ addedBy: e.target.value })}
                options={[{ value: "", label: "Anyone" }, ...people.map(([value, label]) => ({ value, label }))]}
              />
              <Select
                label="Page"
                value={filters.page}
                onChange={(e) => set({ page: e.target.value })}
                options={[{ value: "", label: "Any page" }, ...pageList.map(([value, label]) => ({ value, label }))]}
              />
            </div>
            <div className="files__checks">
              <Check label="Not used anywhere" checked={filters.unused} onChange={(unused) => set({ unused })} />
              <Check label="Handouts only" checked={filters.handout} onChange={(handout) => set({ handout })} />
              {active && (
                <Button size="sm" variant="ghost" onClick={() => setFilters(NO_FILTERS)}>
                  Clear the filters
                </Button>
              )}
            </div>
          </Fold>
          {state.status === "failed" && (
            <Banner kind="warn" title="Wayside Table couldn’t refresh the list" actions={<Button onClick={load}>Try again</Button>}>
              What’s shown may be out of date.
            </Banner>
          )}
          <p className="sr-only" role="status">
            {said}
          </p>

          {shown === 0 && (
            <p className="muted">
              No files match these filters.{" "}
              <Button size="sm" variant="ghost" onClick={() => setFilters(NO_FILTERS)}>
                Clear the filters
              </Button>
            </p>
          )}

          {items.length > 0 && (
            <Section title={`In use · ${items.length}`} first>
              <List rows={items} view={view} onView={setViewing} onRemove={(f) => setRemoving(f)} caption="Files in use" />
            </Section>
          )}
          {orphans.length > 0 && (
            <Section
              title={`Not used anywhere · ${orphans.length}`}
              className="files__orphans"
              first={items.length === 0}
            >
              <List
                rows={orphans}
                view={view}
                onView={setViewing}
                onRemove={(f) => setRemoving(f)}
                caption="Files not used anywhere"
              />
            </Section>
          )}
        </>
      )}

      <PictureViewer
        open={Boolean(viewing)}
        onClose={() => setViewing(null)}
        title={viewing ? fileTitle(viewing) : "Picture"}
        src={viewing?.view_url}
        alt={viewing ? (viewing.map?.name ?? viewing.page?.title ?? kindWord(viewing)) : ""}
      />
      <RemoveDialog
        campaignId={campaignId}
        file={removing}
        onClose={() => setRemoving(null)}
        onRemoved={(f) => {
          setRemoving(null);
          setSaid(`You removed ${fileName(f)}.`);
          load();
        }}
      />
    </>
  );
}

export default function CampaignSettingsFiles() {
  const { id: campaignId } = useParams();
  const access = useSettingsAccess(campaignId);
  return (
    <SettingsSection campaignId={campaignId} section={SECTION} lead={LEAD} access={access}>
      <SectionBoundary>
        <Files key={access.campaign?.id} campaignId={campaignId} />
      </SectionBoundary>
    </SettingsSection>
  );
}
