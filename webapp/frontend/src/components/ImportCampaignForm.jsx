/**
 * The Quest Board export import — the file picker and the imported banner,
 * shared by Home's New campaign → Import a file (`pages/NewCampaign.jsx`,
 * D46) and Admin's Import a campaign (ADMIN-9, lane 9 page 4b), which the
 * drawing draws as the same form saying the same things
 * (`lane7.html`'s `importDoc`).
 *
 * `ImportFields` is the two lines above the button — the "you become its GM"
 * sentence and the file picker itself — deliberately without the button:
 * Home's button is one of four shared across every way to start a campaign,
 * and Admin's page has no siblings to share a button with, so each caller
 * keeps its own `FormActions`. `ImportedBanner` is the success state; only
 * what it offers next differs (Home opens the campaign it is now a member
 * of; Admin, which is not itself a member, opens its Members instead, so an
 * administrator can start matching unlinked players, AD-130) — so `actions`
 * is the one thing left to the caller.
 */

import { Banner, Field } from "../ui/index.js";

export function ImportFields({ onFile }) {
  return (
    <>
      <p className="muted" style={{ marginTop: 0 }}>
        An import is a new campaign that you own. Its members arrive as names waiting to be claimed:
        each is asked to link up when they next sign in.
      </p>
      <Field
        label="The export file"
        type="file"
        accept=".zip"
        onChange={(e) => onFile(e.target.files?.[0] ?? null)}
      />
    </>
  );
}

export function ImportedBanner({ imported, actions }) {
  return (
    <Banner kind="quiet" title={`Imported “${imported.name}”`} actions={actions}>
      {imported.unlinked_member_count === 1
        ? "1 member is waiting to be claimed. They are asked to link up when they next sign in."
        : `${imported.unlinked_member_count ?? 0} members are waiting to be claimed. Each is asked to link up when they next sign in.`}
    </Banner>
  );
}
