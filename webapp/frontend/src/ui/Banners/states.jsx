import { Banners } from "./index.jsx";
import { AppShell } from "../AppShell/index.jsx";
import { Button } from "../Button/index.jsx";

const noGm = {
  id: "noGm",
  kind: "warn",
  name: "nobody is GM",
  title: "This campaign has no GM",
  desc: (
    <>
      Nobody can schedule sessions, run prep or start a recording until someone is.{" "}
      <b>You own it, so you can make the change.</b>
    </>
  ),
  actions: (
    <Button size="sm" variant="primary">
      Make someone GM
    </Button>
  ),
};

const noGmPlayer = {
  ...noGm,
  desc: (
    <>
      Nobody can schedule sessions, run prep or start a recording until someone is.{" "}
      <b>Dana owns this campaign and can make someone GM.</b>
    </>
  ),
  actions: undefined,
};

const discord = {
  id: "discord",
  kind: "warn",
  name: "Discord is not receiving notices",
  title: "Discord is not receiving this campaign’s notices",
  desc: "The channel was not found. Last tried 14 minutes ago. Reminders and recaps are not arriving — everything else is working.",
  actions: <Button size="sm">Fix the channel</Button>,
};

const offer = {
  id: "offer",
  kind: "gm",
  icon: "owner",
  name: "an ownership offer for you",
  title: "Dana has offered you this campaign",
  desc: "Owning it means you can archive, delete and transfer it. It does not make you a GM, and it does not change who runs the table. The offer expires on 23 September.",
  actions: (
    <>
      <Button size="sm" variant="primary">
        Accept
      </Button>
      <Button size="sm">Decline</Button>
    </>
  ),
};

const archived = {
  id: "archived",
  kind: "quiet",
  icon: "lock",
  /* The kit puts this first of all — the page is read-only and you need to know
     why — although it is drawn quietly. `rank` is how a condition outranks its
     own kind. */
  rank: 0,
  name: "this campaign is archived",
  title: "This campaign is archived",
  desc: "It is hidden from your active list and reminders have stopped. Everything in it is kept and still readable. Archived on 2 August by Dana.",
  actions: <Button size="sm">Restore campaign</Button>,
};

const offerPending = {
  id: "offerPending",
  kind: "quiet",
  icon: "owner",
  name: "your ownership offer to Priya",
  title: "You have offered this campaign to Priya",
  desc: "Waiting for her to accept. The offer expires on 23 September.",
  actions: <Button size="sm">Cancel offer</Button>,
};

const frame = (items, width) => (
  <div style={{ overflowX: width ? undefined : "auto" }}>
    <AppShell style={{ width: width ?? "100%", minWidth: width ? undefined : 720 }}>
      <Banners items={items} />
      <div style={{ height: "var(--sp-4)" }} />
    </AppShell>
  </div>
);

export default {
  title: "Banners",
  blurb:
    "Five conditions can apply to one campaign at once. One is shown, worst first, and the rest fold behind a line that names them — five stacked banners is a wall between a person and their campaign.",
  states: [
    {
      name: "One condition: just the banner",
      note: "Nothing to fold, so there is no fold.",
      width: "full",
      render: () => frame([noGm]),
    },
    {
      name: "A player sees the same thing",
      note: "Shown to everyone: someone whose campaign has quietly stopped working is owed the reason, and told whose job it is.",
      width: "full",
      render: () => frame([noGmPlayer]),
    },
    {
      name: "Four at once",
      note: "One banner, then a line naming the rest. Press it and they all open.",
      width: "full",
      render: () => frame([noGm, discord, offer, offerPending]),
    },
    {
      name: "…with an archived campaign among them",
      note: "`rank` puts it first even though it is a quiet banner: the page is read-only and that is the sentence you need.",
      width: "full",
      render: () => frame([archived, noGm, discord, offerPending]),
    },
    {
      name: "On a phone",
      note: "The fold matters most here: four banners is the whole screen.",
      width: "phone",
      render: () => frame([noGm, discord, offer], 390),
    },
  ],
};
