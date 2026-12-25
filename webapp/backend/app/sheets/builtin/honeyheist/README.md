# Honey Heist: built-in definitions

`character.json` and `creature.json` are data. `app/sheets/validator.py` validates them, and `fixtures/*.json` and `tests/sheets/test_honeyheist_definitions.py` pin them.

Honey Heist is by Grant Howitt: https://gshowitt.itch.io/honey-heist. The game states no license. It's free from the designer. The owner decided (2026-12-10, #1513) that the sheet may use the game's own terms ("Bear skill"), always with the credit and the link, and that Wayside Table ships none of the game's rules text. These
definitions hold field names, the six-way choices as words, and reminders
written for Wayside Table. `sheet.licence.notice` is the credit shown with the
sheet.

Bear and Criminal always add up to 6, so only Bear is typed and Criminal is computed as `6 - Bear`. The sum can't be broken, and the note for a side at 6 shows only when Bear is 6 or 0.
