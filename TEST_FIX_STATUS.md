# Test Suite Fix Status

**Last updated:** 2026-05-05  
**Branch:** main (latest commit: d6b3643 + UUID fix uncommitted)  
**Dev server:** `claude@10.1.1.14`, repo at `/home/claude/projects/Quest-Board`  
**SSH key:** `C:\Users\Ryan Brooks\.ssh\quest_board_dev`

---

## Overall Progress

| Suite | Start | Current |
|-------|-------|---------|
| Backend | 30 failures | 2 failures (both deferred — see below) |
| Bot | 45 failures | 0 failures |

---

## How to Run Tests

```bash
ssh -i "C:\Users\Ryan Brooks\.ssh\quest_board_dev" claude@10.1.1.14
cd /home/claude/projects/Quest-Board && git pull

# Backend
cd webapp/backend
TEST_DATABASE_URL='postgresql+asyncpg://questboard:testpass@localhost:5433/questboard_test' \
  ./venv/bin/pytest --tb=short -q

# Bot
cd /home/claude/projects/Quest-Board/bot
./venv/bin/pytest --tb=short -q
```

---

## Deferred Issues (need investigation)

### 1. `test_gm_can_assign_unlinked_member_to_real_user` — Possible real bug

**File:** `webapp/backend/tests/test_campaigns.py:2085`  
**Error:** `assert data["character_lore_entry_id"] == str(entry.id)` — API returns `null`.

**What happens:** `assign_unlinked_member` in `campaign_service.py` creates a `CampaignMember`
with `character_lore_entry_id=stub.character_lore_entry_id`, flushes, then deletes the
`UnlinkedMember` stub, commits, and refreshes. After the refresh the field is `None`.

**Production risk:** Medium. If a GM assigns an unlinked member to a real user via the UI,
the character's lore entry link silently drops. This is only triggered by the campaign
import → assign flow, not normal membership.

**To investigate:**
- Check whether PostgreSQL's `ON DELETE SET NULL` on `campaign_members.character_lore_entry_id`
  is firing when the `unlinked_members` row is deleted (it shouldn't — the lore_entry itself
  isn't deleted)
- Add `echo=True` to the test engine and inspect the SQL sequence around the delete/commit
- Check if SQLAlchemy is issuing an UPDATE on `campaign_members` as part of some ORM cascade
- The relevant service code is `webapp/backend/app/services/campaign_service.py:283`
  (`assign_unlinked_member` function)

---

### 2. `test_import_preserves_member_stub_character_lore_link` — Same root cause

**File:** `webapp/backend/tests/test_campaigns.py:1900`  
**Two bugs stacked:**

**(a) UUID comparison** — fixed in the working tree (not yet committed):
`assert imported_entry.campaign_id == new_campaign_id` → `assert str(...) == new_campaign_id`

**(b) character_lore_entry_id=None** — same SQLAlchemy issue as #1 above. The `gm_stub`
comes back with `character_lore_entry_id=None` after the import transaction commits.
The assertion at line 1900 (`assert gm_stub.character_lore_entry_id is not None`) will
still fail once the UUID fix lands.

**Production risk:** Same as #1 — character lore links dropped silently on campaign import.

---

## Commits in This Fix Run

| Commit | What |
|--------|------|
| `dbb3b6c` | Round 1 — bot conftest shim, fake_audio mock, misc |
| `3928805` | Round 2 — backup_path_service, lore_service, session_service |
| `cd761c2` | Round 3 — NPC routes, NameOption schema, conftest fixtures |
| `65af7d0` | Round 4 — bot shim Command sentinel, NameOption dict format in test |
| `e9ad024` | Round 5a — bot shim: force discord.ext.commands import before shim install |
| `d6b3643` | Round 5b — bot listen mock, test_import_requires_auth inline client, |
| *(pending)* | UUID comparison fix for test_import_preserves_member_stub_character_lore_link |
