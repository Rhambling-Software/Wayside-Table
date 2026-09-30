"""The expression language beyond the shared fixtures: limits, the compiled
object's API, and totality (lane 11, contract §3.4)."""

from __future__ import annotations

import random

import pytest

from app.sheets import expr as E


def _error(src: str, **kw) -> E.ExprError:
    with pytest.raises(E.ExprError) as caught:
        E.compile_expr(src, **kw)
    return caught.value


def test_an_expression_longer_than_the_limit_is_a_parse_error_at_the_limit():
    src = "1" + " + 1" * 600
    assert len(src) > E.MAX_LENGTH
    err = _error(src)
    assert (err.code, err.at) == ("parse", E.MAX_LENGTH)


def test_an_expression_at_the_limit_compiles():
    src = " 1" + "+1" * ((E.MAX_LENGTH - 2) // 2)
    assert len(src) == E.MAX_LENGTH
    assert E.evaluate_in_context(src) == 1000


def test_nesting_is_capped_so_recursion_never_runs_away():
    ok = "(" * E.MAX_DEPTH + "1" + ")" * E.MAX_DEPTH
    assert E.evaluate_in_context(ok) == 1
    deep = "(" * (E.MAX_DEPTH + 1) + "1" + ")" * (E.MAX_DEPTH + 1)
    err = _error(deep)
    assert err.code == "parse" and err.at == E.MAX_DEPTH
    assert _error("-" * (E.MAX_DEPTH + 1) + "1").code == "parse"
    assert _error("not " * (E.MAX_DEPTH + 1) + "1").code == "parse"
    assert (
        _error("abs(" * (E.MAX_DEPTH + 1) + "1" + ")" * (E.MAX_DEPTH + 1)).code
        == "parse"
    )


def test_long_flat_chains_do_not_recurse():
    src = "1" + " + 1" * 499
    assert E.evaluate_in_context(src) == 500


def test_errors_carry_code_message_and_offset():
    err = _error("1 + foo(2)")
    assert err.to_dict() == {
        "code": "unknown_function",
        "message": "there is no function 'foo'",
        "at": 4,
        "path": None,
    }


def test_numbers_and_booleans_compile_as_literals():
    assert E.compile_expr(3).evaluate(E.ContextEnv({})) == 3
    assert E.compile_expr(2.5).src == "2.5"
    assert E.compile_expr(True).evaluate(E.ContextEnv({})) is True


def test_terms_split_the_top_level_sum_only():
    terms = E.compile_expr("10 + min(@a, @b) - (@c + @d) + -@e").terms()
    assert [sign for sign, _ in terms] == [1, 1, -1, 1]
    assert len(E.compile_expr("if(@a, 1 + 2, 3)").terms()) == 1
    assert len(E.compile_expr("(1 + 2)").terms()) == 1
    assert len(E.compile_expr("-1 + 2").terms()) == 2


def test_paths_and_calls_are_listed_in_order():
    compiled = E.compile_expr("rank(@p) + sum(@entries.inv[*], row.qty) + @tables.t.1")
    assert [p.text for p in compiled.paths()] == [
        "@p",
        "@entries.inv[*]",
        "@tables.t.1",
    ]
    assert [c.name for c in compiled.calls()] == ["rank", "sum"]
    assert compiled.paths()[1].key == "entries.inv"


def test_repeat_binding_substitutes_path_segments_and_text():
    binding = E.RepeatBinding("dex", "Dexterity", {"short": "Dex", "n": 2})
    compiled = E.compile_expr("@abilities.$.mod + @x.$n", repeat=binding)
    assert [p.text for p in compiled.paths()] == ["@abilities.dex.mod", "@x.2"]
    assert (
        E.substitute_text("$label ($short) $ $unknown", binding)
        == "Dexterity (Dex) dex $unknown"
    )
    assert E.substitute_text("$label", None) == "$label"


def test_locals_are_bound_only_where_the_caller_says():
    assert _error("row.qty").code == "bad_path"
    assert E.compile_expr("row.qty", bound=E.ALL_LOCALS).src == "row.qty"
    # the per-element argument binds all three, the list argument none
    assert _error("sum(row.x, it)").code == "bad_path"
    assert E.compile_expr("any(@a[*], row.x and entry.y and it)").src


def test_normalise_and_formatting_edges():
    assert E.normalise(-0.0) == 0 and isinstance(E.normalise(-0.0), int)
    assert E.normalise(2.0) == 2 and isinstance(E.normalise(2.0), int)
    assert E.normalise(0.0078125) == 0.007813  # half away from zero at the 7th decimal
    assert E.normalise(-0.0078125) == -0.007813
    assert E.normalise(float("inf")) is None
    assert E.normalise(True) is True
    assert E.normalise([1.0, {"a": 2.5}]) == [1, {"a": 2.5}]
    assert E.format_number(1e16) == "10000000000000000"
    assert E.format_number(1e-7) == "0"
    assert E.format_number(-1.5) == "-1.5"


def test_overflow_is_null_not_an_exception():
    """A non-finite result is null, and null is 0 to the next operation."""
    huge = "1" + "0" * 200
    big = f"{huge} * {huge}"
    assert E.evaluate_in_context(big) is None
    assert E.evaluate_in_context(f"{big} * 2") == 0
    assert E.evaluate_in_context(f"floor({big})") == 0
    assert E.evaluate_in_context(f"({big}) % 3") == 0
    assert E.evaluate_in_context(f"str({big})") == ""
    assert E.evaluate_in_context(f"signed({big})") == ""
    assert E.evaluate_in_context(f"{huge} / 0.{'0' * 200}1") is None


def test_evaluation_is_total_over_arbitrary_context_values():
    """Whatever the data holds, a compiled expression returns a value."""
    exprs = [
        "@a + @b",
        "@a * @b - @a / @b % @b",
        "@a < @b or @a == @b and not @a",
        "min(@a, @b) + max(@a) + clamp(@a, @b, @a) + abs(@a) + floor(@b) + ceil(@a) + round(@b)",
        "concat(@a, @b) + str(@a) + signed(@b)",
        "sum(@a, it) + count(@b, it) + any(@a, it) + all(@b, it)",
        "sum(@a[*].x) + count(@b[*][*])",
        'lookup("t", @a, @b) + step("t", @b)',
        "if(@a, @b, @a)",
    ]
    rng = random.Random(7)
    pool = [
        None,
        True,
        False,
        0,
        -1,
        2.5,
        1e308,
        -1e308,
        "",
        "x",
        [],
        [1, None, "a"],
        {"x": 1},
        [[1], 2],
    ]
    compiled = [E.compile_expr(e) for e in exprs]
    for _ in range(300):
        env = E.ContextEnv(
            {
                "data": {"a": rng.choice(pool), "b": rng.choice(pool)},
                "tables": {"t": {"1": rng.choice(pool)}},
            }
        )
        for c in compiled:
            E.normalise(c.evaluate(env))


def test_every_documented_error_code_is_listed():
    for code in ("parse", "unknown_function", "arity", "dice_not_allowed", "bad_path"):
        assert code in E.ERROR_CODES
