/**
 * The Wayside Table export import — the file picker and the imported banner,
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
 * Between the two, since #1054 (D281), the file is on the server and its
 * worker is reading it: `ImportUnderWay` is the line that says so (IS-492),
 * one sentence for a file that is waiting its turn and one for a file being
 * read. No percentage: the server does not know one. The state itself, and
 * finding an import again after leaving the page, is `useCampaignImport`.
 *
 * Under the success state, when the import says so (`sheets_left_out`,
 * #991, IS-469): the sheets that did not come, each page with the rules it
 * needs. A sheet is only ever put under the rules it was made under, and an
 * import brings no rules with it, so a sheet whose rules this server lacks
 * stays behind; its page came, with the block it printed. A one-off flow, so
 * it says what to do about it (D20 exempts a flow like this one).
 *
 * And the files that did not come (`files_left_out`, #991 part 2, IS-488): a
 * page's picture, a file on a page, or a map's picture, each with the page
 * or the map it belongs to and why. A file is left out when the export, or
 * this import, would otherwise be past a server's limit for imports; when it
 * is larger than a server takes for one file; when a picture has more pixels
 * than this server checks; and when the file holds more maps or attachments
 * than one import brings. The page or the map itself always came.
 *
 * And what became of the rules (`rule_links`, #1070, IS-491). A rule on the
 * shelf, a pinned rule, a rule in a prep sheet, a page made from a rule and,
 * since #1095, a row of a character sheet or stat block that came from a pack
 * each point at an entry of a content pack, and an import finds that entry
 * again on this server by the pack's name and the entry's. It says how many
 * it found and how many it did not, and why: this server has no such pack in
 * use, or the pack here has no entry of that name. Every rule came over
 * either way, with its own copy. Nothing is said when the file had no rules.
 */

import { Banner, Busy, Button, Field, List, ListRow } from "../ui/index.js";

export function ImportFields({ onFile }) {
  return (
    <>
      <p className="muted" style={{ marginTop: 0 }}>
        An import is a new campaign that you own. Its members arrive as names waiting to be claimed. Wayside Table asks each of them to link their account when they next sign in.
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
 * The file is on the server and the import is not over (IS-492, #1054):
 * `phase` is `waiting` while it waits for the server to get to it, and
 * `reading` while it is read. Leaving the page does not stop it, and that is
 * the one thing the person cannot see for themselves, so the line says it.
 *
 * `lost`: the server has stopped answering for the job and the form has
 * stopped asking (`useCampaignImport`). Then a warning in the form the app
 * gives every fetch that failed: what could not be done, that nothing is
 * lost, and "Try again" (`onRetry`).
 */
export function ImportUnderWay({ phase, lost = false, onRetry }) {
  if (lost) {
    // The server stopped answering when asked about the import, so the form
    // has stopped asking. It does not know how the import is doing, and says
    // only what it does know.
    return (
      <Banner
        kind="warn"
        title="Wayside Table couldn’t check the import"
        actions={
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        The server didn’t answer. The import carries on without this page.
      </Banner>
    );
  }
  return (
    <Busy>
      {phase === "waiting"
        ? "The file is in, and waiting to be read. You can leave this page: the import carries on."
        : "Reading the file. You can leave this page: the import carries on."}
    </Busy>
  );
}

/**
 * Why the file was not imported (IS-487). The server refuses a file in words written
 * for the person importing it: one over the import limit (a 413, #991 part 2)
 * and one it cannot read (a 422). Those are shown as they came. A 413 with no
 * words is a proxy in front of Wayside Table refusing the upload before the
 * server saw it. Anything else is ours, and says so.
 *
 * Since #1054 the worker reads the file, and what it refuses arrives as the
 * job's end rather than a response. `useCampaignImport` hands that over in
 * the same shape (`status`, `body.detail`), marked `fromJob`: every sentence
 * a job ends with was written for the person importing, whatever its status
 * (the server stopped while reading, the disk filled), so it is shown.
 */
export function ImportFailedBanner({ error }) {
  const said = typeof error?.body?.detail === "string" ? error.body.detail : null;
  let why = "Something went wrong on our side. Nothing was saved — try again.";
  if (error?.status === 413) {
    why = said ?? "The file is larger than this server accepts, so Wayside Table imported nothing.";
  } else if (([422, 408, 429, 503].includes(error?.status) || error?.fromJob) && said) {
    // The server's own sentence: too large, unreadable, the server busy
    // (503), this user already importing (429), or the upload stalled (408).
    // #991 part 2 added the last three.
    why = said;
  }
  return (
    <Banner kind="warn" title="Wayside Table didn’t import the file">
      {why}
    </Banner>
  );
}

function fileSize(bytes) {
  if (typeof bytes !== "number") return "";
  if (bytes < 1024 * 1024) return ` (${Math.max(1, Math.round(bytes / 1024)).toLocaleString("en")} KB)`;
  return ` (${(bytes / (1024 * 1024)).toLocaleString("en", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} MB)`;
}

const FILE_WHAT = {
  picture: "This page’s picture",
  attachment: "A file on this page",
  map: "This map’s picture",
};

const FILE_WHY = {
  export: "The export left it out, to stay within the import limit of the server that made it.",
  limit: "With it, this import would have gone over this server’s limit.",
  pixels: "It has more pixels than this server checks.",
  too_large: "It’s larger than a server takes for 1 file of its kind.",
  count: "The export file holds more of these than one import brings.",
};

/** What a row of `files_left_out` says under the page's or the map's name. */
export function fileLeftOutLine(file) {
  const what = FILE_WHAT[file.kind] ?? "A file";
  const why = FILE_WHY[file.reason] ?? "It was left out.";
  return `${what}${fileSize(file.size_bytes)}. ${why}`;
}

function FilesLeftOut({ files }) {
  if (files.length === 0) return null;
  const overALimit = files.some((file) => file.reason === "export" || file.reason === "limit");
  return (
    <>
      <Banner
        kind="warn"
        title={files.length === 1 ? "1 file didn’t come over" : `${files.length} files didn’t come over`}
      >
        {files.length === 1
          ? "Everything else came over: the page or map below is here, without the file."
          : "Everything else came over: each page or map below is here, without the file."}
        {overALimit && " An administrator can raise a server’s import limit in Admin, under Import a campaign."}
      </Banner>
      <List aria-label="Files that didn’t come over">
        {files.map((file, i) => (
          <ListRow key={`${i}-${file.kind}-${file.name}`} title={file.name} sub={fileLeftOutLine(file)} />
        ))}
      </List>
    </>
  );
}

function rules(n) {
  return n === 1 ? "1 rule" : `${n.toLocaleString("en")} rules`;
}

/**
 * What `rule_links` says, as a banner's kind, title and sentences; null when
 * the import had no rule to link (and for an older server, which sends none).
 */
export function ruleLinksNote(links) {
  const linked = links?.relinked ?? 0;
  const alone = links?.left_alone ?? 0;
  const otherVersion = links?.other_version ?? 0;
  const noPack = links?.no_pack ?? 0;
  const noEntry = links?.no_entry ?? 0;
  if (linked + alone === 0) return null;

  const differs =
    otherVersion === 0
      ? null
      : otherVersion === 1
        ? "1 linked rule found a pack that isn’t known to be the version this campaign used, so its entry may read differently."
        : `${otherVersion.toLocaleString("en")} linked rules found a pack that isn’t known to be the version this campaign used, so their entries may read differently.`;

  if (alone === 0) {
    return {
      kind: "quiet",
      title:
        linked === 1
          ? "1 rule is linked to its content pack again"
          : `${rules(linked)} are linked to their content packs again`,
      lines: [
        linked === 1
          ? "It opens its entry in the pack, as it did before."
          : "Each opens its entry in the pack, as it did before.",
        differs,
      ].filter(Boolean),
    };
  }
  return {
    kind: "warn",
    title:
      alone === 1
        ? "1 rule isn’t linked to a content pack"
        : `${rules(alone)} aren’t linked to a content pack`,
    lines: [
      alone === 1
        ? "It came over with its own copy of the rule, and reads as it did. It can’t open the pack’s entry."
        : "Each came over with its own copy of the rule, and reads as it did. They can’t open the pack’s entry.",
      noPack > 0 &&
        `This server doesn’t have the content pack for ${noPack === alone ? (alone === 1 ? "it" : "them") : rules(noPack)}. Once an administrator has loaded it, import the file again and Wayside Table links ${noPack === 1 ? "the rule" : "the rules"}.`,
      noEntry > 0 &&
        `The content pack here has no entry by the name of ${noEntry === alone ? (alone === 1 ? "this rule" : "these rules") : rules(noEntry)}.`,
      linked > 0 &&
        (linked === 1
          ? "1 other rule is linked to its content pack again."
          : `${linked.toLocaleString("en")} other rules are linked to their content packs again.`),
      differs,
    ].filter(Boolean),
  };
}

function RuleLinks({ links }) {
  const note = ruleLinksNote(links);
  if (note === null) return null;
  return (
    <Banner kind={note.kind} title={note.title}>
      {note.lines.join(" ")}
    </Banner>
  );
}

export function ImportedBanner({ imported, actions }) {
  const leftOut = imported.sheets_left_out ?? [];
  const filesLeftOut = imported.files_left_out ?? [];
  return (
    <>
      <Banner kind="quiet" title={`Imported “${imported.name}”`} actions={actions}>
        {imported.unlinked_member_count === 1
          ? "1 member is waiting to be claimed. Wayside Table asks them to link their account when they next sign in."
          : `${imported.unlinked_member_count ?? 0} members are waiting to be claimed. Wayside Table asks each of them to link their account when they next sign in.`}
      </Banner>
      {leftOut.length > 0 && (
        <>
          <Banner
            kind="warn"
            title={
              leftOut.length === 1
                ? "1 sheet didn’t come over"
                : `${leftOut.length} sheets didn’t come over`
            }
          >
            {leftOut.length === 1
              ? "Its page came over, with the stat block it printed. The sheet needs rules this server doesn’t have. Once an administrator has loaded them as a content pack, import the file again and the sheet comes with it."
              : "Their pages came over, each with the stat block it printed. The sheets need rules this server doesn’t have. Once an administrator has loaded them as a content pack, import the file again and the sheets come with it."}
          </Banner>
          <List aria-label="Sheets that didn’t come over">
            {leftOut.map((sheet, i) => (
              <ListRow key={`${i}-${sheet.page}`} title={sheet.page} sub={`Needs ${sheet.rules}`} />
            ))}
          </List>
        </>
      )}
      <FilesLeftOut files={filesLeftOut} />
      <RuleLinks links={imported.rule_links} />
    </>
  );
}
