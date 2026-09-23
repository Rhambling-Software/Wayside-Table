import { useContext } from "react";
import { LeavePrompt } from "./index.jsx";
import { LeavePromptContext } from "../../hooks/useUnsavedChangesWarning.jsx";
import { Button } from "../Button/index.jsx";

/** What a guard does when it catches a navigation: ask, by name. */
function Asker({ what, id }) {
  const host = useContext(LeavePromptContext);
  return (
    <Button onClick={() => host.ask({ key: id, what, stay: () => {}, leave: () => {} })}>
      Try to leave {what ?? "a page"}…
    </Button>
  );
}

export default {
  title: "LeavePrompt",
  blurb:
    "D22: an unsaved edit asks before an in-app navigation takes it away. Stay takes focus; the browser draws its own prompt for a tab close (SH-035).",
  states: [
    {
      name: "Naming the section",
      render: () => (
        <LeavePrompt>
          <Asker id="design-general" what="General" />
        </LeavePrompt>
      ),
    },
    {
      name: "With nothing to name",
      note: "A caller that passes no name still gets a whole sentence.",
      render: () => (
        <LeavePrompt>
          <Asker id="design-page" />
        </LeavePrompt>
      ),
    },
  ],
};
