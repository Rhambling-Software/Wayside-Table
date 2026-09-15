# Feature ledger: instructions for every sweep agent (#657)

## The goal

Quest Board is about to be redesigned, and every screen will be mocked up before anything is
built. The owner's worry is that **something gets dropped or forgotten**. Your job is to list
**every single thing a person can see or do** in your assigned area, and place each one on a
surface in the target skeleton (`surfaces.json`, next to this file; the first sweeps used an earlier `SKELETON.md`).

This is **not** a check that features work. Don't fix, test or judge code. Only list.

## Rules

- **Read the code; don't skim titles.** Open every file in your scope and read it in full.
  Follow imported components into their files when they are UI.
- **Exhaustive over tidy. When in doubt, include it.** A duplicate row costs nothing; a missing
  one is the failure this exercise exists to prevent.
- **One row per distinct capability or piece of information shown.** Examples:
  - "RSVP Yes/Maybe/No"
  - "See every member's RSVP answer"
  - "Session time shown in the viewer's own time zone as a second line"
  - "GM: remove a time slot (confirm)"

  Don't split rows by styling; do split them by what a person gets.
- **Include the things a mockup must show,** as rows or in the States column:
  - every dialog, confirmation, typed-name confirm, menu, drawer, sheet, popover, tooltip that
    carries information, banner and toast
  - empty, loading, error, busy/progress, stale/offline and blocked states
  - lifecycle-specific variants (e.g. a session proposed / confirmed / in progress / completed /
    cancelled)
  - role variants (player / GM / owner / admin / signed out)
  - phone-only or desktop-only differences
  - keyboard shortcuts
- **Settings, toggles and preferences count,** and so does every field on a form.
- **Say who:**
  - `public`: not signed in
  - `user`: any signed-in user
  - `member`: any campaign member
  - `player`
  - `GM`
  - `owner`: campaign owner
  - `admin`: instance admin
  - `char-owner`: the player who owns a character
- **Cite where it is today:** `path:line` for code, `#n` for an issue.
- **Placement:** give the single best primary surface ID from `surfaces.json`, plus any secondary
  IDs after a `+`. If nothing fits, the Surface column is `NO FIT → <suggested surface name>` and
  a note explains why.

## Output format

Write your ledger to the file path given in your prompt, as Markdown:

```
# Ledger <PREFIX>: <area name>

Scope read: <every file you read, with line counts>

| Ref | Feature: what a person sees or does | Who | Today | States & variants | Surface |
|---|---|---|---|---|---|
| <PREFIX>-001 | ... | GM | `webapp/frontend/src/pages/X.jsx:123` | empty: "..."; error inline with retry | CAMP-2 + SESS-2 |
```

Then these sections:
- **`## Surfaces found`:** every page, panel, dialog, drawer or banner you encountered, as a
  bullet list with `path:line`. This catches containers your rows might not name.
- **`## NO FIT`:** every row you couldn't place, repeated with your reasoning.
- **`## Notes for the designer`:** at most 15 bullets. Surprising behaviours, hidden entry points,
  things easy to lose in a redesign (e.g. "this control is the only way to X").

Number rows sequentially. Keep quoted UI copy short, but exact where a label matters.

Your **final message** back must be short:
- the file path
- the row count
- the NO FIT rows (ref and one line each)
- any surface you believe the skeleton is missing

Do not paste the ledger into the message.
