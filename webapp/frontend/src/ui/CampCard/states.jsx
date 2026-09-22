import { CampCard, CampGrid } from "./index.jsx";
import { Button } from "../Button/index.jsx";
import { Chip } from "../Chip/index.jsx";

export default {
  title: "CampCard",
  blurb: "A campaign on Home: what is happening this week, what happened last time.",
  states: [
    {
      name: "A campaign you run",
      render: () => (
        <CampGrid>
          <CampCard
            name="The Amberwake Accord"
            meta={
              <>
                Pathfinder 2e <Chip icon="rules">Rules linked</Chip> · 5 members · you run it
              </>
            }
            week={[
              [
                "This week",
                <>
                  Session 14 · Mon 22 Sep, 8:00 PM CDT ·{" "}
                  <a href="/sessions/14">in 4 days, 22 hours</a>
                </>,
              ],
              ["Last time", "Session 13, “The Gate at Amberwake”"],
            ]}
            last="The party reached the Amberwake gate before dusk."
            actions={
              <>
                <Button size="sm" href="/campaigns/1">
                  Open
                </Button>
                <Button size="sm" variant="ghost" href="/sessions/13">
                  Read the last recap
                </Button>
              </>
            }
          />
        </CampGrid>
      ),
    },
    {
      name: "Being played now",
      render: () => (
        <CampCard
          name="The Amberwake Accord"
          meta="Pathfinder 2e · 5 members · you run it"
          week={[
            [
              "This week",
              <>
                Session 14 · <b>being played now</b> · <a href="/sessions/14/table">Join the table</a>
              </>,
            ],
          ]}
          actions={
            <Button size="sm" href="/campaigns/1">
              Open
            </Button>
          }
        />
      ),
    },
    {
      name: "Fresh",
      note: "No session yet: the two things a new campaign needs next.",
      render: () => (
        <CampCard
          name="Tidewater Nights"
          chips={<Chip>New</Chip>}
          meta="Mothership · 1 member · you run it"
          week={[["This week", "Nothing scheduled yet"]]}
          actions={
            <>
              <Button size="sm" variant="primary" href="/campaigns/2">
                Schedule the first session
              </Button>
              <Button size="sm" variant="ghost" href="/campaigns/2">
                Invite players
              </Button>
            </>
          }
        />
      ),
    },
    {
      name: "Archived",
      note: "Dimmed and labelled — never the dimming alone.",
      render: () => (
        <CampCard
          dim
          name="Summer one-shot"
          chips={<Chip>Archived</Chip>}
          meta="Pathfinder 2e · 4 members · you ran it"
          actions={
            <>
              <Button size="sm" href="/campaigns/3">
                Open
              </Button>
              <Button size="sm" variant="ghost">
                Un-archive
              </Button>
            </>
          }
        />
      ),
    },
  ],
};
