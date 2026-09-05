"""Vendor identity stays inside the adapters (#360).

The provider-evaluation milestone rests on a claim about the code: that Quest
Board can be pointed at a different ASR or LLM vendor by changing configuration,
not by changing the application. ``docs/.internal/ai-provider-evaluation-2026-09.md``
spends its length comparing candidates on that assumption. This module is the
assumption made checkable, so the day it stops being true, something says so
instead of the next evaluation quietly inheriting a false premise.

## The invariant

**Nothing outside ``app/providers/`` decides which vendor a request is sent to.**

Two mechanisms could break it, and each gets a test:

- a **vendor hostname** in code — the shape of the pre-#351 heuristic
  (``"anthropic.com" in endpoint_url``), which routed by URL substring from four
  places at once and classified any reverse proxy as llama.cpp;
- a **vendor SDK import** — ``import anthropic`` in a service is a harder
  version of the same coupling, because it brings that vendor's auth, retry and
  error model with it and cannot be pointed anywhere else at all.

## What is allowed, and why it needs no exception

The issue asked for two things to be permitted. Neither needs an entry in an
allowlist, which is the better outcome — an allowlist is a hole that widens:

- **The registry's sniff tables** (``sniff_llm_provider``'s substrings and
  ``_OPENAI_ASR_HOSTS``, ``app/providers/registry.py:79,95-97``) live *in*
  ``app/providers/``, so the directory rule covers them. That is the whole
  point of the package: the one place allowed to know a vendor by name is the
  place whose job is to name vendors.
- **The pricing table's model-family prefixes** (``claude-haiku-4-5``,
  ``gpt-5-mini``, … in ``app/services/ai_pricing.py``) are not hostnames and are
  not scanned. The invariant is about *routing*, not about vocabulary: a rate
  table keyed on a model id decides nothing about where audio or a prompt is
  sent, and the module returns ``None`` rather than a guess for a model it does
  not know. Banning the word "claude" from a price list would be a rule about
  spelling, not about coupling.

## Comments and docstrings are not scanned

The scan reads **code**: comments and docstrings are stripped before matching
(:func:`_code_tokens`). Prose explaining why the heuristic was removed — as at
``app/services/audio_service.py:2463``, which names ``"anthropic.com" in
endpoint_url`` in a docstring precisely to record that it no longer does that —
is the kind of history worth keeping, and a test that forced its deletion would
be trading documentation for a green tick. A comment cannot route a request.
:func:`test_the_scan_reads_code_and_ignores_prose` pins that distinction so it
stays a decision rather than an accident.

## What this test does not catch

Stated here rather than discovered later. Two vendor couplings outside
``app/providers/`` survive this scan today, both real and neither a hostname:

1. ``app/services/audio_service.py`` still carries the **per-vendor HTTP
   transports** — ``_summarise_anthropic`` (``:4721``) sends ``x-api-key`` and
   ``anthropic-version``; ``_summarise_openai`` (``:4763``) sends a Bearer
   header — plus the Q&A pair (``_qa_anthropic`` ``:5039``, ``_qa_openai``
   ``:5083``) and the connection-test pair (``_test_llm_anthropic`` ``:5244``,
   ``_test_llm_openai`` ``:5272``). ``app/providers/llm.py`` declares
   capabilities and spells schemas; it does not own the socket. The URL comes
   from configuration, so no hostname appears, and the scan is blind to it.
2. Those same six functions default the model to
   ``claude-haiku-4-5-20251001`` or ``gpt-4o-mini`` when the operator names
   none (``:4735``, ``:4773``, ``:5052``, ``:5092``, ``:5251``, ``:5275``).

Both are closed by moving the transports behind the adapter contract, which is a
code change with its own issue, not a wider ban here. Widening the banned list
to catch them would only produce a red test that no one may fix this week.

A third, smaller blind spot: a hostname assembled from pieces
(``"api." + "openai.com"``, or a name built at runtime) is not reassembled by
any text scan, and is pinned as a known ``False`` in
:func:`test_the_scan_reads_code_and_ignores_prose`.
"""

from __future__ import annotations

import ast
import io
import tokenize
from pathlib import Path

import pytest

#: The backend's ``app`` package, resolved from this file so the test does not
#: care what the working directory is.
APP_ROOT = Path(__file__).resolve().parents[1] / "app"

#: The one package allowed to name a vendor.
ADAPTER_PACKAGE = APP_ROOT / "providers"

#: Hostnames that identify a specific vendor's API. ``api.openai.com`` is a
#: substring of ``openai.com`` and would be caught by it either way; both are
#: listed because the issue names both, and a reader should not have to work out
#: that one covers the other.
BANNED_HOSTS = (
    "anthropic.com",
    "api.openai.com",
    "openai.com",
    "api.groq.com",
    "generativelanguage.googleapis.com",
    "assemblyai.com",
    "deepgram.com",
)

#: Vendor SDKs. Matched on the **root** of a dotted import, so
#: ``app.providers.asr_openai`` (root ``app``) is not a hit while
#: ``openai.types`` is. ``google.generativeai`` and ``google.genai`` are matched
#: as full prefixes instead: ``google`` alone is a namespace package shared with
#: things that have nothing to do with a model API.
BANNED_SDK_ROOTS = frozenset(
    {
        "anthropic",
        "openai",
        "groq",
        "deepgram",
        "assemblyai",
    }
)
BANNED_SDK_PREFIXES = ("google.generativeai", "google.genai")

#: Token types that end a statement, so a ``STRING`` token immediately after one
#: is a bare string expression — a docstring — rather than a value in an
#: expression. ``NEWLINE`` seeds the walk because a module may open with one.
_STATEMENT_BOUNDARY = frozenset(
    {
        tokenize.NEWLINE,
        tokenize.NL,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
    }
)


def _scanned_files() -> list[Path]:
    """Every module under ``app/`` except the adapters themselves."""
    return sorted(
        path for path in APP_ROOT.rglob("*.py") if ADAPTER_PACKAGE not in path.parents
    )


def _code_tokens(source: str) -> list[tuple[int, str]]:
    """``(line number, text)`` for every token that is code.

    Comments are dropped, and so is any string token standing alone as a
    statement — module, class and function docstrings. Everything else is kept,
    including f-string parts and ordinary string literals, because a hostname in
    a literal is exactly the coupling being looked for.
    """
    kept: list[tuple[int, str]] = []
    previous = tokenize.NEWLINE
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            continue
        if token.type == tokenize.STRING and previous in _STATEMENT_BOUNDARY:
            previous = tokenize.STRING
            continue
        if token.type in _STATEMENT_BOUNDARY or token.type == tokenize.ENDMARKER:
            previous = token.type
            continue
        kept.append((token.start[0], token.string))
        previous = token.type
    return kept


def _hostname_hits(source: str) -> list[tuple[int, str]]:
    """``(line number, hostname)`` for each banned host appearing in code."""
    hits = []
    for lineno, text in _code_tokens(source):
        lowered = text.lower()
        for host in BANNED_HOSTS:
            if host in lowered:
                hits.append((lineno, host))
    return hits


def _imported_modules(source: str) -> list[tuple[int, str]]:
    """``(line number, dotted module)`` for every import in *source*.

    Relative imports are skipped: they cannot name a third-party SDK.
    """
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            found.append((node.lineno, node.module))
    return found


def _is_vendor_sdk(module: str) -> bool:
    root = module.split(".", 1)[0]
    return root in BANNED_SDK_ROOTS or module.startswith(BANNED_SDK_PREFIXES)


def _relative(path: Path) -> str:
    return path.relative_to(APP_ROOT.parent).as_posix()


def test_no_vendor_hostname_outside_the_adapters() -> None:
    """A vendor host in code outside ``app/providers/`` is routing by vendor."""
    leaks = [
        f"{_relative(path)}:{lineno}: {host}"
        for path in _scanned_files()
        for lineno, host in _hostname_hits(path.read_text(encoding="utf-8"))
    ]
    assert not leaks, (
        "Vendor hostnames must stay inside app/providers/. Found:\n  "
        + "\n  ".join(leaks)
        + "\nRoute through app.providers.registry instead of matching a URL; "
        "see docs/.internal/ai-provider-evaluation-2026-09.md."
    )


def test_no_vendor_sdk_import_outside_the_adapters() -> None:
    """A vendor SDK brings that vendor's auth and retry model with it."""
    leaks = [
        f"{_relative(path)}:{lineno}: import {module}"
        for path in _scanned_files()
        for lineno, module in _imported_modules(path.read_text(encoding="utf-8"))
        if _is_vendor_sdk(module)
    ]
    assert not leaks, (
        "Vendor SDKs must stay inside app/providers/ (and preferably nowhere: "
        "every adapter here speaks HTTP through httpx). Found:\n  " + "\n  ".join(leaks)
    )


def test_the_scan_actually_reads_the_tree() -> None:
    """The two tests above must be able to fail.

    A scan that walks an empty list passes forever and proves nothing, which is
    the failure mode a rule like this dies of: a directory move, a wrong
    ``parents[]`` index, a glob that stops matching. So: the walk finds the
    package, and the scanner demonstrably trips on the real file that is
    *supposed* to contain vendor hostnames — the registry — when the directory
    rule that exempts it is lifted.
    """
    scanned = _scanned_files()
    assert len(scanned) > 100, f"only {len(scanned)} modules scanned under {APP_ROOT}"
    assert ADAPTER_PACKAGE.is_dir()
    assert not any(ADAPTER_PACKAGE in path.parents for path in scanned)

    registry = ADAPTER_PACKAGE / "registry.py"
    hits = _hostname_hits(registry.read_text(encoding="utf-8"))
    assert hits, "the scanner no longer detects the registry's own sniff table"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # Code, in every spelling that could route a request.
        ('URL = "https://api.openai.com/v1"', True),
        ('if "anthropic.com" in url:\n    pass', True),
        ('URL = f"https://{sub}.deepgram.com/v1/listen"', True),
        ('BASE = "https://" "api.groq.com/openai/v1"', True),
        # A blind spot, pinned rather than hidden: a host split *across*
        # tokens is never reassembled, here or by any text scan. Code written
        # that way is hiding from a reviewer, not from this test.
        ('BASE = "https://api.gro" "q.com"', False),
        # Prose. A comment cannot send anything anywhere, and the docstring
        # case is load-bearing: audio_service names the removed heuristic in
        # one, deliberately.
        ("x = 1  # was: anthropic.com in url", False),
        ('"""Once matched anthropic.com; now resolved."""\nx = 1', False),
        ('def f():\n    """Not openai.com any more."""\n    return 1', False),
    ],
)
def test_the_scan_reads_code_and_ignores_prose(source: str, expected: bool) -> None:
    assert bool(_hostname_hits(source)) is expected
