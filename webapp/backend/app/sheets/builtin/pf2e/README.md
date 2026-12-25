# Pathfinder 2e: built-in definitions

`character.json` and `creature.json` are data. `app/sheets/validator.py` validates them, and `fixtures/*.json` and `tests/sheets/test_pf2e_definitions.py` pin them. The licence notice is `sheet.licence.notice`.

What the character sheet leaves to the player:

- **Weapon specialization** (and the greater one) is a switch on the sheet, not
  worked out from the class.
- **A strike's damage** is the weapon's dice, its striking rune, the ability and
  specialization. Extra damage from property runes, splash, or the deadly and
  fatal traits is not added.
- **Critical specializations** are typed text.
