import { Icon, ICON_NAMES } from "./index.jsx";

export default {
  title: "Icon",
  blurb: "The sixty-seven icons of the redesign, from the prototype's catalogue. Decorative unless given a label.",
  states: [
    {
      name: "Every icon, by name",
      render: () => (
        <ul className="design__icons">
          {ICON_NAMES.map((n) => (
            <li key={n}>
              <Icon name={n} size="lg" />
              <span>{n}</span>
            </li>
          ))}
        </ul>
      ),
    },
    {
      name: "In a line of text, at text size",
      render: () => (
        <p style={{ margin: 0 }}>
          Three things need you: a transcript <Icon name="recap" />, a vote <Icon name="vote" /> and a
          question <Icon name="discussions" />.
        </p>
      ),
    },
    {
      name: "With a label, when the icon is all there is",
      render: () => (
        <button type="button" className="btn btn--sm">
          <Icon name="bell" label="Notifications" />
        </button>
      ),
    },
    {
      name: "In the GM colour",
      render: () => (
        <span style={{ color: "var(--gm)" }}>
          <Icon name="gm-only" size="lg" /> <Icon name="gm" size="lg" /> <Icon name="lock" size="lg" />
        </span>
      ),
    },
  ],
};
