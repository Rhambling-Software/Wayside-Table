# Generic sheet: built-in definitions

`character.json` and `creature.json` are data, for a campaign whose system has
no definition of its own, and for a no-system campaign. They hold rows the
player names and fills (attributes, resources, saves and skills, inventory) and
work out no game's rules. `app/sheets/validator.py` validates them, and
`fixtures/*.json` pins them.
