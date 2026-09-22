import { Banner } from "./index.jsx";
import { Button } from "../Button/index.jsx";

export default {
  title: "Banner",
  blurb: "One thing to know, and what to do about it. Four kinds, each with its own words; never the colour alone.",
  states: [
    {
      name: "Quiet: a fact, or something done with an undo (D12, tier one)",
      render: () => (
        <div className="stack-2">
          <Banner title="Unpinned Pike" actions={<Button size="sm">Undo</Button>}>
            He stays on Sessions 11 to 14 and will not be carried further.
          </Banner>
          <Banner title="600 credits added">You have 812 now — about 13½ hours of recording.</Banner>
        </div>
      ),
    },
    {
      name: "Warn: something needs doing, or did not work",
      render: () => (
        <div className="stack-2">
          <Banner kind="warn" title="Your campaigns could not be loaded" actions={<Button size="sm">Try again</Button>}>
            Nothing has changed in them.
          </Banner>
          <Banner
            kind="warn"
            title="Saved against version 1 of the Pathfinder 2e sheet"
            actions={
              <>
                <Button size="sm" variant="primary">
                  Update to version 2
                </Button>
                <Button size="sm" variant="ghost">
                  What changes
                </Button>
              </>
            }
          >
            Nothing is lost: the sheet reads as it is until you update it.
          </Banner>
        </div>
      ),
    },
    {
      name: "Live: being played, or recording",
      render: () => (
        <Banner kind="live" title="Session 14 is being played" actions={<Button size="sm" variant="primary">Join the table</Button>}>
          Started 8:04 PM · recording
        </Banner>
      ),
    },
    {
      name: "GM: the GM's alone",
      render: () => (
        <Banner kind="gm" title="Only you can see this">
          Players see the page without this section.
        </Banner>
      ),
    },
    {
      name: "On a phone, the buttons drop beneath the text",
      width: "phone",
      render: () => (
        <Banner
          kind="warn"
          title="This sheet changed in another window at 08:40"
          actions={
            <>
              <Button size="sm">Keep mine</Button>
              <Button size="sm" variant="ghost">
                Use the other window’s
              </Button>
            </>
          }
        >
          Your edits since then are still here, and not saved.
        </Banner>
      ),
    },
  ],
};
