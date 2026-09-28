import { NotifyGrid } from "./index.jsx";

/** The kit's rows, in the drawing's order. */
const ROWS = [
  {
    id: "sessions",
    title: "Sessions",
    sub: "times, votes, reminders, changes",
    email: "each",
    dm: true,
  },
  {
    id: "session_feedback",
    title: "One star, one wish",
    sub: "the quick ask after a session (D232)",
    inApp: "On Home",
    email: "off",
    dm: false,
    indent: true,
  },
  {
    id: "recaps",
    title: "Session recaps",
    sub: "after each session is summarised",
    email: "each",
    dm: false,
  },
  {
    id: "discussions",
    title: "Discussions",
    sub: "new threads, replies to you, and questions for you",
    email: "off",
    dm: true,
  },
  {
    id: "wiki",
    title: "Wiki",
    sub: "suggestions, and pages you follow",
    email: "off",
    dm: false,
  },
  {
    id: "gm_tasks",
    title: "GM tasks",
    sub: "transcripts to review, joins to approve, and Table rules & safety",
    email: "each",
    dm: true,
  },
  {
    id: "calendar_invites",
    title: "Calendar invites",
    sub: "a calendar file that updates itself when a session moves",
    inApp: false,
    email: "each",
    dm: null,
  },
];

const withoutCalendar = ROWS.filter((row) => row.id !== "calendar_invites");

export default {
  title: "NotifyGrid",
  blurb: "A row per kind of news, a column per way of hearing about it (D48).",
  states: [
    {
      name: "Everything available",
      note: "Mail is set up on this instance and Discord is linked.",
      render: () => <NotifyGrid email dm rows={ROWS} />,
    },
    {
      name: "Discord not linked",
      note: "No DM column, rather than a column of switches that do nothing.",
      render: () => <NotifyGrid email rows={ROWS} />,
    },
    {
      name: "No mail on this instance",
      note: "No email column at all — and no calendar-invites row, which is email's alone.",
      render: () => <NotifyGrid dm rows={withoutCalendar} />,
    },
    {
      name: "Narrow",
      note: "Under 32rem each kind is a row with its controls beneath, and the bell is said once above.",
      render: () => (
        <div style={{ maxWidth: "26rem" }}>
          <NotifyGrid email dm rows={ROWS} />
        </div>
      ),
    },
  ],
};
