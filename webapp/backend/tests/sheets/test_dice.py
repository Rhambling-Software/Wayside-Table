"""Generator dice with a fixed RNG (lane 11, contract §3.4 "Dice grammar")."""

from __future__ import annotations

import pytest

from app.sheets import dice


class Scripted:
    """Returns the scripted values in order, checking each is in range."""

    def __init__(self, *values: int):
        self.values = list(values)
        self.calls: list[tuple[int, int]] = []

    def randint(self, a: int, b: int) -> int:
        self.calls.append((a, b))
        value = self.values.pop(0)
        assert a <= value <= b
        return value


def test_4d6_keep_highest_three_records_the_dropped_die():
    result = dice.roll("4d6kh3", rng=Scripted(3, 6, 1, 5))
    assert result["total"] == 14
    (term,) = result["terms"]
    assert term["notation"] == "4d6kh3"
    assert term["dice"] == [
        {"value": 3, "dropped": False},
        {"value": 6, "dropped": False},
        {"value": 1, "dropped": True},
        {"value": 5, "dropped": False},
    ]


def test_ties_drop_the_earlier_die():
    result = dice.roll("3d6kh2", rng=Scripted(2, 2, 5))
    assert [d["dropped"] for d in result["terms"][0]["dice"]] == [True, False, False]
    result = dice.roll("3d6kl1", rng=Scripted(4, 1, 1))
    assert [d["dropped"] for d in result["terms"][0]["dice"]] == [True, True, False]


@pytest.mark.parametrize(
    ("expr", "rolls", "total", "dropped"),
    [
        ("2d20kl1", (15, 4), 4, [True, False]),
        ("4d6dl1", (3, 6, 1, 5), 14, [False, False, True, False]),
        ("4d6dh1", (3, 6, 1, 5), 9, [False, True, False, False]),
        ("d8", (7,), 7, [False]),
    ],
)
def test_keep_and_drop(expr, rolls, total, dropped):
    result = dice.roll(expr, rng=Scripted(*rolls))
    assert result["total"] == total
    assert [d["dropped"] for d in result["terms"][0]["dice"]] == dropped


def test_arithmetic_with_precedence():
    assert dice.roll("1d8 + 2", rng=Scripted(5))["total"] == 7
    assert dice.roll("2d6 - 1", rng=Scripted(3, 4))["total"] == 6
    assert dice.roll("2 + 1d4 * 3", rng=Scripted(2))["total"] == 8
    assert dice.roll("1d4 * 3 + 2", rng=Scripted(2))["total"] == 8
    assert dice.roll("10 - 2 * 3", rng=Scripted())["total"] == 4


def test_paths_are_substituted_before_rolling():
    values = {
        "class.hit_die": 10,
        "abilities.con.mod": -1,
        "missing": None,
        "half": 2.5,
    }
    result = dice.roll(
        "1d@class.hit_die + @abilities.con.mod", rng=Scripted(6), resolve=values.get
    )
    assert result["resolved"] == "1d10 + -1"
    assert result["total"] == 5
    assert dice.substitute("@missing + @half", values.get) == "0 + 3"


def test_the_rng_is_asked_for_the_right_range():
    rng = Scripted(1, 1)
    dice.roll("2d12", rng=rng)
    assert rng.calls == [(1, 12), (1, 12)]


def test_the_default_rng_rolls_in_range():
    for _ in range(50):
        total = dice.roll("3d6")["total"]
        assert 3 <= total <= 18


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "d",
        "2d",
        "0d6",
        "101d6",
        "1d0",
        "1d1001",
        "3d6kh4",
        "1d6 +",
        "+ 1d6",
        "1d6 2",
        "1d6 / 2",
        "-1d6",
        "1d6kx1",
    ],
)
def test_malformed_dice_are_refused(bad):
    with pytest.raises(dice.DiceError):
        dice.roll(bad, rng=Scripted(*([1] * 200)))
    assert dice.validate(bad) is not None


def test_validate_accepts_paths():
    assert dice.validate("4d6kh3") is None
    assert dice.validate("@class.hp + @abilities.con.mod") is None
    assert dice.validate("1d@class.hit_die") is None
