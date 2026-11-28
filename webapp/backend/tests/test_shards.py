"""The CI shards (#1454): every test file lands in exactly one shard, and the
three are not lopsided."""

from __future__ import annotations

from pathlib import Path

from tests.conftest import shard_of

TESTS = Path(__file__).parent


def test_a_test_files_shard_is_stable_and_in_range():
    for total in (2, 3, 5):
        for name in ("tests/test_a.py::test_x", "tests/sheets/test_b.py::T::test_y"):
            n = shard_of(name, total)
            assert 1 <= n <= total
            assert shard_of(name, total) == n
    # A file's tests share a shard.
    assert shard_of("tests/test_a.py::one", 3) == shard_of("tests/test_a.py::two", 3)


def test_the_three_shards_share_the_files_roughly_evenly():
    files = [
        str(p.relative_to(TESTS.parent)) for p in TESTS.rglob("test_*.py")
    ]
    counts = [0, 0, 0]
    for f in files:
        counts[shard_of(f, 3) - 1] += 1
    # By file count, each shard holds at least a fifth of the files.
    assert min(counts) >= len(files) / 5, counts
