"""The built-in name generator (#1257, D330, D331).

Names cost nothing: they are drawn from lists written for Wayside Table, with no
model in the loop. A model, when the campaign has one, only ever writes the
one line under a name the GM asks to describe.
"""

from app.names.generate import STYLES, generate, name_key
from app.names.kinds import styles_for_kind

__all__ = ["STYLES", "generate", "name_key", "styles_for_kind"]
