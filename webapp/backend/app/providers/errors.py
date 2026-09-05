"""Typed provider failures (#359).

An adapter that reports every failure as a bare ``RuntimeError`` forces its
callers to read the message to decide what to do, which in practice means they
decide nothing: retry logic cannot tell "the model is overloaded, come back in
30 seconds" from "this audio is 400 MB and never will be accepted".

So the conformance suite requires three distinctions, and no more than three,
because these are the ones a caller acts on differently:

- :class:`ProviderRateLimitError` — back off and retry later. The provider is
  fine; we asked too often. Retrying immediately makes it worse.
- :class:`ProviderInputTooLargeError` — never retry as-is. The input violates a
  limit the adapter *declared*, so it is rejected before a byte goes over the
  wire; retrying sends the same too-large thing again.
- :class:`ProviderError` — everything else the backend did wrong (5xx, a
  malformed body, a refusal). Retryable at the caller's discretion.

## Why these subclass ``RuntimeError``

Every existing call site in the pipeline — ``audio_service``'s span-level
resilience, the Celery retry decorators, the router error handlers — catches
``RuntimeError`` or ``Exception``. Deriving from ``RuntimeError`` means an
adapter can start raising a precise type today without a coordinated change to
all of them, and the callers that want the precision opt in. A new hierarchy
that silently escaped every existing handler would be a regression dressed as
an improvement.
"""

from __future__ import annotations


class ProviderError(RuntimeError):
    """A provider failed. The base every adapter raises from.

    ``provider`` and ``status_code`` are carried as attributes rather than only
    embedded in the message, so a caller can branch on them without parsing
    English. Both are optional: an adapter that does not speak HTTP has no
    status code to report.
    """

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code


class ProviderRateLimitError(ProviderError):
    """The provider throttled us — HTTP 429, or its documented equivalent.

    Distinct from :class:`ProviderError` because it is the one failure where the
    right response is to wait. Managed ASR and LLM providers rate-limit as a
    matter of course, and a per-speaker transcription pass submits several
    tracks in quick succession, so this is the first error a self-hoster
    switching to a managed provider will meet.

    ``retry_after`` is the provider's own advice in seconds when it sent a
    ``Retry-After`` header, and ``None`` when it did not. It is honoured by
    ``app.services.provider_slots`` (#356), which releases the concurrency slot
    before it backs off — sitting on a slot while a provider has told us to stop
    starves every other caller for nothing — and by ``process_audio``, which
    re-queues the whole session rather than failing it.
    """

    def __init__(
        self,
        message: str,
        *,
        provider: str = "",
        status_code: int | None = 429,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, provider=provider, status_code=status_code)
        self.retry_after = retry_after


class ProviderInputTooLargeError(ProviderError):
    """The input exceeds a limit the adapter declared. Raised before the request.

    The point of :attr:`~app.providers.asr.AsrCapabilities.max_audio_seconds`
    and ``max_bytes`` is that the caller can cut the input to fit (#350). An
    adapter that declares a limit and then forwards an oversized file anyway has
    turned a local, instant, free failure into a remote, slow, possibly billed
    one — and on some providers into a *silent truncation* of the tail of a
    session, which is the failure this milestone exists to prevent.

    So the conformance suite asserts that a declared limit is enforced client
    side, with no request made at all.
    """
