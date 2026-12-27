"""What an add-on may use of the app. Anything not here can change without
notice; a change here that would break an add-on raises ``ADDON_API_VERSION``.

Besides this module, an add-on may use the sign-in dependencies in
``app.auth.dependencies`` for its routes, and ``celery_app`` for its jobs.
"""

from app.addons.events import Event
from app.addons.loader import Addon
from app.addons.policy import Action, Question, Refuse
from app.database import task_session as session

__all__ = ["Action", "Addon", "Event", "Question", "Refuse", "session"]
