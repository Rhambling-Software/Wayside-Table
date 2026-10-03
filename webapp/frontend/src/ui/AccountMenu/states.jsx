import { useState } from "react";
import { AccountMenu } from "./index.jsx";

/* The panel hangs under its trigger, so a still needs room under it to hang
   in — the page it lands on gives it that, not the component. */
function Bed({ children }) {
  return <div style={{ minHeight: "24rem", display: "flex", justifyContent: "flex-end", alignItems: "flex-start" }}>{children}</div>;
}

/* The stills are open, which is the state worth looking at, and stay open
   (#1020): the panel closes on a press anywhere outside it and on Escape, and
   on this page "outside" is everything else, so pressing anything blanked
   every one of them. Open is the page's here, and shutting is a no-op. The
   theme is local state, so picking one does not repaint the reference page. */
function Demo({ theme: start = "auto", ...rest }) {
  const [theme, setTheme] = useState(start);
  return (
    <Bed>
      <AccountMenu open onOpen={() => {}} onClose={() => {}} theme={{ value: theme, onChange: setTheme }} onSignOut={() => {}} {...rest} />
    </Bed>
  );
}

const DANA = { name: "Dana Whitlock", pronouns: "she/her", initial: "D", gm: true };
const PRIYA = { name: "Priya Raghunathan", pronouns: "she/her", initial: "P", pc: 3 };

export default {
  title: "AccountMenu",
  blurb:
    "The identity disc in the app bar, and what it opens (SH-4): who you are, where you can go, the theme, and the way out. The name and pronouns are a person's — never their character's.",
  states: [
    {
      name: "The GM",
      note: "following the system, which is what a fresh account does",
      render: () => <Demo me={DANA} />,
    },
    {
      name: "A player, on dark",
      note: "Priya is she/her; Ossian Vale, whom she plays, is he/him and is not named here",
      render: () => <Demo me={PRIYA} theme="dark" />,
    },
    {
      name: "An instance that sells something",
      note: "Plan & billing, where the kit draws it",
      render: () => <Demo me={DANA} billing theme="light" />,
    },
    {
      name: "An instance admin",
      note: "Admin is a row like any other, not a mode you enter",
      render: () => (
        <Demo
          me={DANA}
          items={[
            { label: "Profile", icon: "members", href: "/profile" },
            { label: "Help", icon: "help", href: "/help" },
            { label: "Accessibility", icon: "view-as", href: "/accessibility" },
            { label: "Admin", icon: "settings", href: "/admin" },
          ]}
        />
      ),
    },
    {
      name: "Closed",
      note: "what sits in the app bar before anything is open",
      render: () => (
        <div className="row">
          <AccountMenu me={DANA} theme={{ value: "auto", onChange: () => {} }} onSignOut={() => {}} />
          <span className="faint">Dana, on every page</span>
        </div>
      ),
    },
  ],
};
