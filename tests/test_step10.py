"""Step 10 on Project 4, line by line (the brief's section 6).

10a  no new arithmetic: the rule in both explanation prompts; the single
     what-if's impact block (every moved line, with its percentage), what
     the engine applied to a schedule, and an echo that names the schedule;
     the three-case prompt's differences from the base; every new figure in
     the figure list;
10c  Step 9's carried items: the exact-half sentence, the README's rates;
10d  the live check on the new prompts, on the step10 branch.

No test reaches the network or needs a key: a fake client plays the model.
"""

import contextlib
import hashlib
import io

import pytest

from tests.test_step9 import (  # noqa: F401  (fixtures and helpers)
    ECHO, EXAMPLE_FLAGS, PARSE, REQUEST, ROOT, SWI_PAGE, TEXT, TEXT3, THREE_CASE_FLAGS,
    Scripted, _live, _live_check, _live_check_run, _ok, _page, _stand_in_key_accepted,
    base, cli, read,
)

# The rule, word for word (the brief's section 3), and the three-case
# prompt's own sentence
RULE = ("Use only the figures given. Do not work out any new figure: no totals, "
        "shares, averages, differences, growth rates or what-ifs of your own. If a "
        "figure you want is not given, make the point without a number.")
DIFFERENCES = "Use only the differences given."

# The single what-if's lines for the sample ("Cut marketing spend by 20
# percent"), exactly as the prompt gives them
IMPACT = (
    "Computed impact over the forecast horizon:\n"
    "  Revenue: base 8,490,872, scenario 8,490,872, change +0 (+0.0%)\n"
    "  Marketing Spend: base 534,000, scenario 457,200, change -76,800 (-14.4%)\n"
    "  Total OpEx: base 4,399,497, scenario 4,322,697, change -76,800 (-1.7%)\n"
    "  Operating Profit (EBIT): base 542,191, scenario 618,991, change +76,800 (+14.2%)\n")
APPLIED = ("What was applied: the new-customer target behind Marketing Spend, 20 percent "
           "lower in each forecast month. The fixed campaign spend is unchanged.")
# The three-case run on Revenue and COGS, cases derived from history
THREE_LINES = (
    "EBIT difference from base: pessimistic -30,153, optimistic +30,217; range 60,371; "
    "the upside is larger by 64.",
    "Revenue difference from base: pessimistic -11,553, optimistic +11,553; range 23,107.",
    "Spread of each driver: Revenue growth 0.15 points either side; COGS 0.28 points "
    "either side.",
)
# The stored examples' files, byte for byte as on main
EXAMPLE_SHA256 = {
    "example_run.py": "20078fb263b716f3c893d153b41261b5723f3962402f80b4fc56a770a7f8945e",
    "example_three_case.py": "285cf95206aaf05b138bf444393db17c906beed200e69c204c1977a372067974",
}
HALF = ("A figure that falls exactly on a half is also accepted as the prompt rounds it, "
        "so at that half a written value with more places than the prompt shows can pass.")

SAMPLE_CHANGE = {"target": "Marketing Spend", "operation": "scale_schedule", "value": 0.8,
                 "periods": "all"}


def _quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _single(base, change):
    """One change run through the validator and the engine, as the app runs
    it: (normalised, deltas, held constant, base context text, run figures)."""
    from src import figures
    from src.step4_validator import validate_change
    from src.step5_scenario_engine import apply_changes, compute_deltas, run_forecast
    from src.step6_explainer import build_base_context_text
    status, _, norm = validate_change(change, base["forecast_periods"])
    assert status == "OK"
    normalised = [norm]
    model, held, context, po, vo = apply_changes(base, normalised)
    base_pnl = _quiet(run_forecast, base)
    deltas = compute_deltas(base_pnl, _quiet(run_forecast, model, po, vo))
    run = figures.single(deltas, base_context=context, changes=normalised)
    return normalised, deltas, held, build_base_context_text(context), run


def _single_prompt(base, change=SAMPLE_CHANGE, request=REQUEST):
    from src.step4_validator import echo_back
    from src.step5_scenario_engine import classify_analysis
    from src.step6_explainer import build_explain_prompt
    normalised, deltas, held, context, _ = _single(base, change)
    return build_explain_prompt(request, echo_back(normalised), deltas,
                                classify_analysis(normalised), held, context,
                                changes=normalised)


def _three_case(base, lines=("Revenue", "COGS")):
    """A three-case run as the live check runs it: (rows, spreads, figures)."""
    from config import DRIVER_DIRECTION, LINE_ITEMS
    from src import figures
    from src.step7_scenario_spread import derive_spread, history_rates_for
    from src.step8_three_case import multi_case_deltas, run_three_case, spread_base_for
    spreads = {}
    for line in lines:
        kind = LINE_ITEMS[line]
        spreads[line] = derive_spread(kind, spread_base_for(line, base["drivers_df"]),
                                      history_rates_for(line, kind, base["actuals_df"]),
                                      DRIVER_DIRECTION[line])
    cases = {c: {li: sp[c] for li, sp in spreads.items()}
             for c in ("pessimistic", "realistic", "optimistic")}
    rows = multi_case_deltas(_quiet(run_three_case, base, cases))
    return rows, spreads, figures.three_case(rows, spreads)


def _three_case_prompt(rows, spreads):
    """The system and user prompt the three-case call sends."""
    import src.step6_explainer as explainer
    client = Scripted([_ok(TEXT3)])
    real = explainer.call_model
    try:
        explainer.call_model = lambda c, **kwargs: (_ for _ in ()).throw(
            _Sent(kwargs["system"], kwargs["user"]))
        explainer.call_claude_explain_three_case(rows, spreads, "basis", client=client)
    except _Sent as sent:
        return sent.system, sent.user
    finally:
        explainer.call_model = real
    raise AssertionError("no request was built")


class _Sent(Exception):
    def __init__(self, system, user):
        super().__init__()
        self.system, self.user = system, user


def _no_flags(text, run):
    from src import figures
    return [(f.kind, f.text, f.figure) for f in figures.check(text, run)]


# =============================================================================
# 10a: no new arithmetic
# =============================================================================

class Test10aTheRule:
    def test_line1_each_explanation_prompt_holds_the_rule_once(self, base):
        system, _ = _single_prompt(base)
        assert system.count(RULE) == 1
        assert DIFFERENCES not in system
        rows, spreads, _ = _three_case(base)
        system3, _ = _three_case_prompt(rows, spreads)
        assert system3.count(RULE) == 1
        assert system3.count(DIFFERENCES) == 1

    def test_line1_the_parse_prompt_is_left_as_it_was(self):
        """The parse turns a request into the JSON changes the validator
        reads; no reader sees its reply and the figure check does not read
        it, so it does not gain the rule (a choice the handback records)."""
        from src.step3_scenario_parser import build_parse_prompt
        system, _ = build_parse_prompt(REQUEST, ["2026-07"])
        assert RULE not in system

    def test_line1_on_the_command_line_and_the_pages(self, cli, capsys, monkeypatch):
        _, _, client = cli("single", [_ok(PARSE), _ok(TEXT)], capsys)
        assert client.requests[1]["system"].count(RULE) == 1
        _, _, client = cli("three-case", [_ok(TEXT3)], capsys)
        assert client.requests[0]["system"].count(RULE) == 1
        assert client.requests[0]["system"].count(DIFFERENCES) == 1
        _, client = _live("explain", [_ok(PARSE), _ok(TEXT)], monkeypatch)
        assert client.requests[1]["system"].count(RULE) == 1
        _, client = _live("three-case", [_ok(TEXT3)], monkeypatch)
        assert client.requests[0]["system"].count(RULE) == 1
        assert client.requests[0]["system"].count(DIFFERENCES) == 1


class Test10aTheSingleWhatIf:
    def test_line5_the_sample_prompt(self, base):
        _, user = _single_prompt(base)
        assert IMPACT in user
        assert user.count(APPLIED) == 1
        assert "Parsed as: {}\n".format(ECHO) in user
        # The applied line sits after the base context, before the impact
        assert user.index("Base assumption versus") < user.index(APPLIED) < user.index(IMPACT)

    def test_line5_the_echo_names_the_schedule(self):
        from src.step4_validator import echo_back
        assert echo_back([dict(SAMPLE_CHANGE, driver_type="cac_driven")]) == ECHO

    def test_line5_both_paths_send_the_sample_prompt(self, base, cli, capsys, monkeypatch):
        _, expected = _single_prompt(base)
        _, _, client = cli("single", [_ok(PARSE), _ok(TEXT)], capsys)
        assert client.requests[1]["messages"][0]["content"].replace(
            'request: "a"', 'request: "{}"'.format(REQUEST)) == expected
        _, client = _live("explain", [_ok(PARSE), _ok(TEXT)], monkeypatch)
        assert client.requests[1]["messages"][0]["content"] == expected

    def test_line5_the_page_shows_the_echo_under_the_model_understood(self, monkeypatch):
        at = _page(SWI_PAGE, Scripted([_ok(PARSE)]), monkeypatch)
        next(t for t in at.text_input if t.label == "Your what-if").input(REQUEST)
        next(b for b in at.button if b.label == "Interpret this").click().run()
        assert not at.exception
        cards = [m.value for m in at.markdown if "The model understood:</b>" in m.value]
        assert len(cards) == 1 and cards[0].endswith("<br>{}</div>".format(ECHO))
        # The worked example keeps its stored echo, byte for byte
        assert any(m.value.startswith("**The model understood:** You want to reduce "
                                      "Marketing Spend by 20 percent.") for m in at.markdown)

    @pytest.mark.parametrize("change, applied, echo", [
        (dict(target="Marketing Spend", operation="set_schedule", value=50),
         "the new-customer target behind Marketing Spend, set to 50 new customers in each "
         "forecast month. The fixed campaign spend is unchanged.",
         "set the new-customer target behind Marketing Spend to 50 per period"),
        (dict(target="Marketing Spend", operation="add_schedule", value=10),
         "the new-customer target behind Marketing Spend, 10 more new customers in each "
         "forecast month. The fixed campaign spend is unchanged.",
         "add 10 per period for the new-customer target behind Marketing Spend"),
        (dict(target="Marketing Spend", operation="add_schedule", value=-1),
         "the new-customer target behind Marketing Spend, 1 fewer new customer in each "
         "forecast month. The fixed campaign spend is unchanged.",
         "remove 1 per period for the new-customer target behind Marketing Spend"),
        (dict(target="Marketing Spend", operation="shift_schedule", value=2),
         "the new-customer target behind Marketing Spend, moved 2 months later, so the "
         "first 2 forecast months have no new customers. The fixed campaign spend is "
         "unchanged.",
         "shift the new-customer target behind Marketing Spend by 2 month(s) later"),
        (dict(target="Marketing Spend", operation="shift_schedule", value=-1),
         "the new-customer target behind Marketing Spend, moved 1 month earlier, so the "
         "last forecast month has no new customers. The fixed campaign spend is "
         "unchanged.",
         "shift the new-customer target behind Marketing Spend by 1 month(s) earlier"),
        (dict(target="Personnel Cost", operation="scale_schedule", value=1.5),
         "the hiring plan behind Personnel Cost, 50 percent higher in each forecast month. "
         "The cost per head and the attrition rate are unchanged.",
         "increase the hiring plan behind Personnel Cost by 50 percent"),
        (dict(target="Personnel Cost", operation="set_schedule", value=1),
         "the hiring plan behind Personnel Cost, set to 1 new hire in each forecast month. "
         "The cost per head and the attrition rate are unchanged.",
         "set the hiring plan behind Personnel Cost to 1 per period"),
        (dict(target="Personnel Cost", operation="add_schedule", value=3),
         "the hiring plan behind Personnel Cost, 3 more new hires in each forecast month. "
         "The cost per head and the attrition rate are unchanged.",
         "add 3 per period for the hiring plan behind Personnel Cost"),
        (dict(target="Personnel Cost", operation="shift_schedule", value=1),
         "the hiring plan behind Personnel Cost, moved 1 month later, so the first "
         "forecast month has no new hires. The cost per head and the attrition rate are "
         "unchanged.",
         "shift the hiring plan behind Personnel Cost by 1 month(s) later"),
    ], ids=["customers set", "customers add", "customers remove", "customers later",
            "customers earlier", "hires scale", "hires set", "hires add", "hires later"])
    def test_line5_the_other_schedule_operations(self, base, change, applied, echo):
        """Each schedule operation, on each schedule: what was applied, the
        echo, the impact block from the engine's own deltas, and no flag on
        a text that gives the prompt's own lines."""
        from src.step4_validator import applied_lines, echo_back
        from src.step6_explainer import impact_lines
        change = dict(change, periods="all")
        normalised, deltas, _, _, run = _single(base, change)
        assert applied_lines(normalised) == ["What was applied: " + applied]
        assert echo_back(normalised) == "You want to {}.".format(echo)
        system, user = _single_prompt(base, change)
        assert system.count(RULE) == 1
        assert user.count("What was applied: " + applied) == 1
        # Every line that moved, plus Revenue and EBIT, in P&L order
        moved = [d["line"] for d in deltas
                 if d["delta"] != 0 or d["line"] in ("Revenue", "Operating Profit (EBIT)")]
        lines = impact_lines(deltas)
        assert [line.split(":")[0].strip() for line in lines] == moved
        assert "\n".join(lines) in user
        assert change["target"] in moved
        for line in lines:
            assert _no_flags(line.strip() + ".", run) == []
        assert _no_flags("What was applied: " + applied, run) == []

    def test_line5_a_value_driver_change_has_no_applied_line(self, base):
        from src.step4_validator import applied_lines
        change = {"target": "Revenue", "operation": "scale_driver", "value": 0.9,
                  "periods": "all"}
        normalised, _, _, _, _ = _single(base, change)
        assert applied_lines(normalised) == []
        _, user = _single_prompt(base, change)
        assert "What was applied" not in user
        assert "  Revenue: base 8,490,872, scenario " in user

    def test_a_zero_base_gives_no_percentage(self):
        from src.step6_explainer import impact_lines
        deltas = [{"line": "Revenue", "base": 0.0, "scenario": 10.0, "delta": 10.0,
                   "pct": None}]
        assert impact_lines(deltas) == ["  Revenue: base 0, scenario 10, change +10"]


class Test10aTheThreeCase:
    def test_line5_the_three_case_lines(self, base):
        rows, spreads, _ = _three_case(base)
        _, user = _three_case_prompt(rows, spreads)
        block = "\n".join(THREE_LINES)
        assert user.count(block) == 1
        assert "optimistic 572,408\n" + block + "\n\nExplain the analysis." in user

    def test_each_difference_is_worked_from_exact_values(self, base):
        from config import EBIT_LABEL
        rows, _, _ = _three_case(base)
        e = next(r for r in rows if r["line"] == EBIT_LABEL)
        down, up = e["Pessimistic_delta"], e["Optimistic_delta"]
        # Rounded once: two rounded differences would give 60,370 and 64
        assert "{:,.0f}".format(e["Optimistic"] - e["Pessimistic"]) == "60,371"
        assert "{:,.0f}".format(abs(up) - abs(down)) == "64"
        assert round(up) + round(-down) == 60370

    def test_the_takeaways_use_the_same_values(self, base):
        from src.step6_explainer import build_three_case_takeaways
        rows, spreads, _ = _three_case(base)
        takeaways = build_three_case_takeaways(rows, list(spreads))
        assert "Downside -30,153, upside +30,217, a total spread of 60,371." in takeaways

    def test_both_paths_send_the_lines_for_their_run(self, base, cli, capsys, monkeypatch):
        """The command line and the page flex COGS alone: the lines are the
        run's own."""
        from src.step6_explainer import three_case_lines
        rows, spreads, _ = _three_case(base, ("COGS",))
        block = "\n".join(three_case_lines(rows, spreads))
        assert block.startswith("EBIT difference from base: pessimistic -")
        assert block.endswith("Spread of each driver: COGS 0.28 points either side.")
        _, _, client = cli("three-case", [_ok(TEXT3)], capsys)
        assert block in client.requests[0]["messages"][0]["content"]
        _, client = _live("three-case", [_ok(TEXT3)], monkeypatch)
        assert block in client.requests[0]["messages"][0]["content"]

    @pytest.mark.parametrize("spread, text", [
        ({"pessimistic": 0.5, "realistic": 1.0, "optimistic": 1.5},
         "the hiring plan behind Personnel Cost 50 percent either side"),
        ({"pessimistic": 1.25, "realistic": 1.0, "optimistic": 0.875},
         "the hiring plan behind Personnel Cost 25 percent to the pessimistic case and "
         "12.5 percent to the optimistic case"),
    ], ids=["a band", "uneven"])
    def test_a_schedule_drivers_spread(self, spread, text):
        from src.step6_explainer import _spread_text
        assert _spread_text("Personnel Cost", spread) == text

    def test_a_fixed_drivers_spread_and_an_uneven_rate(self):
        from src.step6_explainer import _spread_text
        assert _spread_text("IT Infrastructure", {
            "pessimistic": 48000.0, "realistic": 45000.0, "optimistic": 42000.0}) == (
            "IT Infrastructure EUR 3,000 either side")
        assert _spread_text("R&D Expense", {
            "pessimistic": 0.07, "realistic": 0.06, "optimistic": 0.055}) == (
            "R&D Expense growth 1.00 points to the pessimistic case and 0.50 points to "
            "the optimistic case")

    def test_a_realistic_case_off_the_base_gives_its_difference(self):
        from src.step6_explainer import three_case_lines
        rows = [{"line": "Revenue", "base": 100.0, "Pessimistic": 90.0,
                 "Realistic": 102.0, "Optimistic": 120.0, "Pessimistic_delta": -10.0,
                 "Realistic_delta": 2.0, "Optimistic_delta": 20.0}]
        assert three_case_lines(rows, {}) == [
            "Revenue difference from base: pessimistic -10, realistic +2, optimistic +20; "
            "range 30; the upside is larger by 10."]


class Test10aTheFigureList:
    def test_line6_every_new_number_in_the_single_what_if(self, base):
        """The prompt's own lines, each as a sentence, and a text that uses
        every number 10a added, as the prompt writes it: no flag."""
        _, _, _, _, run = _single(base, SAMPLE_CHANGE)
        for line in IMPACT.splitlines()[1:]:
            assert _no_flags(line.strip() + ".", run) == []
        assert _no_flags(APPLIED, run) == []
        assert _no_flags(ECHO, run) == []
        text = ("The new-customer target behind Marketing Spend is 20 percent lower in "
                "each forecast month. Revenue is unchanged at 8,490,872, a change of +0 "
                "(+0.0%). Marketing Spend falls from 534,000 to 457,200, a change of "
                "-76,800 (-14.4%). Total OpEx falls from 4,399,497 to 4,322,697, a change "
                "of -76,800 (-1.7%). EBIT rises from 542,191 to 618,991, a change of "
                "+76,800 (+14.2%).")
        assert _no_flags(text, run) == []

    def test_line6_every_new_number_in_the_three_case(self, base):
        rows, spreads, run = _three_case(base)
        for line in THREE_LINES:
            assert _no_flags(line, run) == []
        text = ("EBIT is -30,153 from the base in the pessimistic case and +30,217 in the "
                "optimistic case, a range of 60,371, so the upside is larger by 64. "
                "Revenue is -11,553 and +11,553 from the base, a range of 23,107. Revenue "
                "growth moves 0.15 points either side and COGS 0.28 points either side.")
        assert _no_flags(text, run) == []

    def test_line6_a_wrong_difference_is_still_flagged(self, base):
        rows, spreads, run = _three_case(base)
        assert _no_flags("The EBIT range is 60,370.", run) == [("numeric", "60,370", "EBIT")]
        assert _no_flags("The Revenue range is 23,106.", run) == [
            ("numeric", "23,106", "Revenue")]

    def test_line6_the_line_is_not_the_schedule(self, base):
        """The 20 percent belongs to the schedule: said of Marketing Spend
        itself it is still flagged (Step 9f)."""
        _, _, _, _, run = _single(base, SAMPLE_CHANGE)
        assert _no_flags("Marketing Spend is 20 percent lower.", run) == [
            ("numeric", "20 percent", "Marketing Spend")]

    def test_line7_the_stored_examples_are_checked_as_before(self):
        from src import figures
        from streamlit_app.lib.example_run import EXAMPLE
        from streamlit_app.lib.example_three_case import THREE_CASE_EXAMPLE as T
        text = figures.explained_text(EXAMPLE["takeaways"], EXAMPLE["explanation"])
        assert _no_flags(text, figures.single_example(EXAMPLE)) == EXAMPLE_FLAGS
        text3 = figures.explained_text(T["takeaways"], T["explanation"])
        assert _no_flags(text3, figures.three_case_example(T)) == THREE_CASE_FLAGS

    def test_line7_the_stored_examples_are_byte_for_byte(self):
        for name, digest in EXAMPLE_SHA256.items():
            data = (ROOT / "streamlit_app" / "lib" / name).read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest, name


# =============================================================================
# 10c: carried items
# =============================================================================

class Test10cCarriedItems:
    def test_line12_the_exact_half_sentence(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        assert readme.count(HALF) == 1
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "streamlit_app" / "views" / "how_its_built.py"),
                               default_timeout=180).run()
        assert not at.exception
        assert [m.value for m in at.markdown].count("- " + HALF) == 1

    def test_line15_the_readmes_rates_are_configs(self):
        import config
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        rates = config.MODEL_RATES_USD_PER_MTOK
        rin, rout = rates[config.MODEL]
        assert ("`{}` at USD {:g} per million input tokens and USD {:g} per million "
                "output tokens".format(config.MODEL, rin, rout)) in readme
        ein, eout = rates[config.EXAMPLE_MODEL]
        assert ("were written by `{}` and are costed at that model's rates, USD {:g} "
                "and USD {:g}".format(config.EXAMPLE_MODEL, ein, eout)) in readme


# =============================================================================
# 10d: the live check, prepared
# =============================================================================

class Test10dTheLiveCheck:
    def test_line16_the_new_prompts(self, base, tmp_path, monkeypatch):
        client = Scripted([_ok(PARSE), _ok(TEXT), _ok(TEXT3)])
        lines, _ = _live_check_run(client, tmp_path, monkeypatch)
        # Step 11's redraft of the single what-if's explanation follows it
        assert [line["call"] for line in lines] == [
            "parse", "explain", "redraft (single)", "three-case"]
        del lines[2]
        del client.requests[2]
        assert lines[0]["text"] == ECHO
        system, user = _single_prompt(base)
        assert client.requests[1]["system"] == system
        assert client.requests[1]["messages"][0]["content"] == user
        rows, spreads, _ = _three_case(base)
        user3 = client.requests[2]["messages"][0]["content"]
        assert user3.count("\n".join(THREE_LINES)) == 1
        assert client.requests[2]["system"].count(RULE) == 1
        assert lines[1]["flags"] == [] and lines[2]["flags"] == []

    def test_line16_the_branch_is_step10(self):
        check = _live_check()
        # Step 11 moved the live check on to its own branch
        assert check.BRANCH == "step11"
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "step9 head" not in source and "branch step9" not in source


# =============================================================================
# Everything
# =============================================================================

class TestEverything:
    def test_line19_the_check_is_unchanged(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == (
            "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba")

    def test_line20_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10.py").read_text(encoding="utf-8")
