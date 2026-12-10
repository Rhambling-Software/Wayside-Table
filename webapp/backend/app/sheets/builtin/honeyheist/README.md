# Honey Heist — built-in definitions

`character.json` and `creature.json` are data, validated by
`app/sheets/validator.py` and pinned by `fixtures/*.json` and
`tests/sheets/test_honeyheist_definitions.py`.

Honey Heist is by Grant Howitt: https://gshowitt.itch.io/honey-heist. The game
states no licence, so Quest Board ships none of its text. These definitions
hold only field names, the six-way choices as bare words, and reminders written
for Quest Board. `sheet.licence.notice` is the credit shown with the sheet.

Bear and Criminal always add up to 6, so only Bear is typed and Criminal is
computed as `6 - Bear`. The sum cannot be broken, and the note for a side at 6
shows only when Bear is 6 or 0.
