"""Step 10e2, item B, on Project 4: a change for some months only (the
reviewer's ruling of 13 December on 10e2's scope, section 3).

The fix is in the context the engine hands to the words, not in the
forecast: a set carries its value, a shift the base plus the shift, a scale
its factor, for each month named. The base context names the months and
gives each month's applied value; the table cell gives the base value, then
each month's.

Done when (the ruling's own list):
B1  each case gives the same base context and the same cell, whether it is
    requested as value_by_period or as a list of months, with the ruled
    values;
B2  no flags on the echo or on the base context line, repeated as a text;
B3  the forecast is unchanged: every line, every month, equals c43f387's,
    pinned in tests/step10e2b_forecast_c43f387.json;
B4  the sample prompts' four SHA-256s and both stored examples are
    unchanged.

No test reaches the network or needs a key: a fake client plays the model.
"""

import json
import re

import pytest

from tests.test_step9 import (  # noqa: F401  (fixtures and helpers)
    PARSE, REQUEST, ROOT, SWI_PAGE, TEXT, Scripted, _ok, _page, _stand_in_key_accepted,
    base, cli, read,
)
from tests.test_step10 import (  # noqa: F401  (fixtures and helpers)
    EXAMPLE_SHA256, _quiet, _single_prompt, _three_case, _three_case_prompt,
)
from tests.test_step10e import SAMPLE_PROMPTS, _sha

AUG, SEP, OCT = "2026-08", "2026-09", "2026-10"
RD = "R&D Expense"
IT = "IT Infrastructure"
RD_HEAD = "The base plan assumes 6% monthly growth for R&D Expense; "
COGS_HEAD = "The base assumes a 41.8% margin for COGS; "
REVENUE_HEAD = "The base plan assumes 12% annual growth for Revenue; "
IT_HEAD = "The base assumes EUR 45,000 for IT Infrastructure; "

# (case, target, operation, value by month, base context line, scenario cell)
CASES = [
    # The reviewer's four cases, for 2026-08 (the ruling, section 3)
    ("ruled, R&D +0.5 points", RD, "shift_driver", {AUG: 0.005},
     RD_HEAD + "in 2026-08 this scenario adds 0.5 percentage points, bringing it to "
               "6.5% that month.",
     "6% MoM growth; 2026-08: 6.5%"),
    ("ruled, R&D x 0.875", RD, "scale_driver", {AUG: 0.875},
     RD_HEAD + "in 2026-08 this scenario reduces it by 12.5 percent, to 5.3% that month.",
     "6% MoM growth; 2026-08: 5.3%"),
    ("ruled, COGS x 0.875", "COGS", "scale_driver", {AUG: 0.875},
     COGS_HEAD + "in 2026-08 this scenario reduces it by 12.5 percent, to 36.6% that month.",
     "41.8% of revenue; 2026-08: 36.6%"),
    ("ruled, Revenue x 0.875", "Revenue", "scale_driver", {AUG: 0.875},
     REVENUE_HEAD + "in 2026-08 this scenario reduces that month's revenue by 12.5 percent.",
     "12% YoY growth; 2026-08: revenue 12.5 percent lower"),
    # Several months: one range where the value is the same in three months
    # or more in a row, any others listed
    ("several, R&D x 0.875 in three months", RD, "scale_driver",
     {AUG: 0.875, SEP: 0.875, OCT: 0.875},
     RD_HEAD + "in 2026-08 to 2026-10 this scenario reduces it by 12.5 percent, to 5.3% "
               "in each of those months.",
     "6% MoM growth; 2026-08 to 2026-10: 5.3%"),
    ("several, COGS x 0.875 in two months apart", "COGS", "scale_driver",
     {AUG: 0.875, OCT: 0.875},
     COGS_HEAD + "in 2026-08 and 2026-10 this scenario reduces it by 12.5 percent, to "
                 "36.6% in each of those months.",
     "41.8% of revenue; 2026-08 and 2026-10: 36.6%"),
    ("several, R&D +0.5 points then +1 point", RD, "shift_driver",
     {AUG: 0.005, SEP: 0.01},
     RD_HEAD + "in 2026-08 this scenario adds 0.5 percentage points, bringing it to "
               "6.5% that month; in 2026-09 this scenario adds 1.0 percentage points, "
               "bringing it to 7% that month.",
     "6% MoM growth; 2026-08: 6.5%; 2026-09: 7%"),
    ("several, Revenue x 0.875 twice then x 1.05", "Revenue", "scale_driver",
     {AUG: 0.875, SEP: 0.875, OCT: 1.05},
     REVENUE_HEAD + "in 2026-08 and 2026-09 this scenario reduces each of those months' "
                    "revenue by 12.5 percent; in 2026-10 this scenario increases that "
                    "month's revenue by 5 percent.",
     "12% YoY growth; 2026-08 and 2026-09: revenue 12.5 percent lower; "
     "2026-10: revenue 5 percent higher"),
    # A set, a shift down, a margin's shift and a fixed amount
    ("more, R&D set to 5%", RD, "set_driver", {AUG: 0.05},
     RD_HEAD + "in 2026-08 this scenario sets it to 5% that month.",
     "6% MoM growth; 2026-08: 5%"),
    ("more, R&D -0.5 points", RD, "shift_driver", {AUG: -0.005},
     RD_HEAD + "in 2026-08 this scenario subtracts 0.5 percentage points, bringing it "
               "to 5.5% that month.",
     "6% MoM growth; 2026-08: 5.5%"),
    ("more, COGS +0.5 points", "COGS", "shift_driver", {AUG: 0.005},
     COGS_HEAD + "in 2026-08 this scenario adds 0.5 percentage points, bringing it to "
                 "42.3% that month.",
     "41.8% of revenue; 2026-08: 42.3%"),
    ("more, IT +EUR 500", IT, "shift_driver", {AUG: 500.0},
     IT_HEAD + "in 2026-08 this scenario adds EUR 500, bringing it to EUR 45,500 that month.",
     "EUR 45,000; 2026-08: EUR 45,500"),
    ("more, IT x 0.875", IT, "scale_driver", {AUG: 0.875},
     IT_HEAD + "in 2026-08 this scenario reduces it by 12.5 percent, to EUR 39,375 that "
               "month.",
     "EUR 45,000; 2026-08: EUR 39,375"),
]
BY_CASE = {c[0]: c for c in CASES}


def _requests():
    """Each case as a list of months (where every month has one value) and
    as value_by_period: {(case, way): change}."""
    out = {}
    for case, target, op, values, _, _ in CASES:
        if len(set(values.values())) == 1:
            out[(case, "a list of months")] = {
                "target": target, "operation": op,
                "value": next(iter(values.values())), "periods": sorted(values)}
        out[(case, "value_by_period")] = {
            "target": target, "operation": op, "value_by_period": dict(values)}
    return out


REQUESTS = _requests()
KEYS = list(REQUESTS)


def _id(key):
    return "{} | {}".format(*key)


def table(pnl):
    """A P&L as plain rows, every line and every column, for the pin."""
    return [{column: (row[column] if column == "line" else float(row[column]))
             for column in pnl.columns} for _, row in pnl.iterrows()]


_RUNS = {}


def run_of(base, key):
    """One request through the validator and the engine, as the app runs
    it, once per session: a dict of the normalised changes, the base
    context, the overrides, both P&Ls and the run's figures and labels."""
    if key not in _RUNS:
        from src import figures
        from src.step4_validator import validate_change
        from src.step5_scenario_engine import apply_changes, compute_deltas, run_forecast
        from src.step6_explainer import build_monthly_rows
        periods = base["forecast_periods"]
        status, reason, norm = validate_change(REQUESTS[key], periods)
        assert status == "OK", reason
        model, _, context, po, vo = apply_changes(base, [norm])
        if "base" not in _RUNS:
            _RUNS["base"] = _quiet(run_forecast, base)
        base_pnl = _RUNS["base"]
        scenario = _quiet(run_forecast, model, po, vo)
        _RUNS[key] = {
            "normalised": [norm], "context": context, "po": po, "vo": vo,
            "base": base_pnl, "scenario": scenario,
            "run": figures.single(compute_deltas(base_pnl, scenario), base_context=context,
                                  changes=[norm],
                                  monthly=build_monthly_rows(base_pnl, scenario, periods),
                                  periods=periods)}
    return _RUNS[key]


# =============================================================================
# B1: the base context and the cell, the same both ways
# =============================================================================

class TestB1TheWords:
    @pytest.mark.parametrize("key", KEYS, ids=_id)
    def test_the_base_context_line(self, base, key):
        from src.step6_explainer import build_base_context_text
        line = BY_CASE[key[0]][4]
        assert build_base_context_text(run_of(base, key)["context"]) == line

    @pytest.mark.parametrize("key", KEYS, ids=_id)
    def test_the_cell(self, base, key):
        from src.step6_explainer import build_assumptions_rows, describe_driver_value
        case, target, _, _, _, cell = BY_CASE[key[0]]
        context = run_of(base, key)["context"]
        (row,) = build_assumptions_rows(context)
        assert row == {"line": target,
                       "base": describe_driver_value(context[0]["driver_type"],
                                                     context[0]["base_value"]),
                       "scenario": cell}
        assert cell.startswith(row["base"] + "; ")

    @pytest.mark.parametrize("case", [c for c, way in KEYS if way == "a list of months"])
    def test_both_ways_give_the_same_words(self, base, case):
        from src.step6_explainer import build_assumptions_rows, build_base_context_text
        said = []
        for way in ("a list of months", "value_by_period"):
            context = run_of(base, (case, way))["context"]
            said.append((build_base_context_text(context), build_assumptions_rows(context)))
        assert said[0] == said[1]

    @pytest.mark.parametrize("key", KEYS, ids=_id)
    def test_each_month_value_is_what_the_engine_applied(self, base, key):
        """The cell's values, month by month, are the engine's overrides:
        a rate or an amount as written, or for Revenue, the month's amount
        against the base month's, as a scale."""
        from config import CURRENCY_CODE
        from src.step4_validator import rate_percent, scale_percent
        from src.step6_explainer import build_assumptions_rows
        case, target, _, values, _, _ = BY_CASE[key[0]]
        done = run_of(base, key)
        (row,) = build_assumptions_rows(done["context"])
        shown = re.findall(r"\d{4}-\d{2}: ([^;]+)", row["scenario"])
        if target == "Revenue":
            month = done["base"].set_index("line").loc["Revenue"]
            factors = [done["vo"][(target, p)] / month[p] for p in sorted(values)]
            applied = ["revenue {} percent {}".format(
                scale_percent(f), "higher" if f > 1 else "lower") for f in factors]
        elif target == IT:
            applied = ["{} {:,.0f}".format(CURRENCY_CODE, done["po"][(target, p)])
                       for p in sorted(values)]
        else:
            applied = [rate_percent(done["po"][(target, p)]) for p in sorted(values)]
        assert set(shown) == set(applied)

    def test_the_ruled_values(self, base):
        """The values and months the ruling fixes, as the words write them."""
        from src.step6_explainer import build_base_context_text
        for case, written in (
                ("ruled, R&D +0.5 points", ("in 2026-08", "0.5 percentage points", "6.5%")),
                ("ruled, R&D x 0.875", ("in 2026-08", "12.5 percent", "5.3%")),
                ("ruled, COGS x 0.875", ("in 2026-08", "12.5 percent", "36.6%")),
                ("ruled, Revenue x 0.875", ("in 2026-08", "12.5 percent"))):
            for way in ("a list of months", "value_by_period"):
                line = build_base_context_text(run_of(base, (case, way))["context"])
                assert all(w in line for w in written), (case, way, line)
                assert "95 percent" not in line and "88%" not in line


class TestB1TheMonths:
    @pytest.mark.parametrize("months, said", [
        ([AUG], "2026-08"),
        ([AUG, SEP], "2026-08 and 2026-09"),
        ([AUG, SEP, OCT], "2026-08 to 2026-10"),
        ([AUG, OCT], "2026-08 and 2026-10"),
        (["2026-07", AUG, OCT], "2026-07, 2026-08 and 2026-10"),
        (["2026-12", "2027-01", "2027-02"], "2026-12 to 2027-02")])
    def test_months_text(self, months, said):
        from src.step6_explainer import months_text
        assert months_text(months) == said

    def test_month_groups_keep_month_order(self):
        from src.step6_explainer import month_groups
        ctx = {"periods": [OCT, AUG, SEP], "new_value": 0.065,
               "by_period": {OCT: 0.065, AUG: 0.065, SEP: 0.07}}
        assert month_groups(ctx) == [(0.065, [AUG, OCT]), (0.07, [SEP])]

    def test_the_context_carries_each_month_in_order(self, base):
        done = run_of(base, ("several, R&D +0.5 points then +1 point", "value_by_period"))
        (ctx,) = done["context"]
        assert list(ctx["by_period"]) == [AUG, SEP]
        assert ctx["by_period"] == {AUG: 0.06 + 0.005, SEP: 0.06 + 0.01}
        assert ctx["new_value"] == 0.06 + 0.005

    def test_a_whole_horizon_change_names_no_month(self, base):
        """Item 3's line (src/step6_explainer.py describe_base_change), with
        no month and no month's value in the context."""
        from src.step6_explainer import build_base_context_text
        from src.step5_scenario_engine import apply_changes
        from src.step4_validator import validate_change
        _, _, norm = validate_change({"target": RD, "operation": "shift_driver",
                                      "value": 0.005, "periods": "all"},
                                     base["forecast_periods"])
        _, _, context, _, _ = apply_changes(base, [norm])
        assert "by_period" not in context[0]
        assert build_base_context_text(context) == (
            "The base assumes 6% for R&D Expense; this scenario adds 0.5 percentage points, "
            "bringing it to 6.5%.")


# =============================================================================
# B2: no flags
# =============================================================================

# The echo's own words for a growth rate set lower or cut ("the R&D Expense
# monthly growth rate"), as at c43f387 and as over the whole horizon: the
# check reads "growth" beside R&D Expense as a rise. Not one of the ruled
# cases, and the echo's words are not changed by B: noticed in the handback.
ECHO_KNOWN = {
    "more, R&D set to 5%": [("direction", "growth", RD)],
    "more, R&D -0.5 points": [("direction", "growth", RD)],
}


class TestB2NoFlags:
    @pytest.mark.parametrize("key", KEYS, ids=_id)
    def test_none_on_the_echo(self, base, key):
        from src import figures
        from src.step4_validator import echo_back
        done = run_of(base, key)
        flags = [(f.kind, f.text, f.figure)
                 for f in figures.check(echo_back(done["normalised"]), done["run"])]
        assert flags == ECHO_KNOWN.get(key[0], [])

    @pytest.mark.parametrize("key", KEYS, ids=_id)
    def test_none_on_the_base_context_line_repeated(self, base, key):
        from src import figures
        from src.step6_explainer import build_base_context_text
        done = run_of(base, key)
        line = build_base_context_text(done["context"])
        assert [(f.kind, f.text, f.figure) for f in figures.check(line, done["run"])] == []

    def test_the_ruled_echoes_hold_the_right_figures(self, base):
        from src.step4_validator import echo_back
        for case, said in (
                ("ruled, R&D +0.5 points", "by 0.5 percentage points for 2026-08"),
                ("ruled, R&D x 0.875", "reduce R&D Expense by 12.5 percent for 2026-08"),
                ("ruled, COGS x 0.875", "reduce COGS by 12.5 percent for 2026-08"),
                ("ruled, Revenue x 0.875", "reduce Revenue by 12.5 percent for 2026-08")):
            for way in ("a list of months", "value_by_period"):
                assert said in echo_back(run_of(base, (case, way))["normalised"])


# =============================================================================
# B3: the forecast is unchanged
# =============================================================================

PIN = ROOT / "tests" / "step10e2b_forecast_c43f387.json"
# A millionth of a euro: the pin was made on Windows, and another platform's
# maths library may differ in the last bit of a float. Every value printed or
# checked is to the cent or coarser.
TOLERANCE = 1e-6


def _same(got, pinned):
    assert [r["line"] for r in got] == [r["line"] for r in pinned]
    for g, p in zip(got, pinned):
        assert list(g) == list(p)
        for column in g:
            if column != "line":
                assert abs(g[column] - p[column]) <= TOLERANCE, (g["line"], column)


class TestB3TheForecast:
    def test_the_pin(self):
        pin = json.loads(PIN.read_text(encoding="ascii"))
        assert pin["made at"] == "c43f387"
        assert sorted(pin["requests"]) == sorted(_id(k) for k in KEYS)

    def test_the_base_is_unchanged(self, base):
        pin = json.loads(PIN.read_text(encoding="ascii"))
        _same(table(run_of(base, KEYS[0])["base"]), pin["base"])

    @pytest.mark.parametrize("key", KEYS, ids=_id)
    def test_every_line_every_month_is_unchanged(self, base, key):
        pin = json.loads(PIN.read_text(encoding="ascii"))
        _same(table(run_of(base, key)["scenario"]), pin["requests"][_id(key)])

    @pytest.mark.parametrize("key", KEYS, ids=_id)
    def test_the_forecast_runs_on_the_months_named(self, base, key):
        """The engine overrides the months named, and no other: a Revenue
        month's amount, any other line's driver value."""
        done = run_of(base, key)
        months = sorted(REQUESTS[key].get("value_by_period") or REQUESTS[key]["periods"])
        revenue = BY_CASE[key[0]][1] == "Revenue"
        assert sorted(p for _, p in done["vo" if revenue else "po"]) == months
        assert not done["po" if revenue else "vo"]


# =============================================================================
# B4: nothing else changes; and both paths
# =============================================================================

PARSE_B = PARSE.replace('"target": "Marketing Spend", "operation": "scale_schedule", '
                        '"value": 0.8, "periods": "all"',
                        '"target": "R&D Expense", "operation": "scale_driver", '
                        '"value": 0.875, "periods": ["2026-08"]')
LINE_B = BY_CASE["ruled, R&D x 0.875"][4]


class TestB4Unchanged:
    def test_the_sample_prompts_are_unchanged(self, base):
        system, user = _single_prompt(base)
        rows, spreads, _ = _three_case(base)
        system3, user3 = _three_case_prompt(rows, spreads)
        assert {"single system": _sha(system), "single user": _sha(user),
                "three-case system": _sha(system3),
                "three-case user": _sha(user3)} == SAMPLE_PROMPTS

    def test_the_stored_examples_are_unchanged(self):
        import hashlib
        for name, digest in EXAMPLE_SHA256.items():
            data = (ROOT / "streamlit_app" / "lib" / name).read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest, name


class TestB4OnBothPaths:
    def test_on_the_command_line(self, cli, capsys):
        assert PARSE_B != PARSE
        _, _, client = cli("single", [_ok(PARSE_B), _ok(TEXT)], capsys)
        sent = client.requests[1]["messages"][0]["content"]
        assert LINE_B in sent and "95 percent" not in sent

    def test_on_the_page(self, monkeypatch):
        client = Scripted([_ok(PARSE_B), _ok(TEXT)])
        at = _page(SWI_PAGE, client, monkeypatch)
        next(t for t in at.text_input if t.label == "Your what-if").input(REQUEST)
        next(b for b in at.button if b.label == "Interpret this").click().run()
        assert not at.exception
        next(b for b in at.button if b.label == "Confirm and run").click().run()
        assert not at.exception
        sent = client.requests[1]["messages"][0]["content"]
        assert LINE_B in sent and "95 percent" not in sent
        (row,) = at.session_state["result"]["assumption_rows"]
        assert (row["base"], row["scenario"]) == ("6% MoM growth", "6% MoM growth; 2026-08: 5.3%")


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10e2b.py").read_text(encoding="utf-8")

    def test_the_pin_is_ascii_with_lf(self):
        data = PIN.read_bytes()
        assert data.decode("ascii") and b"\r" not in data and data.endswith(b"\n")
