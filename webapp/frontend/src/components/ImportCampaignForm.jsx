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
 *
 * Under the success state, when the import says so (`sheets_left_out`,
 * #991, IS-469): the sheets that did not come, each page with the rules it
 * needs. A sheet is only ever put under the rules it was made under, and an
 * import brings no rules with it, so a sheet whose rules this server lacks
 * stays behind; its page came, with the block it printed. A one-off flow, so
 * it says what to do about it (D20 exempts a flow like this one).
 */

import { Banner, Field, List, ListRow } from "../ui/index.js";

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

/**
 * Why the file was not imported (IS-487). The server refuses a file in words written
 * for the person importing it: one over the import limit (a 413, #991 part 2)
 * and one it cannot read (a 422). Those are shown as they came. A 413 with no
 * words is a proxy in front of Quest Board refusing the upload before the
 * server saw it. Anything else is ours, and says so.
 */
export function ImportFailedBanner({ error }) {
  const said = typeof error?.body?.detail === "string" ? error.body.detail : null;
  let why = "Something went wrong on our side. Nothing was saved — try again.";
  if (error?.status === 413) {
    why = said ?? "The file is larger than this server accepts. Nothing was imported.";
  } else if ([422, 408, 429, 503].includes(error?.status) && said) {
    // The server's own sentence: too large, unreadable, the server busy
    // (503), this user already importing (429), or the upload stalled (408).
    // #991 part 2 added the last three.
    why = said;
  }
  return (
    <Banner kind="warn" title="The file was not imported">
      {why}
    </Banner>
  );
}

export function ImportedBanner({ imported, actions }) {
  const leftOut = imported.sheets_left_out ?? [];
  return (
    <>
      <Banner kind="quiet" title={`Imported “${imported.name}”`} actions={actions}>
        {imported.unlinked_member_count === 1
          ? "1 member is waiting to be claimed. They are asked to link up when they next sign in."
          : `${imported.unlinked_member_count ?? 0} members are waiting to be claimed. Each is asked to link up when they next sign in.`}
      </Banner>
      {leftOut.length > 0 && (
        <>
          <Banner
            kind="warn"
            title={
              leftOut.length === 1
                ? "1 sheet did not come over"
                : `${leftOut.length} sheets did not come over`
            }
          >
            {leftOut.length === 1
              ? "Its page came over, with the stat block it printed. The sheet needs rules this server does not have. Once an administrator has loaded them as a content pack, import the file again and the sheet comes with it."
              : "Their pages came over, each with the stat block it printed. The sheets need rules this server does not have. Once an administrator has loaded them as a content pack, import the file again and the sheets come with it."}
          </Banner>
          <List aria-label="Sheets that did not come over">
            {leftOut.map((sheet, i) => (
              <ListRow key={`${i}-${sheet.page}`} title={sheet.page} sub={`Needs ${sheet.rules}`} />
            ))}
          </List>
        </>
      )}
    </>
  );
}
