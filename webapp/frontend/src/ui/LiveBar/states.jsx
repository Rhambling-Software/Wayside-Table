import { LiveBar } from "./index.jsx";
import { AppShell } from "../AppShell/index.jsx";

const BACK = { label: "Back to the table", href: "#" };

const desk = (props) => (
  <div style={{ overflowX: "auto" }}>
    <AppShell style={{ width: "100%", minWidth: 720 }}>
      <LiveBar {...props} />
    </AppShell>
  </div>
);

const phone = (props) => (
  <AppShell style={{ width: 390 }}>
    <LiveBar {...props} />
  </AppShell>
);

export default {
  title: "LiveBar",
  blurb:
    "Three states, not one: whether a session is in progress and whether the bot is recording are independent facts, and a bar that conflates them tells five people their evening is being captured when it is not.",
  states: [
    {
      name: "Recording",
      note: "The clock is the proof: a bar that claims to be recording has to show something moving.",
      width: "full",
      render: () =>
        desk({
          state: "recording",
          session: "Session 14",
          since: "1:42:17",
          meta: "In progress since 8:04 PM CDT",
          action: BACK,
        }),
    },
    {
      name: "In progress, nothing being recorded",
      note: "Deliberately not the live colour. A red bar that means “fine” teaches people to read red as “fine”.",
      width: "full",
      render: () =>
        desk({
          state: "playing",
          session: "Session 14",
          meta: "In progress since 8:04 PM — start the bot from the table",
          action: BACK,
        }),
    },
    {
      name: "The recording has gone quiet",
      note: "IS-001's honesty rule: say when the reading is from, not only what it said.",
      width: "full",
      render: () =>
        desk({
          state: "stale",
          session: "Session 14",
          meta: "Last heard from the bot 4 minutes ago, at 1:42:17",
          action: BACK,
        }),
    },
    {
      name: "This device is recording, from another page",
      note: "The recorder belongs to the device (#1726), so the bar says so on every page and leads back to it.",
      width: "full",
      render: () =>
        desk({
          state: "mic",
          session: "Session 14",
          since: "1:42:17",
          action: { label: "Back to the recording", href: "#", icon: "record" },
        }),
    },
    {
      name: "The recording on this device needs somebody",
      note: "Five ways it can, each in its own words.",
      width: "full",
      render: () => (
        <>
          {["mic-failing", "mic-muted", "mic-sending", "mic-unsent", "mic-stopped"].map((state) => (
            <LiveBar
              key={state}
              state={state}
              session="Session 14"
              action={{ label: "Open the recording", href: "#", icon: "record" }}
            />
          ))}
        </>
      ),
    },
    {
      name: "Recording, on a phone",
      note: "One row of chrome, so the meta line goes. The state does not: it is in the bold line, with the clock.",
      width: "phone",
      render: () =>
        phone({
          state: "recording",
          session: "Session 14",
          since: "1:42:17",
          meta: "In progress since 8:04 PM CDT",
          action: { label: "Table", href: "#" },
        }),
    },
    {
      name: "Not being recorded, on a phone",
      note: "Cover the colour with your thumb and the two are still different.",
      width: "phone",
      render: () =>
        phone({
          state: "playing",
          session: "Session 14",
          meta: "In progress since 8:04 PM",
          action: { label: "Table", href: "#" },
        }),
    },
  ],
};
