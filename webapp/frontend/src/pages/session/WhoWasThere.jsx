/**
 * Who was there (SE-145; the drawing's `attendanceList`; #730).
 *
 * Who actually came, which is a different question from who said they would:
 * the RSVP roster is right before a session and wrong after it, where "Maybe"
 * is not an answer anybody is still waiting for. So this reads **attendance**
 * (`GET …/attendance`), with each row drawn as the roster draws it — the GM
 * first, "ran it"; each player as their character with the character's own
 * pronouns, and the person beneath — and "● There" or "● Not there", a word
 * beside every dot.
 *
 * Attendance nobody took is said as such, rather than as everybody "not
 * there". Marking it is the GM's, on the Review tab.
 */

import { Banner, Busy, Button } from "../../ui/index.js";
import Roster, { AnswerMark } from "../../components/session/Roster.jsx";
import { attendanceRoster, attendanceTaken } from "./read.js";

export default function WhoWasThere({ read, members }) {
  if (read.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="Who was there would not load"
        actions={
          <Button size="sm" onClick={read.retry}>
            Try again
          </Button>
        }
      >
        The rest of the page is fine.
      </Banner>
    );
  }
  if (read.status !== "done") return <Busy>Loading who was there…</Busy>;

  const taken = attendanceTaken(read.result);
  const roster = attendanceRoster(members, read.result);

  return (
    <>
      {!taken && <p className="muted sess__empty">Nobody has said who was there yet.</p>}
      <Roster
        roster={roster}
        gmSub="ran it"
        off={(row) => taken && !row.attended}
        end={(row) => {
          if (!taken) return null;
          if (row.attended) return <AnswerMark dot="yes" word="There" />;
          // The GM ran it; a GM nobody marked is not "not there".
          return row.role === "gm" ? null : <AnswerMark dot="no" word="Not there" />;
        }}
      />
    </>
  );
}
