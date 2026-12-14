# =============================================================================
# src/figures.py: the figures a run's explanation is checked against (Step 9b)
# =============================================================================
# The figure check (src/checks.py, P7's check, copied byte for byte) reads the
# digits, units, signs and direction words in a model's text and flags any
# that the figures Python computed do not support. It flags for the reviewer:
# it never blocks and never changes a sentence.
#
# This module builds those figures for one run, from the run's computed
# values only, never from the model's text:
# - a single what-if: every P&L line's base and scenario over the horizon,
#   and its change against the base forecast (a variance, with the line's
#   polarity: a cost that falls is favourable), by month and by quarter where
#   the page shows them; the drivers the change moved, before and after; the
#   confirmed change to a hiring or customer schedule; and the operating
#   leverage the takeaways state;
# - a three-case run: every line's base and three cases, each case's change
#   against the base, the EBIT range, downside, upside, spread and skew the
#   takeaways state, each driver's three case values and how far apart they
#   sit, and the EBIT by month for each case;
# - the figures Step 10a adds to the prompts: a three-case run's range for
#   Revenue as for EBIT, and how much larger the upside or the downside is
#   (each worked from the run's exact values), and a schedule driver's
#   spread as a percentage of its schedule;
# - since Step 10e, a scale's percentage as the echo and the applied line
#   write it, to one decimal place; since Step 10e2, also each rate a change
#   names (the base and the new, and for a scale the rate it gives; for a
#   change for some months, each month's), as the echo, the base context and
#   the table cell write it, and a schedule's count as the echo and the
#   applied line write it.
#
# The parse is not checked, and the request is not a figure: a schedule
# change belongs to the schedule ("new customers", "hires"), so a text that
# says Marketing Spend fell by the 20 percent asked of new customers is
# flagged, because the fixed campaign spend did not move (Step 9f).
#
# Each line's figures carry every name the app shows for that line, plus the
# short forms the stored examples use ("EBIT", "marketing spend", "R&D"). No
# name is an ordinary short word: the check matches names in any case, so a
# figure named "IT" would bind to the pronoun "it". IT Infrastructure is
# named in full only.
#
# The labels (the entity's name, the period and quarter names) are masked
# before the check reads a text, so their digits are never read as figures.
# =============================================================================

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from config import (
    CURRENCY_CODE, DEFAULT_ENTITY, EBIT_LABEL, LINE_ITEMS, SCHEDULE_DRIVER_TYPES,
)
from src.checks import COUNT, MONEY, PERCENT, POINTS, Figure, Flag, check_text
from src.hashing import file_sha256

CHECKS_FILE = Path(__file__).with_name("checks.py")

# Words the check would match in ordinary prose: no figure may be named one
SHORT_WORDS = ("a", "an", "as", "at", "by", "in", "is", "it", "of", "on", "or",
               "the", "to")

# The names each P&L line goes by: the name the app shows, then the short
# forms the stored examples use
LINE_NAMES = {
    "Revenue": ("Revenue",),
    "COGS": ("COGS",),
    "Gross Profit": ("Gross Profit", "gross margin"),
    "Personnel Cost": ("Personnel Cost", "personnel", "headcount"),
    "Marketing Spend": ("Marketing Spend", "marketing"),
    "IT Infrastructure": ("IT Infrastructure",),
    "R&D Expense": ("R&D Expense", "R&D"),
    "Total OpEx": ("Total OpEx", "OpEx", "operating expenses"),
    EBIT_LABEL: (EBIT_LABEL, "EBIT", "operating profit"),
}
# The schedules behind the two schedule drivers: a change to one is a change
# to the schedule, not to the line's spend. The prompts and the echo name
# them "the hiring plan behind Personnel Cost" and "the new-customer target
# behind Marketing Spend" (Step 10a); the check reads the longest name
# first, so the line's name inside the phrase is read as the schedule's.
SCHEDULE_NAMES = {
    "Personnel Cost": ("hiring plan behind Personnel Cost", "hiring plan", "new hires",
                       "hires", "hiring"),
    "Marketing Spend": ("new-customer target behind Marketing Spend",
                        "new-customer target", "new customers", "target customers",
                        "customers"),
}
# A rise is bad news on a cost line, good news on every other line
COST_LINES = frozenset(("COGS", "Personnel Cost", "Marketing Spend",
                        "IT Infrastructure", "R&D Expense", "Total OpEx"))
# The base forecast is what a scenario's change is measured against
AGAINST = "forecast"
CASES = ("Pessimistic", "Realistic", "Optimistic")

NOTHING_TO_FLAG = "The figure check found nothing to flag."
BOX_TITLE = "Figures and words to check"


@dataclass(frozen=True)
class RunFigures:
    """The figures and labels one run's text is checked against."""
    figures: tuple
    labels: tuple
    currency: str = CURRENCY_CODE


def _dec(value, places) -> Decimal:
    return Decimal(str(round(float(value), places)))


# A money figure as the prompt writes it (Step 9h). The prompts give each
# amount with Python's own formatting ("{:,.0f}" and "{:+,.0f}" in
# src/step6_explainer.py), which rounds half to even; the check rounds a
# figure half up at the precision written. The two differ only at an exact
# half (1,234.50 is written "1,234"), so there a money figure is also
# registered at the value the prompt shows. The check itself is unchanged.
PROMPT_MONEY_FORMAT = ".0f"


def _values(value, unit, places):
    """The values a figure is registered at: its own, to places; for money,
    also the value the prompt writes it at, where the check's own rounding of
    the first would not give that value."""
    own = _dec(value, places)
    if unit != MONEY:
        return (own,)
    shown = Decimal(format(float(value), PROMPT_MONEY_FORMAT))
    if own.quantize(shown, rounding=ROUND_HALF_UP) == shown:
        return (own,)
    return (own, shown)


class _Builder:
    def __init__(self):
        self.figures: list[Figure] = []
        self._seen: set[Figure] = set()
        self.labels: list[str] = [DEFAULT_ENTITY]

    def add(self, line, value, unit, places=2, *, names=None, variance=False):
        """value under each of the line's names; a variance is against the
        base forecast, with the line's polarity."""
        if value is None:
            return
        kwargs = {}
        if variance:
            kwargs = {"against": AGAINST, "higher_is_better": line not in COST_LINES}
        for name in (names or LINE_NAMES[line]):
            for number in _values(value, unit, places):
                figure = Figure(name, number, unit, **kwargs)
                if figure not in self._seen:
                    self._seen.add(figure)
                    self.figures.append(figure)

    def level(self, line, value):
        self.add(line, value, MONEY)

    def change(self, line, delta, base=None):
        """A change against the base: the amount, and the percentage of the base."""
        self.add(line, delta, MONEY, variance=True)
        if base:
            self.add(line, float(delta) / abs(float(base)) * 100, PERCENT, 4,
                     variance=True)

    def label(self, *texts):
        for text in texts:
            if text and str(text) not in self.labels:
                self.labels.append(str(text))

    def done(self) -> RunFigures:
        return RunFigures(tuple(self.figures), tuple(self.labels))


def _driver_value(b, line, value):
    """A driver value in its own units: a rate as a percentage, a fixed cost in money."""
    if LINE_ITEMS.get(line) == "fixed":
        b.add(line, value, MONEY)
    else:
        b.add(line, float(value) * 100, PERCENT, 4)


def _single_lines(b, deltas):
    """Every line over the horizon: base, scenario, and the change against the base."""
    for d in deltas:
        line = d["line"]
        if line not in LINE_NAMES:
            continue
        b.level(line, d["base"])
        b.level(line, d["scenario"])
        b.change(line, d["delta"], d["base"])
        if d.get("pct") is not None:
            b.add(line, float(d["pct"]) * 100, PERCENT, 4, variance=True)


def _leverage(b, deltas):
    """The takeaways' operating leverage: EBIT's percentage over revenue's."""
    by_line = {d["line"]: d for d in deltas}
    rev, ebit = by_line.get("Revenue"), by_line.get(EBIT_LABEL)
    if rev and ebit and rev.get("pct") and ebit.get("pct"):
        b.add(EBIT_LABEL, abs(float(ebit["pct"]) / float(rev["pct"])), COUNT, 4)


def _scale_as_written(factor) -> Decimal:
    """A scale's percentage as the echo and the applied line write it (Step
    10e, src/step4_validator.py scale_percent), with the change's sign. The
    line rounds the factor's decimal form once; the figure beside it is the
    float's percentage at four places, which the check rounds again, and the
    two can differ (0.8875004 is written 11.2, and its figure, 11.25 at four
    places, reads as 11.3), so the value as written is registered too."""
    from src.step4_validator import scale_percent
    written = Decimal(scale_percent(factor))
    return -written if float(factor) < 1 else written


def _rate_as_written(b, line, rate):
    """A rate as the echo, the base context and the table cell write it
    (Step 10e2, src/step4_validator.py rate_percent), registered beside its
    four-place figure. The line rounds the rate's decimal form once; the
    check would round the four-place figure again, and the two can differ
    (0.1124996 is written 11.2%, and its figure, 11.25 at four places, reads
    as 11.3), so the value as written is registered too. A euro amount is
    registered as it is."""
    if LINE_ITEMS.get(line) == "fixed":
        return
    from src.step4_validator import rate_percent
    b.add(line, Decimal(rate_percent(rate)[:-1]), PERCENT, 1)


def _count_as_written(count) -> Decimal:
    """A schedule's count as the echo and the applied line write it (Step
    10e2, src/step4_validator.py count_shown), with the change's sign: the
    lines write a count to one place, so 2.25 is written 2.3."""
    from src.step4_validator import count_shown
    written = Decimal(count_shown(abs(float(count))))
    return -written if float(count) < 0 else written


def _driver_changes(b, base_context):
    """Each value driver the change moved: its base value and its new value
    (each rate also as the lines write it; for a scale, the value it gives,
    as the table cell writes it), and for a scale its percentage change
    (also as the echo writes it), for a shift the points added."""
    from src.step4_validator import scenario_value
    for ctx in base_context or ():
        line, op = ctx["target"], ctx["operation"]
        if line not in LINE_NAMES:
            continue
        base_value = float(ctx["base_value"])
        _driver_value(b, line, base_value)
        _rate_as_written(b, line, base_value)
        # A change for some months carries each month's value (Step 10e2)
        values = list((ctx.get("by_period") or {}).values()) or [ctx["new_value"]]
        for value in dict.fromkeys(values):
            new_value = float(value)
            if op == "scale_driver":
                b.add(line, (new_value - 1) * 100, PERCENT, 4, variance=True)
                b.add(line, _scale_as_written(new_value), PERCENT, 1, variance=True)
                applied = scenario_value(ctx, value)
                _driver_value(b, line, float(applied))
                _rate_as_written(b, line, applied)
            else:
                _driver_value(b, line, new_value)
                _rate_as_written(b, line, new_value)
                if LINE_ITEMS.get(line) == "fixed":
                    b.add(line, new_value - base_value, MONEY, variance=True)
                else:
                    b.add(line, (new_value - base_value) * 100, POINTS, 4,
                          variance=True)


def _schedule_changes(b, changes):
    """A confirmed change to a hiring or customer schedule, under the
    schedule's own names: a scale as its factor and percentage (also as the
    echo and the applied line write it), a set, an add or a shift as its
    quantity (a set's or an add's count also as they write it)."""
    for change in changes or ():
        line = change.get("target")
        if LINE_ITEMS.get(line) not in SCHEDULE_DRIVER_TYPES:
            continue
        names = SCHEDULE_NAMES[line]
        values = [change.get("value")] + list((change.get("value_by_period") or {}).values())
        for value in values:
            if value is None:
                continue
            b.add(line, value, COUNT, 4, names=names)
            if change.get("operation") in ("set_schedule", "add_schedule"):
                b.add(line, _count_as_written(value), COUNT, 1, names=names)
            if change.get("operation") == "scale_schedule":
                b.add(line, (float(value) - 1) * 100, PERCENT, 4, names=names)
                b.add(line, _scale_as_written(value), PERCENT, 1, names=names)


def _by_period(b, table, keys):
    """A monthly or quarterly table: each line's base, scenario and change per column."""
    for ln in table.get("lines", ()):
        line = ln["line"]
        if line not in LINE_NAMES:
            continue
        for key in keys:
            b.level(line, ln["base"][key])
            b.level(line, ln["scenario"][key])
            b.change(line, ln["delta"][key])


def single(deltas, *, base_context=(), changes=(), monthly=None, quarterly=None,
           periods=()) -> RunFigures:
    """The figures and labels for a single what-if run."""
    b = _Builder()
    _single_lines(b, deltas)
    _leverage(b, deltas)
    _driver_changes(b, base_context)
    _schedule_changes(b, changes)
    if monthly:
        _by_period(b, monthly, monthly["periods"])
        b.label(*monthly["periods"])
    if quarterly:
        keys = [c["key"] for c in quarterly["columns"]]
        _by_period(b, quarterly, keys)
        b.label(*keys)
    b.label(*periods)
    return b.done()


def single_example(example) -> RunFigures:
    """The figures for the stored single what-if (streamlit_app/lib/example_run.py):
    its P&L changes and its quarterly EBIT chart, as the run computed them."""
    b = _Builder()
    _single_lines(b, example["deltas"])
    _leverage(b, example["deltas"])
    chart = example.get("chart_quarterly")
    if chart:
        for base, scenario in zip(chart["base"], chart["scenario"]):
            b.level(EBIT_LABEL, base)
            b.level(EBIT_LABEL, scenario)
            b.change(EBIT_LABEL, scenario - base)
        if chart.get("fy_base") is not None:
            b.level(EBIT_LABEL, chart["fy_base"])
            b.level(EBIT_LABEL, chart["fy_scenario"])
            b.change(EBIT_LABEL, chart["fy_scenario"] - chart["fy_base"])
        b.label(*chart.get("labels", ()))
    return b.done()


def _ebit_range(b, ebit_row):
    """The takeaways' EBIT range: downside, upside, spread and skew."""
    base, low, high = (float(ebit_row[k]) for k in ("base", "Pessimistic", "Optimistic"))
    down, up = low - base, high - base
    b.add(EBIT_LABEL, high - low, MONEY)
    if down and up:
        skew = abs(down) / abs(up)
        b.add(EBIT_LABEL, skew * 100, PERCENT, 4)
        b.add(EBIT_LABEL, 100 / skew, PERCENT, 4)


def _case_values(b, line, values):
    """A flexed driver's three case values, in its own units, and how far
    apart they sit."""
    pess, real, opt = (float(v) for v in values)
    kind = LINE_ITEMS.get(line)
    if kind in SCHEDULE_DRIVER_TYPES:
        names = LINE_NAMES[line] + SCHEDULE_NAMES[line]
        for v in (pess, real, opt):
            b.add(line, v, COUNT, 4, names=names)
            b.add(line, (v - 1) * 100, PERCENT, 4, names=names)
        # How far apart the cases sit, as a percentage of the schedule
        # (Step 10a: the three-case prompt's spread line)
        for gap in (opt - real, real - pess, opt - pess):
            b.add(line, gap * 100, PERCENT, 4, names=names)
        return
    for v in (pess, real, opt):
        _driver_value(b, line, v)
    for gap in (opt - real, real - pess, opt - pess):
        if kind == "fixed":
            b.add(line, gap, MONEY)
        else:
            b.add(line, gap * 100, POINTS, 4)
            b.add(line, gap * 100, PERCENT, 4)


def _differences(b, row):
    """Step 10a: the three-case prompt's differences for a line: the range
    from the pessimistic case to the optimistic one, and how much larger one
    side's difference from the base is than the other's."""
    line = row["line"]
    down = float(row["Pessimistic"]) - float(row["base"])
    up = float(row["Optimistic"]) - float(row["base"])
    b.add(line, float(row["Optimistic"]) - float(row["Pessimistic"]), MONEY)
    b.add(line, abs(abs(up) - abs(down)), MONEY)


def _case_monthly(b, case_monthly):
    for key in ("pessimistic", "realistic", "optimistic"):
        for value in case_monthly.get(key, ()):
            b.level(EBIT_LABEL, value)
    b.label(*case_monthly.get("periods", ()))


def three_case(delta_rows, spreads, *, case_monthly=None) -> RunFigures:
    """The figures and labels for a three-case run."""
    b = _Builder()
    for r in delta_rows:
        line = r["line"]
        if line not in LINE_NAMES:
            continue
        b.level(line, r["base"])
        for case in CASES:
            b.level(line, r[case])
            b.change(line, r[case + "_delta"], r["base"])
        if line == EBIT_LABEL:
            _ebit_range(b, r)
        if line in (EBIT_LABEL, "Revenue"):
            _differences(b, r)
    for line, sp in spreads.items():
        if line not in LINE_NAMES:
            continue
        _case_values(b, line, (sp["pessimistic"], sp["realistic"], sp["optimistic"]))
        if sp.get("std_dev") is not None:
            _driver_value(b, line, sp["std_dev"])
            b.add(line, float(sp["std_dev"]) * 100, POINTS, 4)
        if sp.get("band") is not None:
            b.add(line, sp["band"], COUNT, 4)
            _driver_value(b, line, sp["band"])
            if LINE_ITEMS.get(line) != "fixed":
                b.add(line, float(sp["band"]) * 100, POINTS, 4)
    if case_monthly:
        _case_monthly(b, case_monthly)
    return b.done()


def _percent(text) -> float:
    """A stored case value such as "11.85%" as a fraction."""
    return float(str(text).strip().rstrip("%")) / 100


def three_case_example(example) -> RunFigures:
    """The figures for the stored three-case run
    (streamlit_app/lib/example_three_case.py): its EBIT by case and month,
    and each driver's three case values, as the run computed them."""
    b = _Builder()
    base = None
    for r in example["rows"]:
        line = r["line"]
        b.level(line, r["base"])
        for case in CASES:
            b.level(line, r[case])
        if line == EBIT_LABEL:
            base = r["base"]
            _ebit_range(b, r)
    # Each case's change against the base, as the run stored it: the stored
    # levels are rounded, so a difference of two of them is not a figure
    for held in example["ebit"].values():
        b.level(EBIT_LABEL, held["value"])
        b.change(EBIT_LABEL, held["delta"], base)
    for sp in example["spreads"]:
        _case_values(b, sp["driver"], [_percent(sp[k]) for k in
                                       ("pessimistic", "realistic", "optimistic")])
    if example.get("case_monthly"):
        _case_monthly(b, example["case_monthly"])
    return b.done()


def explained_text(takeaways, explanation) -> str:
    """What the check reads for a run: the takeaways, then the explanation."""
    return "\n\n".join([*(takeaways or ()), explanation or ""]).strip()


def check(text, run: RunFigures) -> list[Flag]:
    """The figure check over one model text: the flags, in order. The text is
    never changed. strict_names is left at its default, False."""
    return check_text(text, run.figures, currency=run.currency,
                      labels=run.labels)


def flag_records(flags) -> list[dict]:
    """The flags as the audit line and the sign-off record keep them."""
    return [{"kind": f.kind, "text": f.text, "figure": f.figure,
             "reason": f.reason} for f in flags]


def checks_sha256() -> str:
    """SHA-256 of src/checks.py, the check that ran."""
    return file_sha256(CHECKS_FILE)


def figure_check_record(flags) -> dict:
    """The audit line's figure_check and checks_sha256."""
    return {"figure_check": flag_records(flags), "checks_sha256": checks_sha256()}


def box_lines(flags) -> list[str]:
    """The lines of the "Figures and words to check" box: one per flag, giving
    its own reason; or the one line that says nothing was flagged."""
    return [f.reason for f in flags] or [NOTHING_TO_FLAG]
