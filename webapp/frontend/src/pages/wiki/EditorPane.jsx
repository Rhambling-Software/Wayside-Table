/**
 * EditorPane — the text half of the wiki's editor (WIKI-7, WIKI-8; the
 * drawing's `QBW.editor`, `shared/wiki.js:1397-1448`, lane 8 PR P3).
 *
 * D58: write on the left, the page as it will read on the right; on a
 * phone, Write and Preview. A native `<textarea>` — the survey's
 * recommendation (§2.5): it keeps the platform's own text editing, undo and
 * screen-reader behaviour, and adds no dependency. The drawing's coloured
 * copy under the text (`hl`) is not built; the preview beside it says the
 * same thing in the page's own type.
 *
 * - **The toolbar** (IS-039): bold, italic, strikethrough, heading, a wiki
 *   link, a web link, lists, a task list, a quote, a table, a picture, and
 *   — a GM's — a GM block; **◐** opens lane 7's `AudienceMenu`, characters
 *   first (IS-126), and writes the `:::` line for whoever was chosen
 *   (`markerFor`). Each button's name carries its shortcut (IS-040).
 * - **`[[` autocomplete** (IS-041): the pages this reader can see whose
 *   names start with (then contain) what is typed, ending with "Create …".
 *   The textarea keeps focus and drives the list: ↑↓, Enter or Tab, Escape.
 * - **Pasting** (IS-044, IS-045): a picture uploads to the page's private
 *   files and lands as `![…](…)` where it was pasted; a document's HTML
 *   comes across as Markdown, with an Undo.
 * - **Bring it in** (#1181): a picture written as an outside address stays a
 *   link until someone who may edit the page brings it in. The server fetches
 *   it once and stores it, and the text is rewritten to the stored address.
 *   Offered for each outside address found in the text, and from the picture
 *   button (a file, or an address). Not offered where it would be refused: to
 *   a player whose edit is only a suggestion, where only the GMs may add
 *   pictures, or on a page not yet made.
 * - **The preview** renders through `WikiText`, which never filters: the
 *   text in this pane is already only what the writer may read.
 */

import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AudienceMenu, Button, Field, Icon, Segmented, useOnClickOutside } from "../../ui/index.js";
import { WikiText } from "../../wiki/WikiText.jsx";
import { acInsert, acItems, acMaps, acQuery, applyTool, carryRange, htmlToMarkdown, markerFor } from "../../wiki/editorText.js";
import { mapEmbedLoader } from "../../wiki/MapEmbed.jsx";
import { caretPoint } from "../../wiki/caretPoint.js";
import { bringPictureIn, loreFileUrl, uploadLoreAttachment } from "../../api/campaigns.js";
import { bringIntoText, hostOf, outsidePictures } from "../../wiki/outsidePictures.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";

const TOOLS = [
  ["bold", "B", "Bold · Ctrl+B"],
  ["italic", "I", "Italic · Ctrl+I"],
  ["strike", "S", "Strikethrough"],
  ["h2", "H", "Heading"],
  ["link", "[[ ]]", "Wiki link · Ctrl+K"],
  ["url", "↗", "Web link"],
  ["list", "•", "Bulleted list"],
  // Named from its visible "1." first: axe 4.14 (label-content-name-mismatch)
  // wants what is seen inside the name, and a glyph hidden from readers
  // still counts. The tooltip stays "Numbered list".
  ["olist", "1.", "1. Numbered list", "Numbered list"],
  ["task", "☐", "Task list"],
  ["quote", "❝", "Quote"],
  ["table", "⊞", "Table"],
  ["img", "▣", "Add a picture · or paste one"],
];

const BRING_HINT = "Bringing a picture in copies it to this server.";
const ONLY_GMS = "Only the GMs of this campaign can add pictures and files.";

/** "heron.png · example.com": enough to tell two pictures apart. */
function shortName(url) {
  let name = "";
  try {
    name = decodeURIComponent(new URL(url).pathname.split("/").filter(Boolean).pop() ?? "");
  } catch {
    /* an address that does not parse is named by itself */
  }
  return name ? `${name} · ${hostOf(url)}` : hostOf(url);
}

const SHORTCUTS = { b: "bold", i: "italic", k: "link" };

/** ◐: lane 7's picker, anchored under the toolbar, writing a block. */
function BlockPicker({ roster, isGm, onDone }) {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState(null);
  const anchor = useRef(null);
  const panel = useRef(null);
  const button = useRef(null);
  const panelId = useId();

  const close = (answer) => {
    setOpen(false);
    button.current?.focus();
    if (answer) onDone(answer);
  };
  useOnClickOutside(anchor, () => setOpen(false), open);

  useEffect(() => {
    if (!open) return undefined;
    (panel.current?.querySelector("input[type=radio]:checked") ?? panel.current?.querySelector("input"))?.focus();
    const onKey = (e) => {
      if (!panel.current?.contains(e.target)) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        close(null);
      } else if (e.key === "Enter" && e.target.matches?.("input")) {
        e.preventDefault();
        close(value);
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
    // `close` is recreated each render and reads `value`; the listener is
    // re-bound whenever either would change what it does.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, value]);

  const gms = roster?.gms ?? [];
  return (
    <span className="anchor ed-blockpick" ref={anchor}>
      <button
        type="button"
        ref={button}
        className="ed-tool ed-tool--for"
        aria-label="A block for some people"
        title="A block for some people"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => {
          if (open) {
            setOpen(false);
            return;
          }
          setValue(isGm ? { kind: "gm", people: [], by: "characters", gms } : null);
          setOpen(true);
        }}
      >
        ◐
      </button>
      {open && (
        <div className="ed-blockpick__panel">
          <AudienceMenu
            floating
            id={panelId}
            panelRef={panel}
            value={value}
            onChange={setValue}
            roster={roster}
            gm={isGm}
            use="article"
            options={isGm ? ["gm", "party", "chosen"] : ["party", "chosen"]}
            label="Who is this block for?"
            onPick={(next) => close(next)}
          />
          {value?.kind === "chosen" && (
            <div className="ed-blockpick__done">
              <Button size="sm" variant="primary" disabled={!value.people?.length} onClick={() => close(value)}>
                Add the block
              </Button>
            </div>
          )}
        </div>
      )}
    </span>
  );
}

/** "3 pages and 1 map", for the menu's live line. */
function matchCount(pages, maps) {
  const parts = [`${pages} page${pages === 1 ? "" : "s"}`];
  if (maps) parts.push(`${maps} map${maps === 1 ? "" : "s"}`);
  return parts.join(" and ");
}

export default function EditorPane({
  value,
  onChange,
  campaignId,
  entryId,
  entries,
  roster,
  isGm,
  phone,
  heading,
  badge,
  resolveLink,
  wantedHref,
  onSave,
  onUploadState,
  mayAddPictures = true,
  canBringIn = false,
}) {
  const ta = useRef(null);
  const valueRef = useRef(value);
  useEffect(() => {
    valueRef.current = value;
  }, [value]);
  const [layout, setLayout] = useState(phone ? "write" : "split");
  const [caret, setCaret] = useState(null);
  const [acActive, setAcActive] = useState(0);
  const [acClosedAt, setAcClosedAt] = useState(null);
  const [pasted, setPasted] = useState(null); // { before } — the document paste's Undo
  const listId = useId();
  const liveId = useId();

  // A phone has no room for two panes: Split is not offered there, and a
  // layout left on it reads as Write.
  const shown = phone && layout === "split" ? "write" : layout;

  const select = (start, end = start) => {
    requestAnimationFrame(() => {
      const el = ta.current;
      if (!el) return;
      el.focus({ preventScroll: true });
      el.setSelectionRange(start, end);
      setCaret(end);
    });
  };

  const tool = (k, marker) => {
    const el = ta.current;
    const start = el ? el.selectionStart : value.length;
    const end = el ? el.selectionEnd : value.length;
    const out = applyTool(value, start, end, k, marker);
    onChange(out.value);
    select(out.start, out.end);
  };

  /* `[[` autocomplete */
  const query = caret != null && caret !== acClosedAt ? acQuery(value, caret) : null;
  // The campaign's maps, for `![[Map: …]]` (#1277): fetched the first time
  // the menu opens, and only if it does.
  const mapLoader = useMemo(() => (campaignId ? mapEmbedLoader(campaignId) : null), [campaignId]);
  const [maps, setMaps] = useState(null);
  const wantMaps = query != null && mapLoader && maps === null;
  useEffect(() => {
    if (!wantMaps) return undefined;
    let alive = true;
    mapLoader
      .load()
      .then((all) => alive && setMaps(all ?? []))
      .catch(() => alive && setMaps([]));
    return () => {
      alive = false;
    };
  }, [wantMaps, mapLoader]);
  const found = query != null ? acMaps(query, maps) : { only: false, maps: [] };
  const items = query != null && !found.only ? acItems(query, entries) : [];
  const options =
    query != null
      ? [
          ...items.map((e) => ({ title: e.title, type: ENTRY_TYPE_LABELS[e.entry_type] ?? e.entry_type })),
          ...found.maps.map((m) => ({ title: m.title, type: "Map" })),
          ...(query.trim() && !found.only ? [{ title: query.trim(), type: "New page", create: true }] : []),
        ]
      : [];
  const acOpen = options.length > 0;
  const active = Math.min(acActive, Math.max(0, options.length - 1));

  // The menu opens under the line being typed, inside the pane, and above the
  // line when there is no room below it (#1261). Where nothing can be measured
  // it keeps the stylesheet's place under the box's top edge.
  const acMenu = useRef(null);
  const placeMenu = () => {
    const menu = acMenu.current;
    const el = ta.current;
    if (!menu || !el) return;
    const at = caretPoint(el, caret ?? value.length);
    if (!at) return;
    const gap = 4;
    const pane = el.parentElement?.clientWidth ?? el.clientWidth;
    const left = Math.max(gap, Math.min(el.offsetLeft + at.left, pane - menu.offsetWidth - gap));
    const below = el.offsetTop + at.top + at.height + gap;
    const roomBelow = el.offsetTop + el.clientHeight - below;
    const above = el.offsetTop + at.top - menu.offsetHeight - gap;
    const top = roomBelow < menu.offsetHeight && above >= el.offsetTop ? above : below;
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
  };
  useLayoutEffect(placeMenu);

  const pick = (opt) => {
    const out = acInsert(value, caret ?? value.length, opt.title);
    onChange(out.value);
    setAcActive(0);
    select(out.caret);
  };

  const onKeyDown = (e) => {
    if (acOpen) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const n = options.length;
        setAcActive((active + (e.key === "ArrowDown" ? 1 : n - 1)) % n);
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        pick(options[active]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setAcClosedAt(caret);
        return;
      }
    }
    if ((e.ctrlKey || e.metaKey) && !e.altKey) {
      const k = e.key.toLowerCase();
      if (k === "s") {
        e.preventDefault();
        onSave?.();
        return;
      }
      if (SHORTCUTS[k]) {
        e.preventDefault();
        tool(SHORTCUTS[k]);
      }
    }
  };

  const trackCaret = (e) => setCaret(e.currentTarget.selectionEnd);

  /* A picture is an upload, pasted or chosen with ▣ (#1138, D297): the text
     only ever points at the page's own copy of it. */
  const pickerRef = useRef(null);
  const pickerAt = useRef({ start: 0, end: 0, text: "" });

  /** Put `md` where `place` was asked for, in the text as it is now: the writer may have typed on (#1716). */
  const insertAtPlace = (md, place) => {
    const current = valueRef.current;
    const { start, end } = carryRange(place.text, current, place.start, place.end);
    const next = current.slice(0, start) + md + current.slice(end);
    // Read again at once by the next picture to arrive.
    valueRef.current = next;
    onChange(next);
    const after = start + md.length;
    if (current === place.text) {
      select(after);
      return;
    }
    // Typing goes on where it was.
    const el = ta.current;
    if (!el || document.activeElement !== el) return;
    const moved = (c) => (c < start ? c : c >= end ? c + next.length - current.length : after);
    select(moved(el.selectionStart), moved(el.selectionEnd));
  };

  const uploadPicture = async (file, place) => {
    if (!entryId) {
      onUploadState?.({ state: "failed", name: file.name, message: "Create the page first, then add the picture." });
      return;
    }
    onUploadState?.({ state: "uploading", name: file.name });
    try {
      const att = await uploadLoreAttachment(campaignId, entryId, file);
      const md = `![${file.name.replace(/\.[^.]+$/, "")}](${loreFileUrl(campaignId, att.id)})`;
      insertAtPlace(md, place);
      onUploadState?.(null);
    } catch (err) {
      onUploadState?.({ state: "failed", name: file.name, message: err?.message ?? "It didn’t upload." });
    }
  };

  /* Bring it in (#1181) */
  const outside = useMemo(
    () => (canBringIn ? [...new Set(outsidePictures(value).map((p) => p.url))] : []),
    [canBringIn, value],
  );
  const [bring, setBring] = useState({ busy: null, error: null });
  const [pictureOpen, setPictureOpen] = useState(false);
  const [address, setAddress] = useState("");
  const pictureBtn = useRef(null);
  const chooseBtn = useRef(null);

  const why = (err) => {
    if (err?.status === 429) {
      return err.message || "A lot of pictures were brought in just now. Try again in a few minutes.";
    }
    return err?.message || "Wayside Table couldn’t bring that picture in.";
  };

  /** One address; `place` puts a new picture in the text where it was asked for. */
  const bringOne = async (url, place = null) => {
    setBring({ busy: url, error: null });
    try {
      const att = await bringPictureIn(campaignId, entryId, url);
      const stored = att.url ?? loreFileUrl(campaignId, att.id);
      if (place) {
        insertAtPlace(`![](${stored})`, { ...place, end: place.start });
      } else {
        const next = bringIntoText(valueRef.current, url, stored);
        // Read again at once by the next picture of a "bring them all in".
        valueRef.current = next;
        onChange(next);
      }
      setBring({ busy: null, error: null });
      return true;
    } catch (err) {
      setBring({ busy: null, error: { url, message: why(err) } });
      return false;
    }
  };

  const bringAll = async () => {
    for (const url of outside) {
      if (!(await bringOne(url))) return;
    }
  };

  const closePicture = (back = true) => {
    setPictureOpen(false);
    if (back) pictureBtn.current?.focus();
  };

  useEffect(() => {
    if (pictureOpen) chooseBtn.current?.focus();
  }, [pictureOpen]);

  const submitAddress = async (e) => {
    e.preventDefault();
    const url = address.trim();
    if (!url) return;
    if (!/^https:\/\//i.test(url)) {
      setBring({ busy: null, error: { url, message: "Only addresses that start with https:// can be brought in." } });
      return;
    }
    if (await bringOne(url, pickerAt.current)) {
      setAddress("");
      closePicture();
    }
  };

  /* Pasting */
  const onPaste = async (e) => {
    const el = e.currentTarget;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const file = [...(e.clipboardData?.items ?? [])]
      .filter((it) => it.kind === "file" && it.type.startsWith("image/"))
      .map((it) => it.getAsFile())
      .find(Boolean);
    if (file) {
      e.preventDefault();
      if (!mayAddPictures) {
        onUploadState?.({ state: "failed", name: file.name, message: ONLY_GMS });
        return;
      }
      uploadPicture(file, { start, end, text: value });
      return;
    }
    const md = htmlToMarkdown(e.clipboardData?.getData?.("text/html"));
    if (md) {
      e.preventDefault();
      setPasted({ before: value });
      onChange(value.slice(0, start) + md + value.slice(end));
      select(start + md.length);
    }
  };

  const layoutOptions = phone
    ? [
        { value: "write", label: "Write" },
        { value: "preview", label: "Preview" },
      ]
    : [
        { value: "split", label: "Split" },
        { value: "write", label: "Write" },
        { value: "preview", label: "Preview" },
      ];

  return (
    <div className={`ed-pane ed-pane--${shown}${phone ? " ed-pane--phone" : ""}`}>
      <div className="ed-pane__head">
        <div className="ed-pane__title">{heading}</div>
        {badge && <div className="ed-pane__badge">{badge}</div>}
      </div>
      {!isGm && (
        <p className="ed-pane__note">
          You are editing what players can see. Anything the GM keeps private on this page stays exactly as it is.
        </p>
      )}
      <div className="ed-pane__bar">
        <div className="ed-tools" role="toolbar" aria-label="Formatting">
          {TOOLS.filter(([k]) => k !== "img" || mayAddPictures).map(([k, glyph, label, tip = label]) => (
            <button
              key={k}
              type="button"
              ref={k === "img" ? pictureBtn : undefined}
              className={`ed-tool ed-tool--${k}`}
              aria-label={label}
              title={tip}
              aria-haspopup={k === "img" && canBringIn ? "dialog" : undefined}
              aria-expanded={k === "img" && canBringIn ? pictureOpen : undefined}
              onClick={() => {
                if (k !== "img") return tool(k);
                const el = ta.current;
                pickerAt.current = {
                  start: el ? el.selectionStart : value.length,
                  end: el ? el.selectionEnd : value.length,
                  text: value,
                };
                if (canBringIn) {
                  setBring((b) => ({ ...b, error: null }));
                  setPictureOpen((o) => !o);
                  return;
                }
                pickerRef.current?.click();
              }}
            >
              {glyph}
            </button>
          ))}
          <input
            ref={pickerRef}
            type="file"
            accept="image/*"
            className="sr-only"
            tabIndex={-1}
            aria-hidden="true"
            data-testid="ed-picture-input"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) uploadPicture(file, pickerAt.current);
            }}
          />
          {isGm && (
            <button
              type="button"
              className="ed-tool ed-tool--gm"
              aria-label="GM-only block"
              title="GM-only block"
              onClick={() => tool("block", ":::gm")}
            >
              GM
            </button>
          )}
          <BlockPicker roster={roster} isGm={isGm} onDone={(aud) => tool("block", markerFor(aud))} />
        </div>
        <Segmented className="ed-pane__tabs" label="Show" value={shown} options={layoutOptions} onChange={setLayout} />
      </div>
      {pictureOpen && canBringIn && (
        <div
          className="ed-bring ed-bring--panel"
          role="dialog"
          aria-label="Add a picture"
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.preventDefault();
              e.stopPropagation();
              closePicture();
            }
          }}
        >
          <Button
            ref={chooseBtn}
            size="sm"
            onClick={() => {
              closePicture(false);
              pickerRef.current?.click();
            }}
          >
            Choose a file
          </Button>
          <form className="ed-bring__form" onSubmit={submitAddress}>
            <Field
              label="Or a web address"
              type="url"
              inputMode="url"
              placeholder="https://"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              hint={BRING_HINT}
            />
            <Button type="submit" size="sm" busy={bring.busy != null} disabled={!address.trim()}>
              Bring it in
            </Button>
          </form>
          <Button size="sm" variant="ghost" onClick={() => closePicture()}>
            Close
          </Button>
        </div>
      )}
      {outside.length > 0 && (
        <div className="ed-bring" role="group" aria-label="Pictures on other sites">
          <p className="ed-bring__t">
            {outside.length === 1 ? "A picture here is on another site." : `${outside.length} pictures here are on other sites.`}
          </p>
          <ul className="ed-bring__list">
            {outside.map((url) => (
              <li key={url}>
                <span className="ed-bring__what" title={url}>
                  {shortName(url)}
                </span>
                <Button
                  size="sm"
                  busy={bring.busy === url}
                  disabled={bring.busy != null && bring.busy !== url}
                  onClick={() => bringOne(url)}
                  aria-label={`Bring in ${shortName(url)}`}
                >
                  Bring it in
                </Button>
              </li>
            ))}
          </ul>
          {outside.length > 1 && (
            <Button size="sm" disabled={bring.busy != null} onClick={bringAll}>
              Bring them all in
            </Button>
          )}
          <p className="faint ed-bring__hint">{BRING_HINT}</p>
        </div>
      )}
      {bring.error && (
        <p className="form__err ed-bring__err" role="alert">
          <Icon name="warning" /> {bring.error.message}
        </p>
      )}
      {pasted && (
        <div className="ed-pane__pasted" role="status">
          <span>
            <b>Pasted from a document, as Markdown.</b> Its headings, bold and lists came across; its colors and fonts
            didn’t.
          </span>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              onChange(pasted.before);
              setPasted(null);
            }}
          >
            Undo
          </Button>
        </div>
      )}
      <div className="ed-pane__panes">
        <div className="ed-pane__src">
          <textarea
            ref={ta}
            className="ed-pane__ta"
            aria-label="Page source (Markdown)"
            spellCheck
            value={value}
            role={acOpen ? "combobox" : undefined}
            aria-expanded={acOpen ? true : undefined}
            aria-autocomplete="list"
            aria-controls={acOpen ? listId : undefined}
            aria-activedescendant={acOpen ? `${listId}-${active}` : undefined}
            aria-describedby={liveId}
            onChange={(e) => {
              onChange(e.target.value);
              setCaret(e.target.selectionEnd);
              setAcClosedAt(null);
              if (pasted) setPasted(null);
            }}
            onKeyDown={onKeyDown}
            onSelect={trackCaret}
            onClick={trackCaret}
            onPaste={onPaste}
            onScroll={acOpen ? placeMenu : undefined}
          />
          {acOpen && (
            <div ref={acMenu} className="ed-ac" role="listbox" id={listId} aria-label="Link to a page">
              {options.map((o, i) => (
                <button
                  key={`${o.title}-${i}`}
                  id={`${listId}-${i}`}
                  type="button"
                  role="option"
                  tabIndex={-1}
                  aria-selected={i === active}
                  className={`ed-ac__opt${i === active ? " is-active" : ""}${o.create ? " ed-ac__opt--new" : ""}`}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    pick(o);
                  }}
                >
                  <span className="ed-ac__t">{o.create ? `Create “${o.title}…”` : o.title}</span>
                  <span className="ed-ac__type">{o.type}</span>
                </button>
              ))}
            </div>
          )}
          <span className="sr-only" id={liveId} role="status">
            {acOpen
              ? `${matchCount(items.length, found.maps.length)} match “${query}”. Enter links the first, arrow keys choose, Escape closes.`
              : ""}
          </span>
        </div>
        <div className="ed-pane__pre" role="region" aria-label="Preview">
          {value.trim() ? (
            <WikiText text={value} resolveLink={resolveLink} wantedHref={wantedHref} campaignId={campaignId} idPrefix="pv-" />
          ) : (
            <p className="faint">Nothing written yet.</p>
          )}
        </div>
      </div>
      <div className="ed-pane__foot faint">
        <Icon name="wiki" /> Markdown · <code>[[</code> links a page
        {isGm && (
          <>
            {" "}
            · <code>:::gm</code> starts a GM-only block, <code>:::for</code> a block for some people
          </>
        )}
      </div>
    </div>
  );
}
