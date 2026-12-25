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
 * there" — and without the members listed under it (R1-6). Marking it is the
 * GM's, on the Review tab.
 */

import { Banner, Busy, Button } from "../../ui/index.js";
import Roster, { AnswerMark } from "../../components/session/Roster.jsx";
import { attendanceRoster, attendanceTaken } from "./read.js";

export default function WhoWasThere({ read, members }) {
  if (read.status === "failed") {
    return (
      <Banner
        kind="warn"
        title="Wayside Table couldn’t load who was there"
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

  // Nothing marked is the sentence and only the sentence (R1-6). The whole
  // membership listed beneath it, unmarked, read as "these people were there"
  // under "nobody has said who was there" — the page contradicting itself.
  // Until somebody is marked there is nobody to list; the list with a toggle
  // on each row is the GM's, on the Review tab.
  if (!attendanceTaken(read.result)) {
    return <p className="muted sess__empty">Nobody has said who was there yet.</p>;
  }

  return (
    <Roster
      roster={attendanceRoster(members, read.result)}
      gmSub="ran it"
      off={(row) => !row.attended}
      end={(row) => {
        if (row.attended) return <AnswerMark dot="yes" word="There" />;
        // The GM ran it; a GM nobody marked is not "not there".
        return row.role === "gm" ? null : <AnswerMark dot="no" word="Not there" />;
      }}
    />
  );
}
