"""The five audience kinds (#593), for any table that stores an audience.

Only names live here, so a model can spell its CHECK without importing the
service (:mod:`app.services.audience_service`, which imports models). What each
kind *means* is the service's, and only the service's.
"""

AUDIENCE_TABLE = "table"
AUDIENCE_PARTY = "party"
AUDIENCE_MINE = "mine"
AUDIENCE_CHOSEN = "chosen"
AUDIENCE_GM = "gm"

#: Every kind, widest first. A CHECK's list; migrations spell the same values.
AUDIENCE_KINDS = (
    AUDIENCE_TABLE,
    AUDIENCE_PARTY,
    AUDIENCE_MINE,
    AUDIENCE_CHOSEN,
    AUDIENCE_GM,
)
