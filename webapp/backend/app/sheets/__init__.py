"""Character sheets and stat blocks: the definition language (lane 11, #737).

- ``expr`` — the expression language (one grammar; the browser has the other
  implementation, ``src/sheets/expr.js``).
- ``evaluator`` — a definition + a sheet's source values -> every derived
  value with its derivation.
- ``dice`` — generator dice (creation and levelling only, D85).
- ``definition_model`` / ``definition.schema.json`` — the document's shape.
- ``validator`` — everything a definition must satisfy before it is stored.
- ``builtin/`` — the definitions Wayside Table ships (D220); ``conformance/`` —
  the fixtures both evaluators must pass.
"""
