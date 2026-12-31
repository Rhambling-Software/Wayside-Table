"""What an add-on may use of the app. Anything not here can change without
notice; a change here that would break an add-on raises ``ADDON_API_VERSION``.

Besides this module, an add-on may use the sign-in dependencies in
``app.auth.dependencies`` for its routes, and ``celery_app`` for its jobs.
"""

from app.addons.events import Event
from app.addons.facts import (
    AccountFacts,
    CampaignFacts,
    accounts,
    address,
    being_recorded,
    campaign_owners,
    campaigns,
    find_accounts,
    send_email,
    stored_bytes,
    trash_campaign,
)
from app.addons.loader import Addon
from app.addons.notices import Notice, Place
from app.addons.pages import Page, Pages
from app.addons.policy import Action, Question, Refuse
from app.addons.sessions import session
from app.auth.limits import ADDON as limited
from app.services.campaign_access import clear_read_only, set_read_only

__all__ = [
    "AccountFacts",
    "Action",
    "Addon",
    "CampaignFacts",
    "Event",
    "Notice",
    "Page",
    "Pages",
    "Place",
    "Question",
    "Refuse",
    "accounts",
    "address",
    "being_recorded",
    "campaign_owners",
    "campaigns",
    "clear_read_only",
    "find_accounts",
    "send_email",
    "limited",
    "session",
    "set_read_only",
    "stored_bytes",
    "trash_campaign",
]
