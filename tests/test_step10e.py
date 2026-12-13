"""Step 10e on Project 4: the reviewer's verdict of 13 December, section 5.

Item 1  the cost lines from Step 10's live check (13 December 2026): the
        single what-if (the parse and the explanation, summed) and the
        three-case run, rebuilt as in 9h;
Item 3  the echo and the applied line write a scale's exact percentage, to
        one decimal place with no ".0" when whole, worked from the factor's
        decimal form and rounded once, half up;
        the figure list registers each value as written; the stored example
        keeps its old echo and the sample prompt is unchanged.

No test reaches the network or needs a key: a fake client plays the model.
"""

import hashlib
from decimal import ROUND_HALF_UP, Decimal

import pytest

from tests.test_step9 import (  # noqa: F401  (fixtures and helpers)
    PARSE, REQUEST, ROOT, SWI_PAGE, TEXT, WHAT, Scripted, _home_markdown, _ok, _page,
    _rebuilt, _stand_in_key_accepted, base, cli, read,
)
from tests.test_step10 import (  # noqa: F401  (fixtures and helpers)
    EXAMPLE_SHA256, _no_flags, _single, _single_prompt, _three_case, _three_case_prompt,
)


def _shipped():
    """Every shipped text file: the README, config.py, main.py, review.py and
    the files under src, streamlit_app and scripts."""
    places = [ROOT / "README.md", ROOT / "config.py", ROOT / "main.py", ROOT / "review.py"]
    places += [path for folder in ("src", "streamlit_app", "scripts")
               for path in sorted((ROOT / folder).rglob("*.py"))]
    return {path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
            for path in places if path.exists()}


# =============================================================================
# Item 1: the cost lines, from the run of 13 December 2026
# =============================================================================

class Test10eItem1TheCostLines:
    def test_the_entries_are_the_step10_run(self):
        import config
        assert config.LIVE_CHECK == {
            "single": {"date": "13 December 2026", "model": "claude-sonnet-5-5",
                       "input_tokens": 2902, "output_tokens": 801, "seconds": 6.6},
            "three_case": {"date": "13 December 2026", "model": "claude-sonnet-5-5",
                           "input_tokens": 635, "output_tokens": 459, "seconds": 3.4}}

    def test_the_home_cost_line_says_13_december_and_never_7(self):
        import config
        shown = _home_markdown()
        (line,) = [v for v in shown if v.startswith("What it costs.")]
        assert line.count("13 December 2026") == 2
        for key, what in WHAT:
            assert _rebuilt(config.LIVE_CHECK[key], what) in line
        assert "about 1.4 US cents" in line and "about 0.6 US cents" in line
        assert not any("7 December 2026" in v for v in shown)

    def test_no_shipped_text_names_7_december(self):
        found = [name for name, text in _shipped().items() if "7 December 2026" in text]
        assert found == []


# =============================================================================
# Item 3: the exact percentage in the echo and the applied line
# =============================================================================

# The verdict's four cases: the factor, the percentage as written, the echo's
# verb and the applied line's side
CASES = [(0.875, "12.5", "reduce", "lower"), (1.125, "12.5", "increase", "higher"),
         (0.8, "20", "reduce", "lower"), (2 / 3, "33.3", "reduce", "lower")]
CASE_IDS = ["0.875", "1.125", "0.8", "2/3"]
# Each scale the echo writes: the change, and the phrase the echo names
TARGETS = [("Marketing Spend", "scale_schedule",
            "the new-customer target behind Marketing Spend",
            "The fixed campaign spend is unchanged."),
           ("Personnel Cost", "scale_schedule", "the hiring plan behind Personnel Cost",
            "The cost per head and the attrition rate are unchanged."),
           ("Revenue", "scale_driver", "Revenue", None)]
# The sample prompts at the step10 head before 10e (62e4de3), as SHA-256
SAMPLE_PROMPTS = {
    "single system": "87d2cf0e921a2965758261ab677f4504a72bc0b34ef7e64c6dc1622ca56036b5",
    "single user": "b95928b24d315f785cb2d1cb2b8e1159eb7a62080ea1162fbd7a28e5c9e28d2a",
    "three-case system": "df95d77091be06b14f178a25c8b24adca217643e5dca0fe9e43216983cdd34b7",
    "three-case user": "793f5e00517d256643c3bacd47ca479241b8ecea2e17b47e149b230c35f299fc",
}


# The sample's parse with a factor of 0.875, and what the echo and the
# applied line then write
PARSE_875 = PARSE.replace('"value": 0.8,', '"value": 0.875,')
ECHO_875 = ("You want to reduce the new-customer target behind Marketing Spend by "
            "12.5 percent.")
APPLIED_875 = ("What was applied: the new-customer target behind Marketing Spend, "
               "12.5 percent lower in each forecast month.")


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Test10eItem3TheExactPercentage:
    @pytest.mark.parametrize("factor, shown", [
        (0.875, "12.5"), (1.125, "12.5"), (0.8, "20"), (2 / 3, "33.3"), (1.2, "20"),
        (1.5, "50"), (1.05, "5"), (0.95, "5"), (0.999, "0.1"), (1, "0"),
        # An exact half at the second decimal place: half up
        (0.8875, "11.3"), (0.8865, "11.4"), (1.1125, "11.3"), (1.1135, "11.4"),
        # Just under a half: down
        (0.8875004, "11.2"), (1.1124996, "11.2")])
    def test_scale_percent(self, factor, shown):
        from src.step4_validator import scale_percent
        assert scale_percent(factor) == shown

    def test_the_float_trap(self):
        """(1 - 0.8) * 100 is 19.999999999999996 in binary: the percentage
        is worked from the factor's decimal form, so it is 20."""
        from src.step4_validator import scale_percent
        assert (1 - 0.8) * 100 != 20
        assert scale_percent(0.8) == "20"

    @pytest.mark.parametrize("factor, shown, verb, side", CASES, ids=CASE_IDS)
    @pytest.mark.parametrize("target, op, phrase, unchanged", TARGETS,
                             ids=["customers", "hires", "revenue"])
    def test_the_echo_and_the_applied_line(self, base, factor, shown, verb, side,
                                           target, op, phrase, unchanged):
        from src.step4_validator import applied_lines, echo_back
        change = {"target": target, "operation": op, "value": factor, "periods": "all"}
        normalised, _, _, _, run = _single(base, change)
        echo = echo_back(normalised)
        assert echo == "You want to {} {} by {} percent.".format(verb, phrase, shown)
        assert _no_flags(echo, run) == []
        if unchanged is None:
            assert applied_lines(normalised) == []
            return
        (applied,) = applied_lines(normalised)
        assert applied == ("What was applied: {}, {} percent {} in each forecast month. "
                           "{}".format(phrase, shown, side, unchanged))
        assert _no_flags(applied, run) == []

    @pytest.mark.parametrize("factor, shown, verb, side", CASES, ids=CASE_IDS)
    def test_the_prompt_gives_both(self, base, factor, shown, verb, side):
        change = {"target": "Marketing Spend", "operation": "scale_schedule",
                  "value": factor, "periods": "all"}
        _, user = _single_prompt(base, change)
        phrase = "the new-customer target behind Marketing Spend"
        assert user.count("Parsed as: You want to {} {} by {} percent.\n".format(
            verb, phrase, shown)) == 1
        assert user.count("What was applied: {}, {} percent {} in each forecast "
                          "month.".format(phrase, shown, side)) == 1

    @pytest.mark.parametrize("factor, shown", [(0.875, "12.5"), (2 / 3, "33.3"),
                                               (0.8875, "11.3"), (0.8875004, "11.2"),
                                               (1.125, "12.5")])
    @pytest.mark.parametrize("target, op", [("Marketing Spend", "scale_schedule"),
                                            ("Revenue", "scale_driver")])
    def test_the_figure_list_registers_each_value_as_written(self, base, factor, shown,
                                                             target, op):
        from src.checks import PERCENT
        change = {"target": target, "operation": op, "value": factor, "periods": "all"}
        *_, run = _single(base, change)
        signed = Decimal(shown) if factor > 1 else -Decimal(shown)
        assert any(f.unit == PERCENT and f.value == signed for f in run.figures)

    def test_at_an_exact_half_the_line_rounds_as_the_check_does(self, base):
        """0.8875 is 11.25 percent: the line writes 11.3, half up, as the
        check rounds the figure and as the app's "{:.1%}" shows it."""
        from src.step4_validator import applied_lines, echo_back
        exact = (Decimal("1") - Decimal("0.8875")) * 100
        assert exact == Decimal("11.25")
        assert exact.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) == Decimal("11.3")
        assert "{:.1%}".format(abs(0.8875 - 1)) == "11.3%"
        change = {"target": "Marketing Spend", "operation": "scale_schedule",
                  "value": 0.8875, "periods": "all"}
        normalised, _, _, _, run = _single(base, change)
        (applied,) = applied_lines(normalised)
        assert "11.3 percent lower" in applied
        assert echo_back(normalised).endswith("by 11.3 percent.")
        assert _no_flags(applied, run) == []

    def test_the_value_as_written_passes_where_the_figure_reads_otherwise(self, base):
        """0.8875004 is 11.24996 percent: the line writes 11.2, but the
        figure beside it (the float's percentage at four places, 11.25) reads
        as 11.3. The value as written is registered, so the line's own
        figure is not flagged."""
        from src.step4_validator import applied_lines
        assert round((0.8875004 - 1) * 100, 4) == -11.25
        change = {"target": "Marketing Spend", "operation": "scale_schedule",
                  "value": 0.8875004, "periods": "all"}
        normalised, _, _, _, run = _single(base, change)
        (applied,) = applied_lines(normalised)
        assert "11.2 percent lower" in applied
        assert _no_flags(applied, run) == []
        # Without the value as written, the check would flag the line's own figure
        from dataclasses import replace
        unwritten = replace(run, figures=tuple(
            f for f in run.figures if f.value != Decimal("-11.2")))
        assert [kind for kind, _, _ in _no_flags(applied, unwritten)] == ["numeric"]

    def test_on_the_command_line(self, cli, capsys):
        assert PARSE_875 != PARSE
        stdout, _, client = cli("single", [_ok(PARSE_875), _ok(TEXT)], capsys)
        assert ECHO_875 in stdout
        sent = client.requests[1]["messages"][0]["content"]
        assert ECHO_875 in sent and APPLIED_875 in sent

    def test_on_the_page(self, monkeypatch):
        echo, applied = ECHO_875, APPLIED_875
        client = Scripted([_ok(PARSE_875), _ok(TEXT)])
        at = _page(SWI_PAGE, client, monkeypatch)
        next(t for t in at.text_input if t.label == "Your what-if").input(REQUEST)
        next(b for b in at.button if b.label == "Interpret this").click().run()
        assert not at.exception
        cards = [m.value for m in at.markdown if "The model understood:</b>" in m.value]
        assert len(cards) == 1 and cards[0].endswith("<br>{}</div>".format(echo))
        next(b for b in at.button if b.label == "Confirm and run").click().run()
        assert not at.exception
        sent = client.requests[1]["messages"][0]["content"]
        assert echo in sent and applied in sent

    def test_the_sample_prompts_are_unchanged(self, base):
        system, user = _single_prompt(base)
        rows, spreads, _ = _three_case(base)
        system3, user3 = _three_case_prompt(rows, spreads)
        assert {"single system": _sha(system), "single user": _sha(user),
                "three-case system": _sha(system3),
                "three-case user": _sha(user3)} == SAMPLE_PROMPTS
        assert "by 20 percent." in user and "20 percent lower" in user

    def test_the_stored_example_keeps_its_old_echo(self):
        from src.hashing import file_sha256
        from streamlit_app.lib.example_run import EXAMPLE
        lib = ROOT / "streamlit_app" / "lib"
        for name, digest in EXAMPLE_SHA256.items():
            assert file_sha256(lib / name) == digest, name
        assert "reduce Marketing Spend by 20 percent" in str(EXAMPLE)


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10e.py").read_text(encoding="utf-8")
