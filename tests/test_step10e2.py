"""Step 10e2 on Project 4: the reviewer's verdict of 13 December on 10e,
section 3, and the coordinator's steers.

Item 1  one rule for a percentage P4 writes about a change: the value's
        decimal form, rounded once to one place, half up, with no ".0" when
        whole; for a scale the change, for a set or a shift the rate itself;
Item 2  the echo writes a set rate as a percentage ("to 12.5%", not "0.12"),
        and (the coordinator's steer) a set amount as the base context does
        ("EUR 50,000", not "50000.00"); a shift's points stay;
Item 3  the base context writes its scale, its rates (a set, and as steered,
        a shift's two rates) and its margin by the same rule;
Item 4  the table cells write each rate by the same rule; and (the
        coordinator's steer) a scale over the whole horizon shows the value
        the engine applies, not the factor;
Steer C a schedule's count is written by the same rule ("2.5 new hires",
        not "2"), in the echo and the applied line;
Item 5  the figure list registers each value as written;
Item 6  no whole-percent, two-place or whole-number format is applied to a
        change's value in the shipped code; each one left is listed here,
        with its reason.

Item B, a change for some months only (the reviewer's scope ruling of 13
December, section 3), is in tests/test_step10e2b.py.

No test reaches the network or needs a key: a fake client plays the model.
"""

import inspect
import re
from dataclasses import replace
from decimal import Decimal

import pytest

from tests.test_step9 import (  # noqa: F401  (fixtures and helpers)
    PARSE, REQUEST, ROOT, SWI_PAGE, TEXT, Scripted, _ok, _page, _stand_in_key_accepted,
    base, cli, read,
)
from tests.test_step10 import (  # noqa: F401  (fixtures and helpers)
    EXAMPLE_SHA256, _no_flags, _single, _single_prompt, _three_case, _three_case_prompt,
)
from tests.test_step10e import SAMPLE_PROMPTS, _sha


def _change(target, op, value, periods="all"):
    if isinstance(value, dict):
        return {"target": target, "operation": op, "value_by_period": value}
    return {"target": target, "operation": op, "value": value, "periods": periods}


def _rows(base, change):
    """The assumptions table's rows for one change, as the app builds them,
    and the value the engine applied to the driver over the horizon."""
    from src.step5_scenario_engine import apply_changes
    from src.step6_explainer import build_assumptions_rows
    normalised, *_ = _single(base, change)
    model, _, context, _, _ = apply_changes(base, normalised)
    drivers = model["drivers_df"]
    applied = float(drivers.loc[drivers["line_item"] == change["target"],
                                "driver_value"].iloc[0])
    return build_assumptions_rows(context), applied


# =============================================================================
# Item 1: one rule
# =============================================================================

class Test10e2Item1OneRule:
    @pytest.mark.parametrize("rate, shown", [
        (0.125, "12.5%"), (0.065, "6.5%"), (0.12, "12%"), (0.135, "13.5%"),
        (0.06, "6%"), (0.418, "41.8%"), (0.42, "42%"), (1.5, "150%"),
        (-0.05, "-5%"), (0, "0%"), (-0.0001, "0%"), (0.0004, "0%"),
        # An exact half at the second decimal place: half up
        (0.1125, "11.3%"), (0.4125, "41.3%"), (0.0525, "5.3%"),
        # Just under a half: down
        (0.1124996, "11.2%"),
        # A Decimal is taken as it is
        (Decimal("0.0525"), "5.3%"), (Decimal("0.079999999999999992"), "8%")])
    def test_rate_percent(self, rate, shown):
        from src.step4_validator import rate_percent
        assert rate_percent(rate) == shown

    def test_the_float_trap(self):
        """0.1125 and 0.4125 are each a little under their decimal form in
        binary, so "{:.1%}" writes 11.2% and 41.2%. The rate is worked from
        its decimal form, so both are exact halves, and both go up."""
        from src.step4_validator import rate_percent
        assert ("{:.1%}".format(0.1125), "{:.1%}".format(0.4125)) == ("11.2%", "41.2%")
        assert (rate_percent(0.1125), rate_percent(0.4125)) == ("11.3%", "41.3%")

    def test_scale_and_rate_round_by_one_rule(self):
        """Both are worked from the value's decimal form and rounded by the
        one function, which is the only rounding in the module."""
        import src.step4_validator as validator
        source = inspect.getsource(validator)
        assert source.count(".quantize(") == 1 and source.count("ROUND_HALF_UP)") == 1
        for fn in (validator.scale_percent, validator.rate_percent):
            assert "_one_place(" in inspect.getsource(fn)
        for v in (0.875, 2 / 3, 0.8875, 1.125, 0.8):
            assert validator.scale_percent(v) == validator._one_place(
                abs(Decimal(str(v)) - 1) * 100)
        for v in (0.125, 0.065, 0.4125, 0.1124996):
            assert validator.rate_percent(v) == validator._one_place(
                Decimal(str(v)) * 100) + "%"


# =============================================================================
# Item 2: the echo
# =============================================================================

ECHO = [
    (("Revenue", "set_driver", 0.125),
     "You want to set the Revenue annual growth rate to 12.5%."),
    (("Revenue", "set_driver", 0.135),
     "You want to set the Revenue annual growth rate to 13.5%."),
    (("R&D Expense", "set_driver", 0.065),
     "You want to set the R&D Expense monthly growth rate to 6.5%."),
    (("COGS", "set_driver", 0.42), "You want to set COGS to 42%."),
    (("COGS", "set_driver", 0.4125), "You want to set COGS to 41.3%."),
    # The coordinator's steer: an amount as the base context writes it
    (("IT Infrastructure", "set_driver", 50000),
     "You want to set IT Infrastructure to EUR 50,000."),
    # A shift's points and amounts stay as they were
    (("Revenue", "shift_driver", 0.005),
     "You want to increase the Revenue annual growth rate by 0.5 percentage points."),
    (("COGS", "shift_driver", 0.01), "You want to increase COGS by 1.0 percentage points."),
    (("IT Infrastructure", "shift_driver", 500), "You want to add EUR 500 to IT Infrastructure."),
]


class Test10e2Item2TheEcho:
    @pytest.mark.parametrize("change, echo", ECHO, ids=[
        "revenue 0.125", "revenue 0.135", "r&d 0.065", "cogs 0.42", "cogs 0.4125",
        "it 50000", "revenue +0.005", "cogs +0.01", "it +500"])
    def test_the_echo(self, base, change, echo):
        from src.step4_validator import echo_back
        normalised, _, _, _, run = _single(base, _change(*change))
        assert echo_back(normalised) == echo
        assert _no_flags(echo, run) == []

    def test_a_rate_for_one_month(self, base):
        from src.step4_validator import echo_back
        normalised, *_ = _single(base, _change("R&D Expense", "set_driver",
                                               {"2026-08": 0.065}))
        assert echo_back(normalised) == ("You want to set the R&D Expense monthly growth "
                                         "rate to 6.5% for 2026-08.")

    def test_the_amount_is_registered_as_written(self, base):
        from src.checks import MONEY
        *_, run = _single(base, _change("IT Infrastructure", "set_driver", 50000))
        assert any(f.unit == MONEY and f.value == Decimal("50000") for f in run.figures)


# =============================================================================
# Item 3: the base context
# =============================================================================

# The verdict's four scales of Revenue: the factor, the percentage as
# written, the echo's verb and the base context's
SCALES = [(0.875, "12.5", "reduce", "reduces"), (2 / 3, "33.3", "reduce", "reduces"),
          (0.8, "20", "reduce", "reduces"), (1.125, "12.5", "increase", "increases")]
SET_REVENUE = ("The base plan assumes 12% annual growth for Revenue; this scenario sets "
               "it to 12.5%.")
SET_RD = ("The base assumes 6% monthly growth for R&D Expense; this scenario sets it "
          "to 6.5%.")


class Test10e2Item3TheBaseContext:
    @pytest.mark.parametrize("factor, shown, verb, verbs", SCALES,
                             ids=["0.875", "2/3", "0.8", "1.125"])
    def test_the_scale_gives_the_same_percentage_in_both_lines(self, base, factor, shown,
                                                                verb, verbs):
        change = _change("Revenue", "scale_driver", factor)
        _, _, _, context, run = _single(base, change)
        _, user = _single_prompt(base, change)
        parsed = "Parsed as: You want to {} Revenue by {} percent.".format(verb, shown)
        line = ("The base value for Revenue is scaled: this scenario {} it by {} "
                "percent.".format(verbs, shown))
        assert context == line
        assert user.count(parsed) == 1 and user.count(line) == 1
        assert _no_flags(parsed, run) == [] and _no_flags(line, run) == []

    def test_revenue_set_to_12_5(self, base):
        change = _change("Revenue", "set_driver", 0.125)
        _, _, _, context, run = _single(base, change)
        _, user = _single_prompt(base, change)
        assert context == SET_REVENUE and user.count(SET_REVENUE) == 1
        assert user.count("Parsed as: You want to set the Revenue annual growth rate "
                          "to 12.5%.") == 1
        assert _no_flags(SET_REVENUE, run) == []

    def test_r_and_d_set_to_6_5_and_the_two_rates_differ(self, base):
        change = _change("R&D Expense", "set_driver", 0.065)
        _, _, _, context, run = _single(base, change)
        _, user = _single_prompt(base, change)
        assert context == SET_RD and user.count(SET_RD) == 1
        assert re.findall(r"\d+(?:\.\d+)?%", context) == ["6%", "6.5%"]
        assert _no_flags(SET_RD, run) == []

    def test_a_margin(self, base):
        """0.4125 is an exact half: written 41.3%, as the check rounds its
        figure (the old "{:.1%}" wrote 41.2%, which the check flagged)."""
        _, _, _, context, run = _single(base, _change("COGS", "set_driver", 0.4125))
        assert context == ("The base assumes a 41.8% margin for COGS; this scenario sets "
                           "it to 41.3%.")
        assert _no_flags(context, run) == []

    @pytest.mark.parametrize("target, value, line", [
        ("Revenue", 0.005, "The base assumes 12% for Revenue; this scenario adds 0.5 "
                           "percentage points, bringing it to 12.5%."),
        ("R&D Expense", 0.005, "The base assumes 6% for R&D Expense; this scenario adds "
                               "0.5 percentage points, bringing it to 6.5%."),
        ("COGS", -0.01, "The base assumes 41.8% for COGS; this scenario subtracts 1.0 "
                        "percentage points, bringing it to 40.8%.")],
        ids=["revenue", "r&d", "cogs"])
    def test_a_shift_writes_its_two_rates_by_the_rule_and_its_points_as_before(
            self, base, target, value, line):
        """The coordinator's steer: a shift's rates are the rate itself."""
        _, _, _, context, run = _single(base, _change(target, "shift_driver", value))
        assert context == line
        assert _no_flags(line, run) == []

    def test_an_amount_is_written_as_before(self, base):
        _, _, _, context, _ = _single(base, _change("IT Infrastructure", "set_driver", 50000))
        assert context == ("The base assumes EUR 45,000 for IT Infrastructure; this "
                           "scenario sets it to EUR 50,000.")


# =============================================================================
# Item 4: the table cells
# =============================================================================

class Test10e2Item4TheCells:
    @pytest.mark.parametrize("change, cells", [
        (("Revenue", "set_driver", 0.125), ("12% YoY growth", "12.5% YoY growth")),
        (("R&D Expense", "set_driver", 0.065), ("6% MoM growth", "6.5% MoM growth")),
        (("Revenue", "shift_driver", 0.005), ("12% YoY growth", "12.5% YoY growth")),
        (("COGS", "set_driver", 0.4125), ("41.8% of revenue", "41.3% of revenue")),
        (("IT Infrastructure", "set_driver", 50000), ("EUR 45,000", "EUR 50,000"))],
        ids=["revenue 0.125", "r&d 0.065", "revenue +0.005", "cogs 0.4125", "it 50000"])
    def test_the_cells(self, base, change, cells):
        (row,), _ = _rows(base, _change(*change))
        assert (row["base"], row["scenario"]) == cells

    @pytest.mark.parametrize("change, cell", [
        (("Revenue", "set_driver", 0.125), "12.5% YoY growth"),
        (("R&D Expense", "set_driver", 0.065), "6.5% MoM growth")])
    def test_the_cell_as_a_text_gives_no_flag(self, base, change, cell):
        *_, run = _single(base, _change(*change))
        assert _no_flags(cell, run) == []


# The coordinator's steer: a scale over the whole horizon shows the value the
# engine applies. The factor, the cell, and whether the reviewer named it
SCALE_CELLS = [
    (("Revenue", "scale_driver", 0.875), "10.5% YoY growth"),
    (("Revenue", "scale_driver", 2 / 3), "8% YoY growth"),
    (("Revenue", "scale_driver", 1.125), "13.5% YoY growth"),
    (("R&D Expense", "scale_driver", 0.875), "5.3% MoM growth"),
    (("COGS", "scale_driver", 0.875), "36.6% of revenue"),
    (("IT Infrastructure", "scale_driver", 0.875), "EUR 39,375"),
]
SCALE_IDS = ["revenue 0.875", "revenue 2/3", "revenue 1.125", "r&d 0.875", "cogs 0.875",
             "it 0.875"]


class Test10e2Item4AScaleCell:
    @pytest.mark.parametrize("change, cell", SCALE_CELLS, ids=SCALE_IDS)
    def test_the_cell_is_the_value_the_engine_applies(self, base, change, cell):
        from config import LINE_ITEMS
        from src.step6_explainer import describe_driver_value
        target, _, factor = change
        (row,), applied = _rows(base, _change(*change))
        kind = LINE_ITEMS[target]
        assert row["scenario"] == describe_driver_value(kind, applied) == cell
        assert row["scenario"] != describe_driver_value(kind, factor)

    @pytest.mark.parametrize("change, cell", SCALE_CELLS[:4], ids=SCALE_IDS[:4])
    def test_the_cell_as_a_text_gives_no_flag(self, base, change, cell):
        *_, run = _single(base, _change(*change))
        assert _no_flags(cell, run) == []

    @pytest.mark.parametrize("change, value", [
        (("Revenue", "scale_driver", 0.875), Decimal("10.5")),
        (("R&D Expense", "scale_driver", 0.875), Decimal("5.3")),
        (("Revenue", "scale_driver", 2 / 3), Decimal("8"))], ids=SCALE_IDS[:1] + [
            "r&d 0.875", "revenue 2/3"])
    def test_the_figure_list_registers_the_cell_as_written(self, base, change, value):
        from src.checks import PERCENT
        *_, run = _single(base, _change(*change))
        assert any(f.unit == PERCENT and f.value == value and f.against is None
                   for f in run.figures)

    def test_worked_from_the_decimal_forms(self):
        """0.12 times 2/3 is 0.07999999999999999 in binary: the cell is
        worked from the two decimal forms."""
        from src.step4_validator import scenario_value
        ctx = {"operation": "scale_driver", "base_value": 0.12, "new_value": 2 / 3}
        assert scenario_value(ctx) == Decimal("0.12") * Decimal("0.6666666666666666")

    def test_a_scale_for_some_months_gives_each_month_its_applied_value(self):
        """Item B (tests/test_step10e2b.py): a scale for some months carries
        its factor, and a month's value is base times factor, as the engine
        applies it; for Revenue it is the base rate, since the engine scales
        those months' revenue, not the rate."""
        from src.step4_validator import scenario_value
        ctx = {"operation": "scale_driver", "driver_type": "growth_pct", "base_value": 0.06,
               "new_value": 0.875, "periods": ["2026-08", "2026-09"],
               "by_period": {"2026-08": 0.875, "2026-09": 0.9}}
        assert scenario_value(ctx) == Decimal("0.06") * Decimal("0.875")
        assert scenario_value(ctx, 0.9) == Decimal("0.06") * Decimal("0.9")
        revenue = dict(ctx, driver_type="seasonal_yoy", base_value=0.12)
        assert scenario_value(revenue) == scenario_value(revenue, 0.9) == 0.12

    def test_a_schedule_scale_has_no_cell(self, base):
        rows, _ = _rows(base, _change("Personnel Cost", "scale_schedule", 0.875))
        assert rows == []


# =============================================================================
# Steer C: a schedule's count
# =============================================================================

HIRES = "the hiring plan behind Personnel Cost"
CUSTOMERS = "the new-customer target behind Marketing Spend"
COUNTS = [
    (("Personnel Cost", "set_schedule", 2.5), 2.5,
     "set {} to 2.5 per period".format(HIRES), "set to 2.5 new hires"),
    (("Personnel Cost", "add_schedule", 1.5), None,
     "add 1.5 per period for {}".format(HIRES), "1.5 more new hires"),
    (("Personnel Cost", "set_schedule", 3.5), 3.5,
     "set {} to 3.5 per period".format(HIRES), "set to 3.5 new hires"),
    (("Personnel Cost", "add_schedule", -0.5), None,
     "remove 0.5 per period for {}".format(HIRES), "0.5 fewer new hires"),
    (("Marketing Spend", "set_schedule", 12.5), 12.5,
     "set {} to 12.5 per period".format(CUSTOMERS), "set to 12.5 new customers"),
    # Whole counts are written as before
    (("Personnel Cost", "set_schedule", 3), 3,
     "set {} to 3 per period".format(HIRES), "set to 3 new hires"),
    (("Personnel Cost", "set_schedule", 1), 1,
     "set {} to 1 per period".format(HIRES), "set to 1 new hire"),
    (("Personnel Cost", "add_schedule", -2), None,
     "remove 2 per period for {}".format(HIRES), "2 fewer new hires"),
    # More than one place: written to one, half up
    (("Personnel Cost", "set_schedule", 2.25), 2.25,
     "set {} to 2.3 per period".format(HIRES), "set to 2.3 new hires"),
]
COUNT_IDS = ["hires set 2.5", "hires add 1.5", "hires set 3.5", "hires remove 0.5",
             "customers set 12.5", "hires set 3", "hires set 1", "hires remove 2",
             "hires set 2.25"]


class Test10e2SteerCTheCount:
    @pytest.mark.parametrize("change, applied_value, echo, applied", COUNTS, ids=COUNT_IDS)
    def test_the_echo_and_the_applied_line(self, base, change, applied_value, echo,
                                           applied):
        from src.step4_validator import applied_lines, echo_back
        from src.step5_scenario_engine import apply_changes
        normalised, _, _, _, run = _single(base, _change(*change))
        assert echo_back(normalised) == "You want to {}.".format(echo)
        (line,) = applied_lines(normalised)
        assert ", {} in each forecast month.".format(applied) in line
        assert _no_flags(echo_back(normalised), run) == [] and _no_flags(line, run) == []
        if applied_value is not None:
            model, *_ = apply_changes(base, normalised)
            column = ("new_hires" if change[0] == "Personnel Cost"
                      else "target_new_customers")
            frame = model["headcount_df" if change[0] == "Personnel Cost" else "customer_df"]
            assert set(frame[column]) == {applied_value}

    @pytest.mark.parametrize("count, shown", [
        (3, "3"), (1, "1"), (2.5, "2.5"), (2.25, "2.3"), (2.35, "2.4"), (0.5, "0.5"),
        (12.5, "12.5"), (100, "100")])
    def test_count_shown(self, count, shown):
        from src.step4_validator import _one_place, count_shown
        assert count_shown(count) == shown == _one_place(Decimal(str(count)))

    def test_the_figure_list_registers_the_count_as_written(self, base):
        from src.checks import COUNT
        for change, value in ((("Personnel Cost", "set_schedule", 2.25), "2.3"),
                              (("Personnel Cost", "add_schedule", -0.5), "-0.5")):
            *_, run = _single(base, _change(*change))
            assert any(f.unit == COUNT and f.value == Decimal(value) for f in run.figures)


# =============================================================================
# Item 5: the figure list registers each value as written
# =============================================================================

class Test10e2Item5AsWritten:
    @pytest.mark.parametrize("change, values", [
        (("Revenue", "set_driver", 0.125), ("12", "12.5")),
        (("R&D Expense", "set_driver", 0.065), ("6", "6.5")),
        (("COGS", "set_driver", 0.4125), ("41.8", "41.3")),
        (("Revenue", "shift_driver", 0.005), ("12", "12.5"))],
        ids=["revenue 0.125", "r&d 0.065", "cogs 0.4125", "revenue +0.005"])
    def test_the_base_and_the_new_rate(self, base, change, values):
        from src.checks import PERCENT
        *_, run = _single(base, _change(*change))
        registered = {f.value for f in run.figures if f.unit == PERCENT}
        assert {Decimal(v) for v in values} <= registered

    def test_the_value_as_written_passes_where_the_figure_reads_otherwise(self, base):
        """0.1324996 is 13.24996 percent: the echo writes 13.2%, but the
        figure beside it (the float's percentage at four places, 13.25)
        reads as 13.3. The value as written is registered, so the echo's own
        figure is not flagged."""
        from src.step4_validator import echo_back
        assert round(0.1324996 * 100, 4) == 13.25
        normalised, _, _, context, run = _single(
            base, _change("Revenue", "set_driver", 0.1324996))
        echo = echo_back(normalised)
        assert echo.endswith("to 13.2%.") and context.endswith("sets it to 13.2%.")
        assert _no_flags(echo, run) == [] and _no_flags(context, run) == []
        unwritten = replace(run, figures=tuple(
            f for f in run.figures if f.value != Decimal("13.2")))
        assert [kind for kind, _, _ in _no_flags(echo, unwritten)] == ["numeric"]


# =============================================================================
# The done-when lines on the command line and the page
# =============================================================================

PARSE_SET = PARSE.replace('"target": "Marketing Spend", "operation": "scale_schedule", '
                          '"value": 0.8', '"target": "Revenue", "operation": "set_driver", '
                          '"value": 0.125')
ECHO_SET = "You want to set the Revenue annual growth rate to 12.5%."


class Test10e2OnBothPaths:
    def test_on_the_command_line(self, cli, capsys):
        assert PARSE_SET != PARSE
        stdout, _, client = cli("single", [_ok(PARSE_SET), _ok(TEXT)], capsys)
        assert ECHO_SET in stdout
        sent = client.requests[1]["messages"][0]["content"]
        assert ECHO_SET in sent and SET_REVENUE in sent

    def test_on_the_page(self, monkeypatch):
        client = Scripted([_ok(PARSE_SET), _ok(TEXT)])
        at = _page(SWI_PAGE, client, monkeypatch)
        next(t for t in at.text_input if t.label == "Your what-if").input(REQUEST)
        next(b for b in at.button if b.label == "Interpret this").click().run()
        assert not at.exception
        cards = [m.value for m in at.markdown if "The model understood:</b>" in m.value]
        assert len(cards) == 1 and cards[0].endswith("<br>{}</div>".format(ECHO_SET))
        next(b for b in at.button if b.label == "Confirm and run").click().run()
        assert not at.exception
        sent = client.requests[1]["messages"][0]["content"]
        assert ECHO_SET in sent and SET_REVENUE in sent
        (row,) = at.session_state["result"]["assumption_rows"]
        assert (row["base"], row["scenario"]) == ("12% YoY growth", "12.5% YoY growth")


# =============================================================================
# Unchanged: the sample prompts and the stored examples
# =============================================================================

class Test10e2Unchanged:
    def test_the_sample_prompts_are_unchanged(self, base):
        system, user = _single_prompt(base)
        rows, spreads, _ = _three_case(base)
        system3, user3 = _three_case_prompt(rows, spreads)
        assert {"single system": _sha(system), "single user": _sha(user),
                "three-case system": _sha(system3),
                "three-case user": _sha(user3)} == SAMPLE_PROMPTS

    def test_the_stored_examples_are_unchanged(self):
        from src.hashing import file_sha256
        lib = ROOT / "streamlit_app" / "lib"
        for name, digest in EXAMPLE_SHA256.items():
            assert file_sha256(lib / name) == digest, name


# =============================================================================
# Item 6: the formats left
# =============================================================================

# A format field in braces, its name (if any) then its spec: "{:.0%}",
# "{fix:.2f}", "{:+,.0f}"; the spec holds no space, quote or bracket
SPEC = re.compile(r"\{[\w.]*:([^{}\s\"'()\[\]]*)\}")
# Every whole-percent, two-place or whole-number (not money) format left in
# the shipped code, by file and line, and why it stays. Money is written to
# the whole euro with a thousands separator ("{:,.0f}"), as the prompts give
# it and the check registers it (Step 9h), and is not listed.
LEFT = {
    # Three-case values: the spread's case values, gaps and basis, as the
    # three-case prompt, the page and the stored example write them; the
    # three-case prompt's SHA-256 is pinned unchanged. Not a confirmed change.
    ("main.py", 'return "{:.2f}x".format(value)'):
        "a three-case case value of a schedule driver (its factor), command line",
    ("main.py", 'return "{:.2%}".format(value)'):
        "a three-case case value of a rate, command line",
    ("src/step6_explainer.py", 'return "{:.2f}x".format(value)'):
        "a three-case case value of a schedule driver (its factor), PDF",
    ("src/step6_explainer.py", 'return "{:.2%}".format(value)'):
        "a three-case case value of a rate, PDF",
    ("src/step6_explainer.py", 'return "{:.2f} points".format(abs(gap) * 100)'):
        "a three-case spread's gap, in the three-case prompt",
    ("src/step7_scenario_spread.py",
     '"basis": ("one historical standard deviation ({:.2%}) either side of "'):
        "the three-case spread's basis, from history",
    ("streamlit_app/views/three_case.py", '_parts.append("{} +/-{:.2f}x".format(li, _spread))'):
        "the three-case page's spread of a schedule driver",
    ("streamlit_app/views/three_case.py", '_parts.append("{} +/-{:.2%}".format(li, _spread))'):
        "the three-case page's spread of a rate",
    # Python's own rounded "about", not a change's value
    ("src/step6_explainer.py",
     't.append("The downside is about {:.0%} of the upside in size, so the "'):
        "the three-case skew, an 'about' Python rounds",
    ("src/step6_explainer.py",
     't.append("The upside exceeds the downside by roughly {:.0%}.".format(1 / skew))'):
        "the three-case skew, a 'roughly' Python rounds",
    ("src/step6_explainer.py",
     '"about {:.0f} times larger, because the cost base is largely fixed.".format('):
        "the takeaways' operating leverage, an 'about' Python rounds",
    # The run's cost, not a change
    ("streamlit_app/lib/cost.py", 'eur_str = "about EUR {:.2f}".format(c["eur"])'):
        "the run's estimated cost in euros",
    ("streamlit_app/lib/cost.py", 'usd_str = "about USD {:.2f}".format(c["usd"])'):
        "the run's estimated cost in US dollars",
    ("streamlit_app/lib/cost.py",
     '"({} at an assumed {:.2f} USD/EUR). This is an estimate; your actual "'):
        "the assumed exchange rate",
    # A clarification, before any change is confirmed
    ("src/step4_validator.py",
     '"the allowed range. Did you mean {fix:.2f}? (Enter the factor, not "'):
        "a suggested factor in a clarification for an out-of-range schedule scale",
    # A schedule shift's months: whole by validation, so written exactly
    ("src/step4_validator.py", 'return "shift {} by {:.0f} month(s) {}".format(t, abs(v), when)'):
        "a schedule shift, whole months by validation",
}


def _formats_left():
    """Each line of the shipped code holding a whole-percent, two-place or
    whole-number (not money) format: (file, the line), with a count."""
    places = [ROOT / "main.py", ROOT / "review.py", ROOT / "config.py"]
    places += [path for folder in ("src", "streamlit_app", "scripts")
               for path in sorted((ROOT / folder).rglob("*.py"))]
    found = {}
    for path in places:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            for match in SPEC.finditer(line):
                spec, after = match.group(1), line[match.end():]
                whole_percent = spec.endswith(".0%") or (
                    spec.endswith(".0f") and after.startswith(("%", " percent")))
                two_place = spec.endswith((".2f", ".2%"))
                whole_number = spec.endswith(".0f") and "," not in spec
                if whole_percent or two_place or whole_number:
                    key = (path.relative_to(ROOT).as_posix(), line.strip())
                    found[key] = found.get(key, 0) + 1
                    break
    return found


class Test10e2Item6TheFormatsLeft:
    def test_each_format_left_is_listed_with_its_reason(self):
        found = _formats_left()
        assert set(found) == set(LEFT)
        assert all(count == 1 for count in found.values())
        assert all(LEFT.values())

    def test_none_is_in_a_function_that_writes_a_changes_rate_or_scale(self):
        """The functions that write a change's rate or scale hold no
        percent or two-place format; their only formats are money to the
        whole euro, a shift's points to one place, and in the per-month
        table a set's or a shift's value as typed ("{:g}", in the driver's
        own units)."""
        import src.step4_validator as validator
        import src.step6_explainer as explainer
        from streamlit_app.lib import permonth_table
        for fn in (explainer.describe_base_change, explainer.describe_driver_value,
                   explainer.build_assumptions_rows, permonth_table._to_display,
                   validator.scale_percent, validator.rate_percent,
                   validator.scenario_value):
            specs = set(SPEC.findall(inspect.getsource(fn)))
            assert specs <= {",.0f", ".1f", "g", "+g"}, (fn.__name__, specs)
        specs = set(SPEC.findall(inspect.getsource(validator._echo_one)))
        assert specs <= {",.0f", ".1f", ".0f"}

    @pytest.mark.parametrize("factor, shown", [
        (0.875, "-12.5%"), (1.125, "+12.5%"), (2 / 3, "-33.3%"), (0.8, "-20%"),
        (1.05, "+5%"), (1, "+0%")])
    def test_the_per_month_table_writes_a_scale_as_the_echo_does(self, factor, shown):
        """Found by the search: the page's per-month table wrote a scale as
        "{:+.0f}%", so 0.875 showed "-12%" beside the echo's "12.5 percent".
        Unchanged, a month keeps its value; read back, it gives the factor."""
        import pandas as pd
        from streamlit_app.lib.permonth_table import (
            _from_display, _rebuild_normalised_from_table, _to_display)
        assert _to_display("scale_driver", factor) == shown
        value, error = _from_display("scale_driver", shown)
        assert error is None and abs(value - factor) < 5e-4
        original = {"2026-08": factor}
        normalised = [{"target": "Revenue", "operation": "scale_driver", "value": None,
                       "driver_type": "seasonal_yoy", "value_by_period": dict(original),
                       "periods": ["2026-08"]}]
        edited = pd.DataFrame([{"Month": "2026-08", "Change": shown}])
        rebuilt, errors = _rebuild_normalised_from_table(
            normalised, 0, "scale_driver", edited, original)
        assert not errors and rebuilt[0]["value_by_period"] == original


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10e2.py").read_text(encoding="utf-8")
