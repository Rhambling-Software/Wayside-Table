/**
 * Who the recording heard (API-025; the drawing's `speakersTable`; #730).
 *
 * Folded under the recording: "Who the recording heard · 6 voices · one looks
 * thin", then Who / Talking / Lines. A voice that talked for forty minutes
 * and came out as twelve lines is the thing to notice, so it says so in words
 * beside the number. The labels are read-only: naming a voice waits for #542
 * (D103).
 *
 * Absent for a session recorded before the rows were kept (#335) — there is
 * nothing to show, and an empty table would say the recording heard nobody.
 */

import { Banner, Button, Icon } from "../../ui/index.js";
import { speakerRows, speakersSub } from "./review.js";

export default function ReviewSpeakers({ read, members }) {
  if (read.status === "busy") return null;
  if (read.status === "failed") {
    return (
      <details className="log sess-rev__fold">
        <summary>
          <span className="log__chev" aria-hidden="true">
            ›
          </span>
          <span className="log__sum">Who the recording heard</span>
          <span className="log__sub">wouldn’t load</span>
        </summary>
        <div className="log__body">
          <Banner
            kind="warn"
            title="Who the recording heard wouldn’t load"
            actions={
              <Button size="sm" onClick={read.load}>
                Try again
              </Button>
            }
          >
            The rest of the page is fine.
          </Banner>
        </div>
      </details>
    );
  }
  const rows = speakerRows(read.value, members);
  if (!rows.length) return null;
  return (
    <details className="log sess-rev__fold">
      <summary>
        <span className="log__chev" aria-hidden="true">
          ›
        </span>
        <span className="log__sum">Who the recording heard</span>
        <span className="log__sub">{speakersSub(rows)}</span>
      </summary>
      <div className="log__body">
        <table className="sess-grid sess-speakers">
          <thead>
            <tr>
              <th scope="col">Who</th>
              <th scope="col">Talking</th>
              <th scope="col">Lines</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <th scope="row">
                  {r.who}
                  {r.pronouns && (
                    <>
                      {" "}
                      <span className="faint sess-speakers__pron">{r.pronouns}</span>
                    </>
                  )}
                </th>
                <td className="tnum">{r.talking}</td>
                <td className="tnum">
                  {r.lines.toLocaleString()}
                  {r.thin && (
                    <span className="sess-thin">
                      <Icon name="warning" /> far fewer than their talking time suggests: their track
                      may not have transcribed well
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
