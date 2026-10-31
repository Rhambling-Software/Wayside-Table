/**
 * The frame every Admin section opens in (D21, lane 9 page 4a) — the same
 * shape as `CampaignSettings.jsx`'s `SettingsSection`, and for the same
 * reasons: each section is a page with its own address (Back works, D22's
 * unsaved-changes prompt fires on a pathname change), the Contents highlights
 * "Admin" as the way out on a desktop, and a phone — with no Contents on
 * screen — carries a "‹ Admin" bar of its own. `Admin.css`'s container query
 * is what makes that bar a phone's, not a prop.
 *
 * **IS-377.** A non-administrator who reaches any `/admin/*` address gets the
 * Stop instead of the section, in the game's voice (D65/D66) — the server
 * already 403s every admin route, so this is the client saying why rather
 * than bouncing them to the dashboard without a word, which is what the
 * legacy page did.
 */

import { Link } from "react-router";
import { Doc, Icon, Stop } from "../../ui/index.js";
import { useAuth } from "../../hooks/useAuth.jsx";
import "./Admin.css";

function Strayed() {
  const { user } = useAuth();
  const name = user?.effective_display_name ?? user?.display_name ?? "you";
  return (
    <Stop
      label="Admin"
      voice="You have strayed from the path"
      plain={`Admin is for the people who run this server: its accounts, its storage and its AI. ${name}, you play here; nothing in it is yours to change.`}
      actions={
        <Link className="btn btn--primary" to="/dashboard">
          Back to Home
        </Link>
      }
    />
  );
}

/**
 * `index` skips the "‹ Admin" back bar (there is nowhere shorter to go back
 * to) and reads the "This instance" eyebrow the drawing gives the index alone
 * rather than "Admin · <section>".
 *
 * A page below a section (a pack's browse, #1241) passes its own `title` and a
 * `back` link to the section; the eyebrow stays "Admin · <section>".
 */
export function AdminDoc({ section, lead, index = false, title, back, children }) {
  const { user } = useAuth();

  // Unknown yet (`user` still loading) draws nothing rather than flashing the
  // Stop before the answer is in — `AuthGuard` above this route has already
  // established somebody is signed in, so this is purely "and are they an
  // administrator".
  if (!user) return null;
  if (!user.is_admin) return <Strayed />;

  return (
    <Doc
      className="qb qb-adm"
      before={
        !index && (
          <div className="leafbar">
            <Link className="btn btn--ghost btn--sm leafbar__back" to={back?.to ?? "/admin"}>
              <Icon name="back" /> {back?.label ?? "Admin"}
            </Link>
          </div>
        )
      }
      label={index ? "This instance" : `Admin · ${section}`}
      title={index ? "Admin" : (title ?? section)}
      lead={lead}
    >
      {children}
    </Doc>
  );
}
