import { Target } from "./index.jsx";
import { Button } from "../Button/index.jsx";

export default {
  title: "Target",
  blurb: "A target is rendered only when it can work (D36): absent, not greyed.",
  states: [
    {
      name: "A campaign with Discord linked, and one without",
      render: () => (
        <div className="stack-2">
          <div className="row-wrap">
            <span className="muted">The Amberwake Accord, Discord linked:</span>
            <Button size="sm">Show it</Button>
            <Target can>
              <Button size="sm" variant="ghost">
                Post to Discord
              </Button>
            </Target>
          </div>
          <div className="row-wrap">
            <span className="muted">Hollow &amp; Ash, no Discord:</span>
            <Button size="sm">Show it</Button>
            <Target can={false}>
              <Button size="sm" variant="ghost">
                Post to Discord
              </Button>
            </Target>
          </div>
        </div>
      ),
    },
  ],
};
