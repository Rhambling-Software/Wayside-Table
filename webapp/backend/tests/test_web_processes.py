"""More web processes must not ask Postgres for more connections than it allows
(#1152): four of them once did, and one request in ten failed for it."""

import pytest

from app.database import WEB_CONNECTIONS, pool_limits


def test_two_processes_keep_what_they_always_had():
    assert pool_limits(2) == {"pool_size": 10, "max_overflow": 20}


@pytest.mark.parametrize("processes", range(1, 21))
def test_all_of_them_together_stay_within_the_limit(processes):
    limits = pool_limits(processes)
    assert limits["pool_size"] >= 1
    assert processes * sum(limits.values()) <= WEB_CONNECTIONS < 100
