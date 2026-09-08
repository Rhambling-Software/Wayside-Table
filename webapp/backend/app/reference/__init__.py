"""Content packs: imported rules and bestiary reference material (#553).

Quest Board ships no game content of its own. People load content they hold,
in formats already in use, affirming at import that they may; the app records
the provenance and the affirmation, shows the licence notice, searches
locally, and exports only what may be exported.

Module map:

- ``adapters/base.py``    the normalised record and the ``Adapter`` protocol
                          every format reader implements. Frozen contract —
                          later adapter lanes build against it verbatim.
- ``adapters/``           the format readers, registered in ``adapters/__init__``.
- ``sanitize.py``         HTML → Markdown, with everything executable removed.
- ``affirmation.py``      the text a person agrees to, and its hash.
- ``import_service.py``   receive → affirm → detect → read → normalise → write.
- ``search_service.py``   the member-facing lookup and its visibility rules.
- ``export_service.py``   the native ``.qbpack`` writer and what it withholds.
"""
