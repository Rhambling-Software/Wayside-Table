/**
 * NamePage — "the bare name, afterwards" (D72, IS-399; lane 6c's WIKI-8
 * still, lane 8 PR P3). `/campaigns/:id/wiki/name/:title`.
 *
 * Two pages share a name, each carrying its kind after it — *Kettlebridge
 * (town)*, *Kettlebridge (boat)* — so a link saved to the bare name lands
 * here and lists both, among the pages this reader can see
 * (`GET …/lore/by-name/:name`). One page left for her is opened straight
 * away. A GM can point the bare name at one of them instead.
 */

import { useEffect, useState } from "react";
import { Link, Navigate, useParams } from "react-router";
import { Banner, Busy, Button, Doc, useAsync } from "../../ui/index.js";
import { useIsGm } from "../../hooks/useCampaignRole.js";
import { fetchLoreByName, setLoreNameTarget } from "../../api/campaigns.js";
import { ENTRY_TYPE_LABELS } from "../../entryTypes.js";
import { WIKI } from "../../vocabulary.js";
import { plainWikiText } from "../../wiki/plainWikiText.js";
import "./Editor.css";

export default function NamePage() {
  const { id: campaignId, title } = useParams();
  const { gm: isGm } = useIsGm(campaignId);
  const load = useAsync(() => fetchLoreByName(campaignId, title));
  const { run } = load;
  useEffect(() => {
    run();
  }, [run, campaignId, title]);
  const [pointed, setPointed] = useState(null);
  const [error, setError] = useState(null);

  if (load.status === "idle" || load.busy) {
    return (
      <Doc className="qb qb-wiki" label={WIKI}>
        <Busy>Looking the name up…</Busy>
      </Doc>
    );
  }
  if (load.failed) {
    if (load.error?.status === 404) {
      return (
        <Doc className="qb qb-wiki" label={WIKI} title={title}>
          <p className="muted">No page has that name yet.</p>
          <div className="row-wrap">
            <Link className="btn btn--primary" to={`/campaigns/${campaignId}/wiki/new?title=${encodeURIComponent(title)}`}>
              Start writing it
            </Link>
            <Link className="btn btn--ghost" to={`/campaigns/${campaignId}/wiki`}>
              Back to the wiki
            </Link>
          </div>
        </Doc>
      );
    }
    return (
      <Doc className="qb qb-wiki" label={WIKI} title={title}>
        <Banner kind="warn" title="This did not load" actions={<Button onClick={load.retry}>Try again</Button>}>
          Nothing has changed.
        </Banner>
      </Doc>
    );
  }

  const { name, pages } = load.result;
  if (pages.length === 1) return <Navigate replace to={`/campaigns/${campaignId}/wiki/${pages[0].id}`} />;

  const point = async (entryId) => {
    setError(null);
    try {
      await setLoreNameTarget(campaignId, name, entryId);
      setPointed(entryId);
    } catch (err) {
      setError(err.message ?? "That didn't save.");
    }
  };

  return (
    <Doc className="qb qb-wiki namepage" label={WIKI} title={name} lead={`${pages.length === 2 ? "Two" : pages.length} pages share this name. Which did you mean?`}>
      <ul className="namepage__list">
        {pages.map((p) => (
          <li key={p.id} className="namepage__item">
            <Link to={`/campaigns/${campaignId}/wiki/${p.id}`}>
              <b>{p.title}</b>
            </Link>
            <span className="faint">
              {ENTRY_TYPE_LABELS[p.entry_type] ?? p.entry_type}
              {p.summary ? ` · ${plainWikiText(p.summary)}` : ""}
            </span>
            {isGm &&
              (pointed === p.id ? (
                <span className="faint">“{name}” opens this page now.</span>
              ) : (
                <Button size="sm" variant="ghost" onClick={() => point(p.id)}>
                  Make “{name}” open this one
                </Button>
              ))}
          </li>
        ))}
      </ul>
      {error && <p className="form__err">{error}</p>}
    </Doc>
  );
}
