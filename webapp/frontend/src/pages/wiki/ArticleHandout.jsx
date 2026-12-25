/**
 * A handout on its own page (WIKI-14, lane 8 page P6; the drawing's
 * `handoutPage` and the torn letter, 6d:645-676).
 *
 * Any page with a file attached draws it here, above its text: an image, a
 * PDF previewed with "Download the PDF" beside it (D61), or plain text — all
 * read through the authorised files route (W7). A GM also reads who it went
 * to, one line per reveal ("The first third · Session 11 · Everyone at the
 * table"), and can show it (again, for the next piece) or take one back.
 *
 * Nothing renders for a page with no file, so the article page is unchanged
 * for every other page.
 */

import { useCallback, useEffect, useState } from "react";
import { AudiencePill, Button, InlineError, useAsync } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import { useRoster } from "../discussions/useTalk.js";
import {
  createHandoutReveal,
  fetchAttachments,
  fetchHandoutReveals,
  revokeHandoutReveal,
} from "../../api/handouts.js";
import { HandoutFile, RevealDialog, TakeBackDialog, kindPhrase, whenShown } from "../../wiki/handouts.jsx";
import "../../wiki/handouts.css";

export function ArticleHandout({ campaignId, entry, isGm, sessions }) {
  const { user } = useAuth();
  const me = user?.id ?? null;
  const roster = useRoster(isGm ? campaignId : null, me);

  const load = useAsync(async () => {
    const attachments = await fetchAttachments(campaignId, entry.id, { cache: false });
    const reveals = isGm && attachments?.length ? await fetchHandoutReveals(campaignId, entry.id) : [];
    return { attachments: attachments ?? [], reveals: reveals ?? [] };
  });
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId, entry.id, isGm]);

  const [showing, setShowing] = useState(false);
  const [taking, setTaking] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const takeBack = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      await revokeHandoutReveal(campaignId, taking.id);
      setTaking(null);
      run();
    } catch (err) {
      setError(err?.message || "Wayside Table couldn’t take it back. Try again.");
    } finally {
      setBusy(false);
    }
  }, [campaignId, taking, run]);

  if (load.failed) return <InlineError onRetry={load.retry}>This page’s files didn’t load.</InlineError>;
  if (load.status !== "done" || !load.result.attachments.length) return null;
  const { attachments, reveals } = load.result;
  const first = attachments[0];

  return (
    <section className="hpanel" aria-label="The handout">
      <p className="hpanel__line">
        {isGm && !reveals.length ? `Not shown yet · ${kindPhrase(first)}` : cap(kindPhrase(first))}
      </p>
      {attachments.map((a) => (
        <HandoutFile key={a.id} campaignId={campaignId} attachment={a} title={entry.title} />
      ))}
      {isGm && (
        <>
          {reveals.length > 0 && (
            <ul className="hpanel__pieces" aria-label="Who it was shown to">
              {reveals.map((r) => (
                <li key={r.id}>
                  <b>{r.piece_label || "Shown"}</b>
                  <span className="faint">{whenShown(r.session_id, sessions)}</span>
                  <AudiencePill audience={r.audience} me={me} />
                  <Button size="sm" variant="ghost" onClick={() => {
                      setError(null);
                      setTaking(r);
                    }}>
                    Take it back
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <div className="hpanel__acts">
            <Button size="sm" variant={reveals.length ? "default" : "primary"} onClick={() => setShowing(true)}>
              Show it
            </Button>
          </div>
          {showing && (
            <RevealDialog
              open
              onClose={() => setShowing(false)}
              onShown={() => run()}
              campaignId={campaignId}
              entry={entry}
              attachment={first}
              roster={roster}
              sessions={sessions}
              create={createHandoutReveal}
            />
          )}
          <TakeBackDialog
            reveal={taking}
            title={entry.title}
            busy={busy}
            error={error}
            onClose={() => setTaking(null)}
            onConfirm={takeBack}
          />
        </>
      )}
    </section>
  );
}

const cap = (s) => (s ? s[0].toUpperCase() + s.slice(1) : s);
