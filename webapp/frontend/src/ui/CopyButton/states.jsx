import { CopyButton } from "./index.jsx";

const LINK = "https://example.org/join/7qK2vR";

export default {
  title: "CopyButton",
  blurb: "Copies its text and says “Copied” beside itself for two seconds. The button stays, so focus does too.",
  states: [
    { name: "A button", render: () => <CopyButton text={LINK}>Copy link</CopyButton> },
    { name: "A text link", note: "inside a line of results", render: () => <CopyButton text={LINK} linkish /> },
  ],
};
