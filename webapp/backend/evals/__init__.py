"""Golden-transcript accuracy eval harness for the summarisation pipeline (#349).

Nothing in the pipeline before this package measured whether a produced
summary was actually *correct* — every check verified that a step completed
(the LLM returned JSON, a beat cited a real timestamp, the compose step
produced non-empty text), never that the result matched what actually
happened in the session. That gap is why a total corruption of the input
(#320) shipped for months without tripping anything.

This package scores a produced summary against a hand-verified fixture on
four independent axes — coverage, attribution, chronology, and beat
validation rate — deterministically and without a model in the loop for the
scoring itself. See README.md for the exact metric definitions and how to add
a fixture.

Nothing here is imported by the running application; this is a developer/CI
tool only.
"""
