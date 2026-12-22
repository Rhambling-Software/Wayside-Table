/**
 * Printing handouts (#1554; the drawing's lane 4 `print`; `docs/design/printing-handouts.md`).
 *
 * `/sessions/:id/print`, signed in, outside the shell. What the server sends
 * is what the players saw (the reveal's frozen title and player text), so
 * nothing GM-only can be here to print. One handout to a sheet, the campaign
 * and session at the foot. The toolbar is for the screen only; the browser's
 * print dialog opens once, when the pages are loaded.
 */

import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { Banner, Button } from "../../ui/index.js";
import { fetchPrintHandouts } from "../../api/handouts.js";
import LoadingScreen from "../../components/LoadingScreen.jsx";
import "./PrintHandouts.css";

const KIND_WORDS = { stat_block: "Stat block", statblock: "Stat block", handout: "Handout" };
const kindWord = (kind) =>
  KIND_WORDS[kind] ?? (kind ? kind.charAt(0).toUpperCase() + kind.slice(1).replace(/_/g, " ") : "Handout");

export default function PrintHandouts() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const printed = useRef(false);
  const reveal = params.getAll("reveal").join(",");
  const card = params.get("card");

  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    printed.current = false;
    fetchPrintHandouts(id, { reveal: reveal ? reveal.split(",") : [], card }).then(
      (d) => live && setData(d),
      (e) => live && setError(e?.message || "Quest Board couldn’t load the handouts to print."),
    );
    return () => {
      live = false;
    };
  }, [id, reveal, card]);

  useEffect(() => {
    if (data && !printed.current) {
      printed.current = true;
      window.print();
    }
  }, [data]);

  const close = () => {
    window.close();
    // A tab the page didn't open can't be closed by script; go back instead.
    navigate(`/sessions/${id}`);
  };

  const foot = data && `${data.campaign_name}${data.session_number != null ? ` · Session ${data.session_number}` : ""}`;

  return (
    <div className="prh">
      <header className="prh__bar">
        <Button onClick={() => window.print()} disabled={!data}>
          Print
        </Button>
        <Button variant="ghost" onClick={close}>
          Close
        </Button>
      </header>
      <main id="main" className="prh__main">
        <h1 className="sr-only">Handouts to print</h1>
        {error && (
          <Banner kind="warn" title="Quest Board can’t print these">
            {error}
          </Banner>
        )}
        {!error && !data && <LoadingScreen />}
        {data &&
          data.handouts.map((h) => (
            <article key={h.id} className="prh__page">
              <div className="prh__kind">{kindWord(h.kind)}</div>
              <h2 className="prh__title">{h.title}</h2>
              <p className="prh__text">{h.player_text}</p>
              <div className="prh__foot">{foot}</div>
            </article>
          ))}
      </main>
    </div>
  );
}
