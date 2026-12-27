/**
 * Every editor that guarded an unsaved edit before D22's dialog still does,
 * and says what it is guarding.
 *
 * The dialog (`ui/LeavePrompt`) and the hook's behaviour are tested where they
 * live. What this pins is the other half of replacing a hook every editor
 * uses: the list of callers. A page that quietly stopped calling the guard —
 * or a new one that started without naming its edit — changes this list, and
 * a person has to look at it.
 *
 * `useUnsavedChangesWarning` on its own is the `beforeunload` half only
 * (`SH-035`). Two callers use just that, on purpose: the shelf saves itself
 * within a second or two, and the prep-notes editor's parents ask their own
 * question before switching sessions.
 */

const sources = import.meta.glob(["../**/*.jsx", "../**/*.js", "!../**/*.test.*"], {
  query: "?raw",
  import: "default",
  eager: true,
});

const calls = (pattern) =>
  Object.entries(sources)
    .flatMap(([file, text]) =>
      [...text.matchAll(pattern)].map((m) => `${file.replace(/^\.\.\//, "")}: ${m[1].replace(/\s+/g, " ").trim()}`),
    )
    .sort();

describe("the leave guard's callers", () => {
  it("are the editors that had it, each naming what it guards", () => {
    expect(calls(/useLeaveGuard\(([^;{]*?)\);/g)).toEqual([
      // One guard for a page of several boxes (#1820): a discussion's posts and
      // its reply, and Admin's content notices.
      "./UnsavedParts.jsx: unsaved.length > 0, unsaved.length === 1 ? unsaved[0] : undefined",
      // Settings → Calendar (#126): the editor reports whether it holds a change.
      "pages/CampaignSettingsCalendar.jsx: dirty, SECTION.label",
      "pages/CampaignSettingsDiscord.jsx: dirty, SECTION.label",
      "pages/CampaignSettingsGeneral.jsx: dirty, SECTION.label",
      "pages/CampaignSettingsRecording.jsx: dirty, SECTION.label",
      "pages/CampaignSettingsRecording.jsx: dirty, SECTION.label",
      // Settings → Wiki's three parts, each saved on its own (lane 8 PR P3).
      "pages/CampaignSettingsWiki.jsx: Object.values(dirty).some(Boolean), SECTION.label",
      'pages/CampaignStoryline.jsx: dirty, "the story"',
      'pages/Members.jsx: dirty, editing?.characterId ? "this character" : "the new character"',
      'pages/Notifications.jsx: dirty, "your notifications"',
      'pages/Profile.jsx: dirty, "your profile"',
      'pages/SessionForm.jsx: dirty, editing ? "this session" : "the new session"',
      // Admin's forms (#1820). Content notices reports to UnsavedParts above.
      'pages/admin/AdminAbout.jsx: dirty, "About this server"',
      'pages/admin/AdminAi.jsx: dirty, "AI models"',
      'pages/admin/AdminBackup.jsx: dirty, "Backup"',
      'pages/admin/AdminDiscord.jsx: botUrl !== savedUrl, "Discord"',
      'pages/admin/AdminEmail.jsx: dirty, "Email"',
      'pages/admin/AdminImport.jsx: typed !== String(limit.mb), "the largest import"',
      'pages/admin/AdminPlans.jsx: dirty, "Plans & entitlements"',
      'pages/admin/AdminRecording.jsx: dirty, "Recording & retention"',
      // Shared with ADMIN-11's instance-scope page (lane 9 page 4d): both
      // scopes' sections are named "Content packs" (`settingsSections.js`'s
      // and `adminSections.js`'s), so the guard's own text is the literal
      // rather than either page's `SECTION.label`.
      'pages/contentPacksShared.jsx: hasSource && !load.busy, "Content packs"',
      'pages/discussions/NewThread.jsx: dirty, "your thread"',
      // The prep sheet saves itself (D40): it asks only when a save failed or
      // met another window, the drawing's "the one time it asks first".
      'pages/prep/useSheet.js: state.save === "failed" || state.save === "conflict", "this sheet"',
      // The GM's Review tab (D22): the summary, the transcript, and a
      // rewording of an event still being typed — one guard for the page,
      // because the router consults only one.
      "pages/session/ReviewView.jsx: unsaved.length > 0, unsaved.length === 1 ? unsaved[0] : undefined",
      // A character's sheet saves itself too (lane 11 PR 10, D40): the same one time it asks.
      'pages/sheet/useSheetEditor.js: state.save === "failed" || state.save === "conflict", "this sheet"',
      // The AI draft of a wiki page, while its text is being changed (#1724).
      'pages/wiki/Draft.jsx: dirty && draft?.status === "ready" && !gone, "the draft"',
      // The wiki's editor (lane 8 PR P3), naming the page being edited.
      'pages/wiki/Editor.jsx: dirty, entry ? displayTitle(entry) : "this page"',
    ]);
  });

  it("go through the kit's hook, and nothing uses the prompt directly any more", () => {
    // The old session page did, until lane 4 deleted it (7b).
    expect(calls(/useUnsavedChangesPrompt\(([^;{]*?)\);/g)).toEqual([
      // The kit's own hook, which every caller above goes through.
      "ui/useLeaveGuard.js: Boolean(dirty), what",
    ]);
  });

  it("leave the unload-only editor as it was", () => {
    expect(calls(/useUnsavedChangesWarning\(([^;{]*?)\);/g)).toEqual([
      // The prompt hook's own `beforeunload` half.
      "./useUnsavedChangesWarning.jsx: isDirty",
      // The old prep notes editor went with the old Prep page (lane 6, 4c):
      // the prep sheet saves itself and guards through useLeaveGuard.
      // The shelf's notes, which moved into Table mode with the board (lane 5).
      "pages/table/TonightNotes.jsx: value !== stored",
    ]);
  });
});
