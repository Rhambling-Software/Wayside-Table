/**
 * The pieces Settings → Files and Admin → Files share (#1181): what a file is
 * called, its preview, the viewer with zoom, and the way a file's address is
 * written down.
 *
 * **A preview is drawn from what the server says it is** (`preview.kind`):
 * a picture or map by its thumbnail (the server made it once from the
 * smallest tile level, never the 75 MB original), a text file by its first
 * lines, a PDF by an icon and its page count (the server draws no first page,
 * so none is tried here), and anything else by an icon. Every address is the
 * authenticated route; nothing here is a public link.
 */

import { useEffect, useState } from "react";
import { Button, Icon, Modal } from "../ui/index.js";
import { fetchTextPreview } from "../api/storedFiles.js";
import { fileSize } from "../utils/fileSize.js";
import "./filesShared.css";

const pages = (n) => `${n} ${n === 1 ? "page" : "pages"}`;

/** "Picture", "Map image", "PDF"…: the kind in one or two words. */
export function kindWord(f) {
  if (f.source === "map") return "Map image";
  if (f.source === "page_picture") return "Page picture";
  if (f.is_handout) return "Handout";
  if (f.content === "pdf") return "PDF";
  if (f.content === "text") return "Text file";
  if (f.content === "image") return "Picture";
  return "File";
}

/** What a file is called in a sentence: its kind, and the page or map it is on. */
export function fileName(f) {
  const where = f.map?.name ?? f.page?.title;
  return where ? `${kindWord(f)} on ${where}` : kindWord(f);
}

/**
 * `fileName` with what tells two files on one page apart: the stored-files
 * response carries no file name, so its size and the day it was added.
 */
export function fileTitle(f) {
  const bits = [fileSize(f.bytes), when(f.added_at)].filter(Boolean).join(", ");
  return `${fileName(f)} (${bits})`;
}

const WHY_UNUSED = {
  page_deleted: "Its page was deleted",
  map_deleted: "Its map was deleted",
  not_in_text: "No page uses it",
  no_record: "Nothing on a page records it",
};

export const whyUnused = (f) => WHY_UNUSED[f.reason] ?? "Nothing uses it";

export function when(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/** The icon for a file with nothing to draw. */
function TypeIcon({ f }) {
  const name = f.content === "pdf" ? "handouts" : f.content === "text" ? "note" : "lore";
  return <Icon name={name} />;
}

/** A text file's first lines, read when it comes into the page. */
export function TextLines({ url, label }) {
  const [state, setState] = useState({ status: "loading", lines: [] });
  useEffect(() => {
    let live = true;
    fetchTextPreview(url)
      .then((out) => live && setState({ status: "done", lines: (out?.lines ?? []).slice(0, 6) }))
      .catch(() => live && setState({ status: "failed", lines: [] }));
    return () => {
      live = false;
    };
  }, [url]);
  if (state.status === "failed") return <p className="files__nopreview faint">Can’t show its first lines.</p>;
  if (state.status === "loading") return <p className="files__nopreview faint">Reading…</p>;
  if (state.lines.length === 0) return <p className="files__nopreview faint">Empty.</p>;
  return (
    <pre className="files__lines" aria-label={`First lines of ${label}`}>
      {state.lines.join("\n")}
    </pre>
  );
}

/** What a GM sees in the list: the preview the server described. */
export function Preview({ f }) {
  const p = f.preview ?? { kind: "icon" };
  const label = fileName(f);
  if (p.kind === "image") {
    return (
      <img
        className="files__img"
        src={p.thumbnail_url}
        alt={f.map?.name ?? f.page?.title ?? kindWord(f)}
        loading="lazy"
        decoding="async"
      />
    );
  }
  if (p.kind === "text") return <TextLines url={p.text_url} label={label} />;
  return (
    <span className="files__icon">
      <TypeIcon f={f} />
      <span className="files__icon-t">
        {p.kind === "pdf" ? (p.pages ? `PDF · ${pages(p.pages)}` : "PDF") : kindWord(f)}
      </span>
    </span>
  );
}

/**
 * A picture at full size with zoom. The picture sits in a box a keyboard can
 * scroll; the buttons set its width as a share of the box, so "Fit" shows the
 * whole picture and the others show it larger, to be scrolled.
 */
const STEPS = [1, 1.5, 2, 3, 4];

export function PictureViewer({ open, onClose, title, src, alt }) {
  const [step, setStep] = useState(0);
  const [failed, setFailed] = useState(false);
  // Each opening starts at Fit: it is put back as the viewer closes.
  const close = () => {
    setStep(0);
    setFailed(false);
    onClose();
  };
  const zoom = STEPS[step];
  return (
    <Modal
      open={open}
      onClose={close}
      title={title}
      className="fileview"
      actions={
        <>
          <Button size="sm" disabled={step === 0} onClick={() => setStep((s) => Math.max(0, s - 1))} aria-label="Zoom out">
            −
          </Button>
          <Button size="sm" disabled={step === 0} onClick={() => setStep(0)}>
            Fit
          </Button>
          <Button
            size="sm"
            disabled={step === STEPS.length - 1}
            onClick={() => setStep((s) => Math.min(STEPS.length - 1, s + 1))}
            aria-label="Zoom in"
          >
            +
          </Button>
          <Button variant="primary" onClick={close}>
            Close
          </Button>
        </>
      }
    >
      {/* A tab stop on the scrolling box is what lets a keyboard scroll it. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="fileview__box" role="region" aria-label={`${title}, ${Math.round(zoom * 100)}%`} tabIndex={0}>
        {failed ? (
          <p className="faint">The picture won’t open.</p>
        ) : (
          open && (
            <img
              className="fileview__img"
              src={src}
              alt={alt}
              style={{ width: `${zoom * 100}%` }}
              onError={() => setFailed(true)}
            />
          )
        )}
      </div>
    </Modal>
  );
}
