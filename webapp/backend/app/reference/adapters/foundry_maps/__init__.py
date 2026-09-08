"""Per-game-system maps for the Foundry adapter (#553).

``foundry.py`` owns the container, the identity and the prose; a module here
owns the meaning of one system's ``system`` block. Each exposes the same
handful of functions (``kind_for``, ``description_html``, ``traits``,
``level``, ``stats_values``, ``body_sections``, ``extra``, ``licence_block``)
plus ``SYSTEM_KEY``, so adding a system is adding a module and one entry in
``foundry._MAPS``. ``generic`` is the fallback for everything else.
"""
