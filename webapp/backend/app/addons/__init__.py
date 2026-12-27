"""The add-on seam (docs/design/add-on-seam.md, D420).

An add-on is one separately installed package that can answer questions the app
asks, hear about what happened, and bring its own pages, routes, jobs and
tables. The app knows nothing about what it is for, and a server without one
behaves as if this package weren't here.
"""

from app.addons.loader import Addon, AddonError, current

__all__ = ["Addon", "AddonError", "current"]
