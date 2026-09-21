# Redesign surfaces

The checklist for the redesign's mockup round (#657, #535): every page and surface anyone can
see in Quest Board, with every current and planned feature placed on one.

**Start with [the brief](../v4.5.0-brief.md)**, then [`CATALOGUE.md`](CATALOGUE.md), which opens with the
design decisions the owner accepted and then an index of all 107 surfaces.

## What is here

| Path | What it is |
|---|---|
| `CATALOGUE.md` | The catalogue. **Generated:** don't edit it by hand. |
| `ledgers/ledger-*.md` | The ten sweeps it was built from, one per area. Each has one table row per feature, the files the sweep read, the containers it found, and notes for the designer. |
| `sources/surfaces.json` | Every surface: ID, group, name, where it lives today. |
| `sources/groups.json` | The surface groups, in order. |
| `sources/overrides.json` | Placement decisions that replace what a sweep proposed, each with a note. |
| `sources/headers.md` | The summary at the top of each surface: who, devices, reached from, Design A status, states to mock, what it opens, what to watch for. |
| `sources/intro.md`, `sources/appendix.md` | The text before the index (including the owner's decisions) and the designer-notes appendix. |
| `sources/LEDGER-SPEC.md`, `sources/HEADER-SPEC.md` | The instructions the sweeps and summaries were written to. Reuse them for a new sweep. |
| `sources/build.ps1` | Rebuilds `CATALOGUE.md`. |

## Rebuilding

```sh
pwsh docs/design/redesign-surfaces/sources/build.ps1
```

Windows PowerShell 5.1 works too. **The build fails if any feature row does not land on a
known surface,** or if a surface has no summary, so nothing can drop out without someone
noticing.

## Adding a feature or a surface

Per the owner's rule, every new or planned feature that puts something on screen has a place in
the redesign.

- **A planned feature:** add a row to `ledgers/ledger-IS.md` (next free `IS-nnn`) with its issue
  number and surface ID, then rebuild.
- **A feature that shipped:** add it to the ledger for its area, then rebuild.
- **A new surface:**
  1. Add it to `sources/surfaces.json` in the right place.
  2. Add a `### ID` summary to `sources/headers.md`.
  3. Rebuild.
- **Moving a feature** without editing a sweep's ledger: add an entry to `sources/overrides.json`
  with a note saying why.

`SKELETON.md` is mentioned in the ledgers and specs: that was the first version of the surface
list, given to the sweeps. `sources/surfaces.json` replaced it and adds PUB-9, PUB-10, WIKI-18,
ADMIN-13, ADMIN-14 and DEV-1.
