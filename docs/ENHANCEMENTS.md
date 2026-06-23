# Quest Board Roadmap

**Open roadmap work is tracked in Forgejo, not in this file.**

As of 2026-06-22, all unfinished work lives in
[Forgejo milestones and issues](https://git.rhoving.com/rbrooks/Quest-Board/milestones).
Add, prioritize, and close work there. This document is now an index plus
design reference only — do not re-add open work items here.

- **Milestones:** https://git.rhoving.com/rbrooks/Quest-Board/milestones
- **Issues:** https://git.rhoving.com/rbrooks/Quest-Board/issues
- Completed history: `docs/ROADMAP-COMPLETED.md` and the Forgejo
  [releases](https://git.rhoving.com/rbrooks/Quest-Board/releases) (`v0.x`–`v3.x`).

---

## Current milestones

| Milestone | Priority | Issues |
|-----------|----------|--------|
| [v4.0.0 — FoundryVTT Phase 1: Foundation](https://git.rhoving.com/rbrooks/Quest-Board/issues?milestone=14) | P3 (next up) | [#4](https://git.rhoving.com/rbrooks/Quest-Board/issues/4) install/validate module · [#5](https://git.rhoving.com/rbrooks/Quest-Board/issues/5) connection settings · [#6](https://git.rhoving.com/rbrooks/Quest-Board/issues/6) health check · [#7](https://git.rhoving.com/rbrooks/Quest-Board/issues/7) adapter scaffolding + `actor_to_member` · [#8](https://git.rhoving.com/rbrooks/Quest-Board/issues/8) member-list sync |
| [v4.1.0 — FoundryVTT Phase 2: NPC Push](https://git.rhoving.com/rbrooks/Quest-Board/issues?milestone=15) | P3 | [#9](https://git.rhoving.com/rbrooks/Quest-Board/issues/9) `npc_to_actor` + Send to Foundry · [#10](https://git.rhoving.com/rbrooks/Quest-Board/issues/10) `generic` adapter |
| [v4.2.0 — Notification Controls](https://git.rhoving.com/rbrooks/Quest-Board/issues?milestone=16) | P4 | [#11](https://git.rhoving.com/rbrooks/Quest-Board/issues/11) Weekly Email Digest · [#12](https://git.rhoving.com/rbrooks/Quest-Board/issues/12) Notification Preference Granularity |
| [v4.3.0 — FoundryVTT Phase 3: Lore Sync & Deeper Pulls](https://git.rhoving.com/rbrooks/Quest-Board/issues?milestone=17) | P3 (scope TBD) | [#13](https://git.rhoving.com/rbrooks/Quest-Board/issues/13) `journal_to_entry` · [#14](https://git.rhoving.com/rbrooks/Quest-Board/issues/14) `member_to_actor` writeback · [#15](https://git.rhoving.com/rbrooks/Quest-Board/issues/15) more system adapters |
| [Backlog — Speculative / Long-Term](https://git.rhoving.com/rbrooks/Quest-Board/issues?milestone=18) | P4 | [#16](https://git.rhoving.com/rbrooks/Quest-Board/issues/16) Foundry Phase 4 ops hooks · [#17](https://git.rhoving.com/rbrooks/Quest-Board/issues/17) Matrix / Element parity |

Priority scale: `P1` next up / high value · `P2` important, not urgent ·
`P3` worthwhile backlog · `P4` long-term / speculative.

---

## Execution rules

These apply to whoever picks up a milestone issue:

- **One roadmap item per PR.**
- Cross-component changes (bot + backend that share an API contract) go in
  **one PR** — see root `CLAUDE.md`.
- After each shipped item: close the Forgejo issue, and when a milestone's
  issues are all closed, publish the matching `vX.Y.0` release. Move notable
  items to `docs/ROADMAP-COMPLETED.md`; keep `CHANGELOG.md` for release detail.
- Migration discipline: every schema change → new Alembic revision; never edit
  existing ones; import every new model in `models/__init__.py`.

---

## Design reference — FoundryVTT Bidirectional Integration

This section is **design reference**, not a task list. The actionable work is
tracked in issues [#4–#15](https://git.rhoving.com/rbrooks/Quest-Board/issues).
It is retained here because the architecture spans multiple phases and informs
every Foundry issue.

Quest Board already stores character sheet URLs and notes, but groups using
Foundry still manage those links manually and have no way to push content the
other direction. A proper bidirectional integration lets Quest Board pull live
character data into the member list, push AI-generated NPCs into Foundry, sync
lore entries to Foundry journals, and eventually trigger scene or playlist
changes from session events — all without leaving Quest Board. Because tabletop
systems vary enormously, the integration is built around a per-campaign system
adapter so PF2e, Honey Heist, Ryuutama, and the Discworld RPG can each be wired
in on their own terms without touching shared code.

```
Quest Board data model
        ↕  (adapter interface)
System adapter (pf2e / generic / …)
        ↕  (HTTP + API key)
foundryvtt-rest-api module on the Foundry instance
```

Each campaign stores a Foundry server URL, an API key, and a system identifier.
The system identifier selects an adapter that translates between Quest Board's
internal representation and the target system's Foundry actor/journal schema.
Unimplemented adapter operations return `None`; the UI hides the corresponding
buttons rather than showing disabled controls.

New backend package `webapp/backend/app/foundry/`:
- `client.py` — authenticated HTTP calls to the Foundry REST API
- `adapters/base.py` — abstract base class / protocol defining the interface
- `adapters/pf2e.py` — first concrete adapter
- `adapters/generic.py` — raw JSON passthrough for unknown systems
- `registry.py` — maps system identifier strings to adapter classes

**Adapter interface** (each method optional; return `None` to declare unsupported):
- `actor_to_member(foundry_actor)` — pull actor data onto a CampaignMember
- `member_to_actor(campaign_member)` — push a member's sheet back to Foundry
- `npc_to_actor(generated_npc)` — push a Quest Board-generated NPC to Foundry
- `journal_to_entry(lore_entry)` — push a lore entry to a Foundry journal page
- `item_to_item(item)` — push a generated item (treasure, custom gear, spells)
  to Foundry's Items directory; needed when the item doesn't already exist in a
  compendium and can't be resolved by name during an NPC or loot push

**Implementation notes:**
- All system-specific logic must stay behind the adapter boundary. No
  system-specific branches in API routes or the campaign model.
- The `generic` adapter enables passthrough for systems without a named
  adapter; it is not a substitute for a real adapter.
- Foundry is often hosted locally or behind a VPN. The per-campaign URL field
  is intentional — every group's network setup will differ.
- The Foundry API key is a credential. Store it encrypted at rest, never log
  it, and never include it in API responses — treat it the same as `BOT_API_KEY`.
  **Mirror the existing `BOT_API_KEY` storage pattern in `app_settings`** rather
  than introducing a new encryption scheme just for this.
- The foundryvtt-rest-api module has historically been sensitive to Foundry
  core version upgrades. Document the tested module + core version pair and flag
  compatibility as a maintenance concern when either is updated.
- Phases 3 and 4 depend on operating experience with the Phase 1/2 surface. Do
  not commit to their scope until Phase 2 is stable.

**Critical sequencing for Phase 1:** Do issue #4 (install module) and #6
(connection health check) **first and against the real production Foundry
instance**, before writing adapter code (#7). The REST module is documented as
version-sensitive — confirm it works on the actual target instance before
sinking adapter time.

**Dependencies:**
- Existing `character_sheet_url` / `character_sheet_notes` fields on CampaignMember
- ThreeHats/foundryvtt-rest-api module installed and reachable from the backend
- NPC generation feature (for Phase 2)
- Lore entry storage (for Phase 3)
