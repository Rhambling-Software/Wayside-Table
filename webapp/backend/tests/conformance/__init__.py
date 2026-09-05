"""The provider conformance suite (#359).

An abstraction with one implementation is not an abstraction — it is a
description of the thing it was extracted from. v4.2.0 promises that an ASR or
LLM provider can be swapped without a rewrite, and the only thing that keeps
that promise true as the code moves is a suite every adapter has to pass.

It is also what makes the fallback story real. A self-hosted adapter that is
deployed *and* CI-tested turns a managed provider's price rise, rate limit or
outage into an adapter switch instead of an emergency.

Read :mod:`tests.conformance.cases` first: the suite is parametrised over
adapter *cases*, and adding a provider means adding a case there rather than
writing new tests.
"""
