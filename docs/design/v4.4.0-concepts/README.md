# v4.4.0 design record: the brief and the wireframe concepts

The source of the checkpoint A review pages for the UX overhaul (#361, #362,
#535). Everything here is text; the drawings are HTML fragments built on one
low-fidelity kit so eight structural concepts can be compared side by side.

| file | what |
|---|---|
| `CONCEPTS.md` | the product model for renderers, the sample data, and the spec of each concept C1-C7 plus the C0 baseline |
| `CONCEPTS-PLAYERS.md` | the in-person table model (#542) and the four player surfaces per concept |
| `surface-inventory.md` | every route and page as built at v4.3.0: purpose, audience, entry points, DOM order, responsive facts, duplicated concepts, visual baseline |
| `kit.css`, `KIT-REFERENCE.md` | the wireframe kit and the only vocabulary a fragment may use |
| `fragments/c0..c7.html` | the six GM surfaces per concept; `fragments/p0..p7.html` the four player surfaces |
| `meta.json` | per-concept position, narrative for each audience, in-person answer, journeys, trade-offs, fit ratings |
| `facts.json` | the brief's measured findings and route table |
| `shell.html` + `assemble.py` | the design lead's page (`concepts.html`, committed) |
| `audience.html` + `assemble_audience.py` | the players' and GMs' pages; `--target self` builds `tools/feedback-site/static/` |

Rebuild: `python assemble.py`, `python assemble_audience.py players --target self`,
`python assemble_audience.py gms --target self`. The assemblers lint every
fragment (surface order, two frames each, a fold per frame, kit-only classes,
balanced tags).
