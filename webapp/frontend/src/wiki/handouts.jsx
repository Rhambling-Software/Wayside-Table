/**
 * A handout's pieces, shared by the Handouts page and the article page
 * (WIKI-14, lane 8 page P6, #734; the drawing's `revealForm`, `handoutPage`
 * and torn letter, 6d:637-676).
 *
 *   HandoutFile     the file itself: an image, a PDF previewed with
 *                   "Download the PDF" beside it (D61), or plain text
 *   RevealDialog    "Show the ledger's map": To (the picker, characters
 *                   first), "Post it in the campaign's Discord channel",
 *                   checked by default (D61) and there only when the campaign
 *                   has a channel (D36), when, and which piece (IS-098)
 *   TakeBackDialog  "Take back the ledger's map?" (IS-096)
 *
 * **Every file is read through `loreFileUrl`**, the authorised files route (W7).
 * A handout is never given a `/media/` address.
 */

import { useEffect, useState } from "react";
import {
  AudienceControl,
  Button,
  Check,
  Field,
  InlineError,
  Modal,
  Select,
  Target,
  audienceText,
  listWords,
  useAsync,
} from "../ui/index.js";
import { fetchCampaign, loreFileUrl } from "../api/campaigns.js";
import { canDiscord } from "../utils/discordChannel.js";
import { sessionLabel } from "../vocabulary.js";
import "./handouts.css";

/* ── Words ─────────────────────────────────────────────────────────────── */

const pagesWord = (n) => (n === 1 ? "1 page" : `${n} pages`);

/** The file's kind as a tag: "Image", "PDF · 4 pages", "Text". */
export function kindTag(att) {
  if (!att) return null;
  if (att.kind === "pdf") return att.pages ? `PDF · ${pagesWord(att.pages)}` : "PDF";
  if (att.kind === "image") return "Image";
  return "Text";
}

/** The file's kind mid-sentence: "an image", "a PDF, 4 pages", "plain text". */
export function kindPhrase(att) {
  if (!att) return null;
  if (att.kind === "pdf") return att.pages ? `a PDF, ${pagesWord(att.pages)}` : "a PDF";
  if (att.kind === "image") return "an image";
  return "plain text";
}

/** "Session 13", or W8's "Between sessions" for a reveal outside play. */
export function whenShown(sessionId, sessions) {
  if (!sessionId) return "Between sessions";
  const s = (sessions ?? []).find((x) => x.id === sessionId);
  return s ? sessionLabel(s) : "A session";
}

/** "Shown to Bastian Crowe and you in Session 13", "… between sessions". */
export function shownLine(reveal, sessions, me) {
  const who = audienceText(reveal.audience, { me });
  const when = reveal.session_id ? `in ${whenShown(reveal.session_id, sessions)}` : "between sessions";
  const to = reveal.audience?.kind === "table" ? "everyone" : reveal.audience?.kind === "party" ? "the party" : who;
  return `Shown to ${to} ${when}`;
}

/** Whether a page audience names only this reader: the drawing's "Just you". */
export function isJustYou(audience, me) {
  if (!audience || !me) return false;
  if (audience.kind === "mine") return audience.user?.user_id === me;
  if (audience.kind === "chosen") {
    const people = audience.people ?? [];
    return people.length > 0 && people.every((p) => p.user_id === me || p.played_by?.user_id === me);
  }
  return false;
}

/* ── The file ─────────────────────────────────────────────────────────── */

function TextFile({ src, title }) {
  const [state, setState] = useState({ src: null, text: null, failed: false });
  useEffect(() => {
    let gone = false;
    fetch(src, { credentials: "same-origin" })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status)))))
      .then((text) => !gone && setState({ src, text, failed: false }))
      .catch(() => !gone && setState({ src, text: null, failed: true }));
    return () => {
      gone = true;
    };
  }, [src]);
  const mine = state.src === src;
  if (mine && state.failed) return <p className="muted">The text didn’t load.</p>;
  if (!mine) return <p className="muted">Loading the text…</p>;
  return (
    <pre className="hfile__text" aria-label={title}>
      {state.text}
    </pre>
  );
}

/**
 * The file on the page. A PDF is the browser's own viewer in a same-origin
 * frame on a wide screen, and "Download the PDF" everywhere — on a phone the
 * frame is not drawn at all, since phone browsers show one page or none of a
 * framed PDF (survey §2.10).
 */
export function HandoutFile({ campaignId, attachment, title }) {
  const src = loreFileUrl(campaignId, attachment.id);
  if (attachment.kind === "image") {
    return (
      <figure className="hfile hfile--image">
        <img src={src} alt={title} />
      </figure>
    );
  }
  if (attachment.kind === "pdf") {
    return (
      <div className="hfile hfile--pdf">
        <iframe className="hfile__frame" src={src} title={`${title}, the PDF`} />
        <div className="hfile__bar">
          <span>{attachment.pages ? pagesWord(attachment.pages) : "A PDF"}</span>
          <a className="btn btn--sm" href={src} download>
            Download the PDF
          </a>
        </div>
      </div>
    );
  }
  return (
    <div className="hfile hfile--text">
      <TextFile src={src} title={title} />
    </div>
  );
}

/* ── Showing one ──────────────────────────────────────────────────────── */

/** The sessions a handout can be said to have been shown in: played, or
 *  being played — newest first. */
function shownInChoices(sessions) {
  return (sessions ?? [])
    .filter((s) => s.status === "completed" || s.status === "in_progress")
    .sort((a, b) => (b.number ?? 0) - (a.number ?? 0));
}

const startAudience = (roster) => ({ kind: "table", people: [], by: "characters", gms: roster?.gms ?? [] });

/**
 * "Show the ledger's map" (IS-096, D61). `onShown(reveal | null)` fires after
 * any answer: null when it failed, since an answer that never arrived may
 * still have made a reveal. One the server refused showed nobody anything.
 */
export function RevealDialog({ open, onClose, onShown, campaignId, entry, attachment, roster, sessions, create }) {
  const choices = shownInChoices(sessions);
  const live = choices.find((s) => s.status === "in_progress");
  const [audience, setAudience] = useState(() => startAudience(roster));
  const [discord, setDiscord] = useState(true);
  const [sessionId, setSessionId] = useState(live?.id ?? "");
  const [piece, setPiece] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const campaign = useAsync(() => fetchCampaign(campaignId));
  const { run: readCampaign } = campaign;
  useEffect(() => {
    if (open) readCampaign();
  }, [open, readCampaign, campaignId]);

  // A fresh form each time it opens (adjusted during render, not in an effect).
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setAudience(startAudience(roster));
      setDiscord(true);
      setSessionId(live?.id ?? "");
      setPiece("");
      setError(null);
    }
  }

  const chosenNobody = audience.kind === "chosen" && !(audience.people ?? []).length;
  const toPeople = audience.kind === "chosen";
  // Chosen people are messaged one by one, which needs no channel. Offered
  // too while the campaign isn't known: the server refuses what it can't post.
  const canPost = toPeople || !campaign.result || canDiscord(campaign.result);

  const show = async () => {
    setBusy(true);
    setError(null);
    try {
      const body = {
        audience:
          audience.kind === "chosen"
            ? {
                kind: "chosen",
                by: audience.by ?? "characters",
                people: (audience.people ?? []).map((p) =>
                  p.character_id ? { character_id: p.character_id } : { user_id: p.user_id },
                ),
              }
            : { kind: audience.kind },
        discord: discord && canPost,
        session_id: sessionId || null,
        piece_label: piece.trim() || null,
        attachment_id: attachment?.id ?? null,
      };
      const reveal = await create(campaignId, entry.id, body);
      onShown?.(reveal);
      onClose();
    } catch (err) {
      setError(err?.message || "Wayside Table couldn’t show it. Try again.");
      onShown?.(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Show “${entry.title}”`}
      className="hreveal"
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" onClick={show} busy={busy} why={chosenNobody ? "Choose who sees it." : undefined}>
            Show it
          </Button>
        </>
      }
    >
      <div className="form__row">
        <span className="form__lab">To</span>
        <AudienceControl
          value={audience}
          onChange={setAudience}
          roster={roster}
          gm
          use="article"
          options={["table", "party", "chosen"]}
          label="Show it to"
        />
      </div>
      <Target can={canPost}>
        <Check
          checked={discord}
          onChange={setDiscord}
          label={toPeople ? "Send it to them on Discord" : "Post it in the campaign’s Discord channel"}
        />
      </Target>
      <Select
        label="When"
        value={sessionId}
        onChange={(e) => setSessionId(e.target.value)}
        options={[
          { value: "", label: "Between sessions" },
          ...choices.map((s) => ({ value: s.id, label: sessionLabel(s) + (s.title && s.number != null ? ` · ${s.title}` : "") })),
        ]}
      />
      <Field
        label="Which piece"
        hint="For a letter shown a piece at a time: “The first third”."
        value={piece}
        maxLength={200}
        onChange={(e) => setPiece(e.target.value)}
      />
      {error && <InlineError>{error}</InlineError>}
    </Modal>
  );
}

/* ── Taking one back ──────────────────────────────────────────────────── */

/** "Bastian Crowe stops seeing it", "Tomás and Ines stop seeing it". The GMs
 *  are never named: they keep seeing everything (D97). */
function stopsSeeing(audience) {
  if (audience?.kind === "table") return "Everyone at the table stops seeing it.";
  if (audience?.kind === "party") return "The party stops seeing it.";
  const names = (audience?.people ?? []).map((p) => p.name).filter(Boolean);
  if (!names.length) return "They stop seeing it.";
  return `${listWords(names)} ${names.length > 1 ? "stop" : "stops"} seeing it.`;
}

export function TakeBackDialog({ reveal, title, onClose, onConfirm, busy, error }) {
  return (
    <Modal
      open={Boolean(reveal)}
      onClose={onClose}
      title={`Take back “${title}”?`}
      tier="confirm"
      confirmLabel="Take it back"
      onConfirm={onConfirm}
      busy={busy}
    >
      {reveal && (
        <p style={{ margin: 0 }}>
          {stopsSeeing(reveal.audience)} Anything they wrote about it stays theirs.
        </p>
      )}
      {error && <InlineError>{error}</InlineError>}
    </Modal>
  );
}
