import { InlineError } from "./index.jsx";
import { Field } from "../Field/index.jsx";
import { Button } from "../Button/index.jsx";

export default {
  title: "InlineError",
  blurb: "The one line beside a control that failed, and what to do about it. Read out when it appears.",
  states: [
    {
      name: "Said, with nothing to do about it",
      render: () => <InlineError>The model did not answer, so these are still the ideas you had.</InlineError>,
    },
    {
      name: "With a retry",
      render: () => <InlineError onRetry={() => {}}>Couldn&rsquo;t fetch title ideas.</InlineError>,
    },
    {
      name: "The retry named for what it does",
      render: () => (
        <InlineError onRetry={() => {}} retryLabel="Ask again">
          The summary came back empty.
        </InlineError>
      ),
    },
    {
      name: "Beside the control that failed",
      render: () => (
        <div className="stack-2">
          <div className="row-wrap">
            <Button>Send to Discord</Button>
          </div>
          <InlineError onRetry={() => {}}>Discord refused it: the channel is gone.</InlineError>
        </div>
      ),
    },
    {
      name: "Under a field",
      note: "A field's own error is Field's; this is for what happened after it was sent.",
      render: () => (
        <div className="stack-2">
          <Field label="Whisper endpoint" defaultValue="http://10.3.0.28:9000" />
          <InlineError onRetry={() => {}}>Nothing answered at that address.</InlineError>
        </div>
      ),
    },
    {
      name: "On a phone",
      width: "phone",
      render: () => (
        <InlineError onRetry={() => {}}>
          The vote did not save: you are two versions behind this campaign.
        </InlineError>
      ),
    },
  ],
};
