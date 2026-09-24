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
      "pages/CampaignSettingsDiscord.jsx: dirty, SECTION.label",
      "pages/CampaignSettingsGeneral.jsx: dirty, SECTION.label",
      "pages/CampaignSettingsPacks.jsx: hasSource && !load.busy, SECTION.label",
      "pages/CampaignSettingsRecording.jsx: dirty, SECTION.label",
      "pages/CampaignSettingsRecording.jsx: dirty, SECTION.label",
      'pages/CampaignStoryline.jsx: dirty, "the story"',
      'pages/Members.jsx: dirty, editing?.characterId ? "this character" : "the new character"',
      'pages/Notifications.jsx: dirty, "your notifications"',
      'pages/Profile.jsx: dirty, "your profile"',
      'pages/SessionForm.jsx: dirty, editing ? "this session" : "the new session"',
      // The GM's Review tab (D22): the summary, the transcript, and what the
      // old events section below it still holds — one guard for the page,
      // because the router consults only one.
      "pages/session/ReviewView.jsx: unsaved.length > 0, unsaved.length === 1 ? unsaved[0] : undefined",
    ]);
  });

  it("include the one page that uses the prompt directly, naming what is unsaved", () => {
    expect(calls(/useUnsavedChangesPrompt\(([^;{]*?)\);/g)).toEqual([
      // Its own component there (`LegacyLeaveGuard`), left out when the page
      // is drawn inside the Review tab, whose guard it hands its work to.
      "pages/SessionDetail.jsx: unsaved.length > 0, unsaved.length === 1 ? unsaved[0] : undefined",
      // The kit's own hook, which every caller above goes through.
      "ui/useLeaveGuard.js: Boolean(dirty), what",
    ]);
  });

  it("leave the two unload-only editors as they were", () => {
    expect(calls(/useUnsavedChangesWarning\(([^;{]*?)\);/g)).toEqual([
      // The prompt hook's own `beforeunload` half.
      "./useUnsavedChangesWarning.jsx: isDirty",
      "components/BeatNotesEditor.jsx: isDirty",
      "pages/SessionShelf.jsx: value !== stored",
    ]);
  });
});
