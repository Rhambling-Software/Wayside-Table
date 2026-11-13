"""Text that arrives from a Foundry world, made safe to store.

PostgreSQL refuses a NUL in TEXT and ``\\u0000`` in JSONB, and a lone UTF-16
surrogate can't be encoded at all, so either one in a value a player can type
in Foundry (an actor's name, an error message) would make the INSERT raise.
Inside the socket's receive loop that closes the connection, the module
reconnects and sends the same frame again: a loop that takes the campaign's
whole Foundry link down. Every string from the world passes through
:func:`clean_text` before it is stored.
"""

from __future__ import annotations


def clean_text(value: str) -> str:
    """*value* without NULs and lone surrogates."""
    return "".join(
        ch for ch in value if ch != "\x00" and not 0xD800 <= ord(ch) <= 0xDFFF
    )
