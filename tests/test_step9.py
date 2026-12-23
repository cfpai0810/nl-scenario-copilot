"""Step 9: the P7 engineering kit on Project 4, line by line.

9a  the model, claude-sonnet-5-5: one function makes every model call, the
    request it sends, and every reply kind on the three call paths (the
    parse, the single what-if's explanation and the three-case explanation),
    on the command line and on the pages;
9b  the figure check (src/checks.py, P7's, byte for byte) on both
    explanations: the stored examples' flags, the seeded error, the box on
    the page, the audit line and the sign-off record;
9c  hash lineage: one hash of an input file, the input files in the audit,
    the outputs and the sign-off record;
9d  the lock files and CI (the network guard and the count are in
    test_guard.py and test_counts.py);
9e  the README and the How it's built page;
9f  the fixed campaign spend sentence;
9g  the live check's text and seconds, and the words that were no longer
    true;
9h  the cost and time sentences built from the measured runs, and money
    figures also registered as the prompts write them.

No test reaches the network or needs a key: a fake client plays the model.
"""

import ast
import json
import re
import shutil
from pathlib import Path

import anthropic
import pytest

from tests import step9_fakes as fakes

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "streamlit_app"
SWI_PAGE = APP_DIR / "views" / "single_what_if.py"
TC_PAGE = APP_DIR / "views" / "three_case.py"

INPUTS = {
    "data/actuals_ytd.csv":
        "e7bb8224d1e87bbd9997e5a0d1b4f2b06de5bce22e03d052066d00b51b9ae7b7",
    "data/driver_table.csv":
        "6439e704a7a4e9fb7d9075ec92c383d6c66a352e45e69f8207291805f31ae921",
    "data/operational_actuals.csv":
        "7ecf6a5ed8673f7b9ea7c05e1b63b1373551dd64de5915397e4f29b29f98526b",
    "data/headcount_schedule.csv":
        "5a678397460f5d8c92f282c8b3309276ef9dedef3d687a28c70453cbce9ea914",
    "data/customer_targets.csv":
        "5098cbc160cfcacfc1c5a1b3b7a83d76d131d22357ec00242af6262876a8ba6d",
}
CHECKS_SHA256 = "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba"
TEST_CHECKS_SHA256 = "b6d23f166d3c8120b3de365640bc412cc61d6a6682060ae6772c47f26b167adb"
HASHING_SHA256 = "c76f79d0ee93bb35e532085153c91cf52811dc79ac313d3a1a13748da907b9dd"

# The stored single what-if's flags, exactly (the brief's 9b.8): the engine
# cut new customers by 20 percent, so Marketing Spend fell by 14.4 percent
EXAMPLE_FLAGS = [("numeric", "20 percent", "Marketing Spend")]
# The stored three-case run's flags (not in 9b.8; pinned so a change shows):
# a difference the model took of two rounded figures, a rounded "roughly
# 30,000", and three COGS figures bound to "revenue", the nearest name, in
# "COGS as a percent of revenue"
THREE_CASE_FLAGS = [
    ("numeric", "30,154", None),
    ("numeric", "30,000", "EBIT"),
    ("numeric", "0.28 percentage points", "Revenue"),
    ("numeric", "42.08 percent", "Revenue"),
    ("numeric", "41.52 percent", "Revenue"),
]
# Today's cost lines for the worked examples, at claude-sonnet-4-6's rates
EXAMPLE_COST_LINE = (
    "2,274 tokens (1,926 in + 348 out). Estimated cost about EUR 0.01 (about "
    "USD 0.01 at an assumed 1.08 USD/EUR). This is an estimate; your actual "
    "cost is billed by Anthropic.")
THREE_CASE_COST_LINE = (
    "729 tokens (327 in + 402 out). Estimated cost less than EUR 0.01 (less "
    "than USD 0.01 at an assumed 1.08 USD/EUR). This is an estimate; your "
    "actual cost is billed by Anthropic.")

REQUEST = "Cut marketing spend by 20 percent"
# The parse's reply: the scenario, whole and in two blocks
PARSE = ('```json\n{"changes": [{"target": "Marketing Spend", "operation": '
         '"scale_schedule", "value": 0.8, "periods": "all"}], '
         '"ambiguity_note": "", "confidence": "high"}\n```')
PARSE_FIRST, PARSE_SECOND = PARSE[:40], PARSE[40:]
# An explanation of the single what-if, whole and in two blocks; the check
# finds nothing in it
TEXT = "Marketing Spend falls by 76,800 and EBIT rises to 618,991."
FIRST, SECOND = "Marketing Spend falls by 76,800 ", "and EBIT rises to 618,991."
# An explanation of a three-case run
TEXT3 = "The three cases flex COGS together. The realistic case is the base plan."
FIRST3, SECOND3 = "The three cases flex COGS together. ", "The realistic case is the base plan."
REQUEST_KEYS = {"model", "max_tokens", "messages", "output_config", "system"}


def _ok(text):
    return fakes.reply([fakes.text_block(text)])


def _paths():
    """(path, name, the outcomes in call order, code, the explanation shown).
    Each reply kind and each API error, on each call path: the parse (whose
    text is the scenario, then a plain explanation), the single what-if's
    explanation, and the three-case explanation."""
    cases = []
    for name, outcome, code, shown in fakes.every_outcome(PARSE, PARSE_FIRST, PARSE_SECOND):
        cases.append(("parse", name, [outcome, _ok(TEXT)], code,
                      TEXT if code is None else None))
    for name, outcome, code, shown in fakes.every_outcome(TEXT, FIRST, SECOND):
        cases.append(("explain", name, [_ok(PARSE), outcome], code, shown))
    for name, outcome, code, shown in fakes.every_outcome(TEXT3, FIRST3, SECOND3):
        cases.append(("three-case", name, [outcome], code, shown))
    return cases


PATHS = _paths()
PATH_IDS = ["{}: {}".format(path, name) for path, name, *_ in PATHS]


class Scripted(fakes.RecordingClient):
    """The fake client, answering each call with the next outcome in turn
    (the last one again once they run out)."""

    def __init__(self, outcomes):
        super().__init__(None)
        self.outcomes = list(outcomes)

    def create(self, **kwargs):
        self.requests.append(kwargs)
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def _stand_in_key_accepted(monkeypatch):
    """The key gate takes the stand-in key as complete; every other key is
    judged by its real check."""
    from streamlit_app.lib import claude_client, key_gate
    real = claude_client.looks_like_anthropic_key
    monkeypatch.setattr(key_gate, "looks_like_anthropic_key", lambda key: (
        (key or "").strip().startswith(fakes.STAND_IN_KEY) or real(key)))


@pytest.fixture
def read(monkeypatch):
    """Every text the figure check reads while the test runs."""
    import src.figures
    texts = []
    real_check = src.figures.check

    def check(text, run):
        texts.append(text)
        return real_check(text, run)

    monkeypatch.setattr(src.figures, "check", check)
    return texts


def _example_texts():
    from src import figures
    from streamlit_app.lib.example_run import EXAMPLE
    from streamlit_app.lib.example_three_case import THREE_CASE_EXAMPLE as T
    return {figures.explained_text(EXAMPLE["takeaways"], EXAMPLE["explanation"]),
            figures.explained_text(T["takeaways"], T["explanation"])}


@pytest.fixture(scope="module")
def base():
    import main
    return main.load_base_model()


@pytest.fixture
def cli(tmp_path, monkeypatch, base, read):
    """Runs a menu path as the command line does, with a scripted fake client
    and the outputs in a temporary folder. Returns (stdout, the audit lines,
    the client)."""
    import main
    import src.step3_scenario_parser as parser
    import src.step6_explainer as explainer
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(explainer, "OUTPUT_DIR", out)
    monkeypatch.setattr(explainer, "AUDIT_LOG", out / "audit_log.jsonl")

    def run(path, outcomes, capsys):
        client = Scripted(outcomes)
        monkeypatch.setattr(parser, "client", client)
        monkeypatch.setattr(explainer, "client", client)
        if path == "three-case":
            answers = iter(["2", "1", "y"])     # COGS margin, auto-populate, use them
            main.run_menu_path(lambda b: main.path_three_case(
                b, ask=lambda _: next(answers), confirm=lambda _: "y"), base)
        else:
            main.run_menu_path(lambda b: main.path_single(
                b, ask=lambda _: "a", confirm=lambda _: "y"), base)
        stdout = capsys.readouterr().out
        audit = out / "audit_log.jsonl"
        lines = ([json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
                 if audit.exists() else [])
        return stdout, lines, client
    return run


def _page(page, client, monkeypatch):
    """A tool page with the fake client behind the key gate and a key entered."""
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key=None, **kwargs: client)
    at = AppTest.from_file(str(page), default_timeout=120).run()
    at.text_input(key="byo_api_key").input(fakes.STAND_IN_KEY).run()
    return at


def _live(path, outcomes, monkeypatch):
    """The page of a call path, run to its result (or its failure)."""
    client = Scripted(outcomes)
    if path == "three-case":
        at = _page(TC_PAGE, client, monkeypatch)
        at.multiselect[0].set_value(["COGS margin"]).run()
        next(b for b in at.button if b.label == "Derive cases").click().run()
        next(b for b in at.button if b.label == "Confirm and run").click().run()
    else:
        at = _page(SWI_PAGE, client, monkeypatch)
        next(t for t in at.text_input if t.label == "Your what-if").input(REQUEST)
        next(b for b in at.button if b.label == "Interpret this").click().run()
        confirm = [b for b in at.button if b.label == "Confirm and run"]
        if confirm:
            confirm[0].click().run()
    assert not at.exception, at.exception
    return at, client


def _result(at, path):
    return at.session_state["tc_result" if path == "three-case" else "result"]


def _live_markdown(at):
    return [m.value for m in at.tabs[1].markdown]


def _boxes(values):
    return [v for v in values if "Figures and words to check" in v]


# =============================================================================
# 9a: the model
# =============================================================================

class Test9aTheModel:
    def test_line1_the_model_block(self):
        import config
        assert (config.MODEL, config.EFFORT, config.MAX_TOKENS) == (
            "claude-sonnet-5-5", "medium", 16000)

    def test_line2_no_file_names_a_model_but_config(self):
        named = re.compile(r"claude-(?:sonnet|opus|haiku)|\b(?:Sonnet|Opus|Haiku)\s+\d",
                           re.IGNORECASE)
        places = [ROOT / "main.py", ROOT / "review.py"] + [
            path for folder in ("src", "streamlit_app", "scripts")
            for path in sorted((ROOT / folder).rglob("*")) if path.is_file()]
        found = []
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if "__pycache__" in rel or not path.exists():
                continue
            if named.search(path.read_text(encoding="utf-8", errors="replace")):
                found.append(rel)
        assert found == []
        # The stored examples do not name the model that wrote them, so
        # config.py keeps it for their cost lines
        import config
        assert config.EXAMPLE_MODEL == "claude-sonnet-4-6"

    def test_line3_one_place_calls_the_model(self):
        skip = {".git", "tests", "__pycache__", "venv", ".venv", "output", "generated"}
        found = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or skip & set(path.relative_to(ROOT).parts):
                continue
            if path.suffix not in (".py", ".md", ".txt", ".toml", ".yml", ".yaml", ".cfg"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [path.relative_to(ROOT).as_posix()] * text.count("messages.create")
        assert found == ["src/model_call.py"]

    @staticmethod
    def _request_is_the_kit(request):
        assert set(request) == REQUEST_KEYS
        assert request["model"] == "claude-sonnet-5-5"
        assert request["max_tokens"] == 16000
        assert request["output_config"] == {"effort": "medium"}
        assert not {"temperature", "top_p", "top_k", "thinking"} & set(request)
        assert [m["role"] for m in request["messages"]] == ["user"]

    def test_line4_the_requests_on_the_command_line(self, cli, capsys):
        _, _, client = cli("single", [_ok(PARSE), _ok(TEXT)], capsys)
        _, _, three = cli("three-case", [_ok(TEXT3)], capsys)
        assert len(client.requests) == 2 and len(three.requests) == 1
        for request in client.requests + three.requests:
            self._request_is_the_kit(request)

    def test_line4_the_requests_on_the_pages(self, monkeypatch):
        _, client = _live("explain", [_ok(PARSE), _ok(TEXT)], monkeypatch)
        _, three = _live("three-case", [_ok(TEXT3)], monkeypatch)
        assert len(client.requests) == 2 and len(three.requests) == 1
        for request in client.requests + three.requests:
            self._request_is_the_kit(request)

    @pytest.mark.parametrize("path, name, outcomes, code, shown", PATHS, ids=PATH_IDS)
    def test_line5_every_outcome_on_the_command_line(self, cli, capsys, read, path, name,
                                                     outcomes, code, shown):
        from streamlit_app.lib.errors import model_failure_message
        stdout, lines, _ = cli("three-case" if path == "three-case" else "single",
                               outcomes, capsys)
        assert "Traceback" not in stdout
        if code is None:
            assert shown in stdout
            assert stdout.index(shown) < stdout.index("FIGURES AND WORDS TO CHECK")
            assert len(read) == 1 and read[0].endswith(shown)
            (line,) = lines
            assert "figure_check" in line
        else:
            # One plain line; nothing shown as an explanation, no record of a
            # finished run, and the check never runs on a text that does not exist
            assert stdout.rstrip().endswith(
                "[ERROR] " + model_failure_message(code).replace("`", ""))
            assert "EXPLANATION (" not in stdout and "\nANALYSIS\n" not in stdout
            assert lines == [] and read == []

    @pytest.mark.parametrize("path, name, outcomes, code, shown", PATHS, ids=PATH_IDS)
    def test_line5_every_outcome_on_the_page(self, monkeypatch, read, path, name,
                                             outcomes, code, shown):
        from streamlit_app.lib.errors import model_failure_message
        at, _ = _live(path, outcomes, monkeypatch)
        examples = _example_texts()
        live_reads = [text for text in read if text not in examples]
        boxes = _boxes(_live_markdown(at))
        if code is None:
            assert _result(at, path)["explanation"] == shown
            assert len(live_reads) == 1 and live_reads[0].endswith(shown)
            assert len(boxes) == 2       # under the explanation, and in the sign-off
            assert not at.error
        else:
            assert [e.value for e in at.error] == [model_failure_message(code)]
            assert "Traceback" not in at.error[0].value
            assert not _result(at, path)
            assert live_reads == [] and boxes == []
            assert not at.session_state["audit_runs"]

    def test_line5_each_code_has_one_plain_message(self):
        from streamlit_app.lib.errors import MODEL_FAILURE_MESSAGES
        for code in ("model_refused", "reply_cut_off", "unreadable_reply"):
            message = MODEL_FAILURE_MESSAGES[code]
            assert message and "{" not in message and "Traceback" not in message

    def test_line6_live_cost_at_two_and_ten_dollars(self, monkeypatch):
        from streamlit_app.lib.cost import estimate_cost
        cost = estimate_cost(1_000_000, 1_000_000, model="claude-sonnet-5-5")
        assert round(cost["usd"], 6) == 12.0
        assert round(estimate_cost(1_000_000, 0, model="claude-sonnet-4-6")["usd"], 6) == 3.0
        # A live run is costed at the rates of the model that served it: the
        # parse and the explanation, half a million tokens each way apiece
        half = fakes.reply([fakes.text_block(PARSE)], input_tokens=500_000,
                           output_tokens=500_000)
        text = fakes.reply([fakes.text_block(TEXT)], input_tokens=500_000,
                           output_tokens=500_000)
        at, _ = _live("explain", [half, text], monkeypatch)
        captions = [c.value for c in at.tabs[1].caption]
        assert any("about USD 12.00" in c for c in captions)

    def test_line6_the_worked_example_cost_lines_are_unchanged(self):
        from config import EXAMPLE_MODEL
        from streamlit.testing.v1 import AppTest
        from streamlit_app.lib.cost import format_cost
        from streamlit_app.lib.example_run import EXAMPLE
        from streamlit_app.lib.example_three_case import THREE_CASE_EXAMPLE as T
        assert format_cost(EXAMPLE["tokens_in"], EXAMPLE["tokens_out"],
                           model=EXAMPLE_MODEL) == EXAMPLE_COST_LINE
        assert format_cost(T["tokens_in"], T["tokens_out"],
                           model=EXAMPLE_MODEL) == THREE_CASE_COST_LINE
        at = AppTest.from_file(str(SWI_PAGE), default_timeout=120).run()
        assert EXAMPLE_COST_LINE in [c.value for c in at.tabs[0].caption]
        at = AppTest.from_file(str(TC_PAGE), default_timeout=120).run()
        assert THREE_CASE_COST_LINE in [c.value for c in at.tabs[0].caption]


# =============================================================================
# 9b: the figure check
# =============================================================================

def _example_flags():
    from src import figures
    from streamlit_app.lib.example_run import EXAMPLE
    text = figures.explained_text(EXAMPLE["takeaways"], EXAMPLE["explanation"])
    return text, figures.single_example(EXAMPLE)


class Test9bTheCheck:
    def test_line7_the_check_is_p7s_byte_for_byte(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == CHECKS_SHA256
        assert file_sha256(ROOT / "tests" / "test_checks.py") == TEST_CHECKS_SHA256

    def test_line8_the_stored_examples_flags(self):
        from src import figures
        from streamlit_app.lib.example_three_case import THREE_CASE_EXAMPLE as T
        text, run = _example_flags()
        assert [(f.kind, f.text, f.figure) for f in figures.check(text, run)] == EXAMPLE_FLAGS
        text3 = figures.explained_text(T["takeaways"], T["explanation"])
        assert [(f.kind, f.text, f.figure) for f in
                figures.check(text3, figures.three_case_example(T))] == THREE_CASE_FLAGS

    def test_line9_the_seeded_error_is_flagged(self):
        from src import figures
        text, run = _example_flags()
        assert text.count("from 542,191 to 618,991") == 2
        seeded = text.replace("from 542,191 to 618,991", "from 542,191 to 619,891")
        found = [(f.kind, f.text, f.figure) for f in figures.check(seeded, run)]
        assert [f for f in found if f not in EXAMPLE_FLAGS] == [("numeric", "619,891", "EBIT")]

    @pytest.mark.parametrize("page", [SWI_PAGE, TC_PAGE], ids=["single", "three-case"])
    def test_line10_the_box_on_the_worked_examples(self, page):
        from streamlit.testing.v1 import AppTest
        from src import figures
        from streamlit_app.lib.example_run import EXAMPLE
        from streamlit_app.lib.example_three_case import THREE_CASE_EXAMPLE as T
        from streamlit_app.lib.figure_box import figure_box_html
        if page == SWI_PAGE:
            flags = figures.check(*_example_flags())
        else:
            flags = figures.check(figures.explained_text(T["takeaways"], T["explanation"]),
                                  figures.three_case_example(T))
        at = AppTest.from_file(str(page), default_timeout=120).run()
        boxes = _boxes([m.value for m in at.tabs[0].markdown])
        assert boxes == [figure_box_html(flags)]
        for flag in flags:
            assert flag.reason.replace("'", "&#x27;") in boxes[0]
        assert EXAMPLE["request"]    # the stored example is read, never changed

    @pytest.mark.parametrize("path", ["explain", "three-case"])
    def test_line10_live_run_box_audit_and_signoff(self, monkeypatch, path):
        from streamlit_app.lib.figure_box import figure_box_html
        if path == "explain":
            wrong, prefix = "619,891", "swi_"
            outcomes = [_ok(PARSE), _ok("EBIT rises to 619,891.")]
        else:
            wrong, prefix = "1,234", "tc_"
            outcomes = [_ok("EBIT is 1,234 in the pessimistic case.")]
        at, _ = _live(path, outcomes, monkeypatch)
        flags = _result(at, path)["figure_flags"]
        assert [(f.kind, f.text) for f in flags] == [("numeric", wrong)]
        assert _live_markdown(at).count(figure_box_html(flags)) == 2
        (row,) = at.session_state["audit_runs"]
        assert row["figure_check"] == [{"kind": f.kind, "text": f.text, "figure": f.figure,
                                        "reason": f.reason} for f in flags]
        assert row["checks_sha256"] == CHECKS_SHA256
        at.text_input(key=prefix + "reviewer").input("A. Reviewer").run()
        at.text_input(key=prefix + "sign").input("SIGN").run()
        at.button(key=prefix + "btn_signoff").click().run()
        assert not at.exception
        (row,) = at.session_state["audit_runs"]
        assert row["status"] == "final"
        assert row["acknowledged_flags"] == row["figure_check"]

    def test_line10_the_command_line_audit_and_review(self, cli, capsys, monkeypatch):
        import review
        import src.step6_explainer as explainer
        from src.lineage import text_sha256
        seeded = "EBIT rises to 619,891."
        stdout, (line,), _ = cli("single", [_ok(PARSE), _ok(seeded)], capsys)
        assert "'619,891' matches no figure for EBIT." in stdout
        assert [f["text"] for f in line["figure_check"]] == ["619,891"]
        assert line["checks_sha256"] == CHECKS_SHA256
        # review.py is the command line's sign-off: it lists the flags first
        monkeypatch.setattr(review, "AUDIT_LOG", explainer.AUDIT_LOG)
        monkeypatch.setattr("builtins.input", lambda _: "y")
        review.mark_reviewed("A. Reviewer")
        assert "'619,891' matches no figure for EBIT." in capsys.readouterr().out
        signed = json.loads(explainer.AUDIT_LOG.read_text(encoding="utf-8").splitlines()[-1])
        assert signed["acknowledged_flags"] == line["figure_check"]
        assert signed["input_files"] == INPUTS
        assert signed["signed_text_sha256"] == text_sha256(seeded)

    def test_line11_no_figure_name_is_a_short_word(self, base):
        from src import figures
        from src.step5_scenario_engine import apply_changes, compute_deltas, run_forecast
        from src.step4_validator import validate_change
        change = validate_change({"target": "Marketing Spend", "operation": "scale_schedule",
                                  "value": 0.8, "periods": "all"},
                                 forecast_periods=base["forecast_periods"])[2]
        scenario, _, base_context, po, vo = apply_changes(base, [change])
        deltas = compute_deltas(run_forecast(base), run_forecast(scenario, po, vo))
        run = figures.single(deltas, base_context=base_context, changes=[change])
        names = {f.name.lower() for f in run.figures}
        _, example = _example_flags()
        names |= {f.name.lower() for f in example.figures}
        assert not names & set(figures.SHORT_WORDS)
        every = {n.lower() for group in (*figures.LINE_NAMES.values(),
                                         *figures.SCHEDULE_NAMES.values()) for n in group}
        assert not every & set(figures.SHORT_WORDS)
        assert figures.SHORT_WORDS == ("a", "an", "as", "at", "by", "in", "is", "it", "of",
                                       "on", "or", "the", "to")

    def test_the_check_never_changes_the_text(self):
        from src import figures
        text, run = _example_flags()
        before = str(text)
        figures.check(text, run)
        assert text == before


# =============================================================================
# 9c: hashes
# =============================================================================

class Test9cHashes:
    def test_line12_one_hash_of_an_input_file(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "hashing.py") == HASHING_SHA256
        offenders = []
        places = [ROOT / "main.py", ROOT / "review.py", ROOT / "config.py"] + [
            p for folder in ("src", "streamlit_app", "scripts")
            for p in (ROOT / folder).rglob("*.py")]
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if rel == "src/hashing.py" or not path.exists():
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in ("file_digest",) or (name == "new" and node.args and getattr(
                        node.args[0], "value", None) == "sha256"):
                    offenders.append(rel)
                if name == "sha256":
                    # A hash of a text is fine: its argument is the text, encoded
                    arg = node.args[0] if node.args else None
                    encoded = (isinstance(arg, ast.Call)
                               and getattr(arg.func, "attr", "") == "encode")
                    if not encoded:
                        offenders.append(rel)
        assert offenders == []

    def test_line13_a_sample_run_on_the_command_line(self, cli, capsys):
        _, (line,), _ = cli("single", [_ok(PARSE), _ok(TEXT)], capsys)
        assert line["input_files"] == INPUTS
        # The older field keeps its meaning and its values
        assert line["input_hashes"] == {
            key: "sha256:" + INPUTS["data/" + name] for key, name in (
                ("actuals", "actuals_ytd.csv"), ("drivers", "driver_table.csv"),
                ("operational", "operational_actuals.csv"),
                ("headcount", "headcount_schedule.csv"),
                ("customer", "customer_targets.csv"))}
        _, lines, _ = cli("three-case", [_ok(TEXT3)], capsys)
        assert lines[-1]["analysis_type"] == "three-case"
        assert lines[-1]["input_files"] == INPUTS

    def test_line13_the_pages_give_the_same_hashes(self, cli, capsys, monkeypatch):
        _, (line,), _ = cli("single", [_ok(PARSE), _ok(TEXT)], capsys)
        at, _ = _live("explain", [_ok(PARSE), _ok(TEXT)], monkeypatch)
        (row,) = at.session_state["audit_runs"]
        assert row["input_files"] == line["input_files"] == INPUTS
        at, _ = _live("three-case", [_ok(TEXT3)], monkeypatch)
        (row,) = at.session_state["audit_runs"]
        assert row["input_files"] == INPUTS

    def test_line14_one_byte_changes_only_its_own_hash(self, tmp_path):
        from src import lineage
        copies = []
        for rel in INPUTS:
            copy = tmp_path / Path(rel).name
            shutil.copyfile(ROOT / rel, copy)
            copies.append(copy)
        before = lineage.input_files(copies)
        assert list(before.values()) == list(INPUTS.values())
        target = copies[1]
        data = bytearray(target.read_bytes())
        data[-2] = data[-2] ^ 1
        target.write_bytes(bytes(data))
        after = lineage.input_files(copies)
        changed = [k for k in before if before[k] != after[k]]
        assert changed == [lineage.path_key(target)]

    def test_line14_one_character_changes_only_the_signed_hash(self):
        from src import lineage
        signed = lineage.signoff_links(flags=[{"text": "x"}], input_files_used=INPUTS,
                                       signed_text=TEXT)
        other = lineage.signoff_links(flags=[{"text": "x"}], input_files_used=INPUTS,
                                      signed_text=TEXT.replace("EBIT", "Ebit", 1))
        assert [k for k in signed if signed[k] != other[k]] == ["signed_text_sha256"]

    @pytest.mark.parametrize("path", ["explain", "three-case"])
    def test_the_signoff_record_links_it_up(self, monkeypatch, path):
        from src import lineage
        text = TEXT if path == "explain" else TEXT3
        outcomes = [_ok(PARSE), _ok(TEXT)] if path == "explain" else [_ok(TEXT3)]
        prefix = "swi_" if path == "explain" else "tc_"
        at, _ = _live(path, outcomes, monkeypatch)
        at.text_input(key=prefix + "reviewer").input("A. Reviewer").run()
        at.text_input(key=prefix + "sign").input("SIGN").run()
        at.button(key=prefix + "btn_signoff").click().run()
        (row,) = at.session_state["audit_runs"]
        assert row["status"] == "final"
        assert row["input_files"] == INPUTS
        assert row["signed_text_sha256"] == lineage.text_sha256(text)

    def test_the_outputs_carry_the_hashes(self, cli, capsys):
        from src import lineage
        from streamlit_app.lib.example_run import EXAMPLE
        from streamlit_app.lib.web_emit import scenario_pdf_bytes, three_case_csv_bytes
        from tests.test_pipeline import _pdf_text
        _, (line,), _ = cli("single", [_ok(PARSE), _ok(TEXT)], capsys)
        csv = Path(line["csv_file"]).read_text(encoding="utf-8")
        for rel, sha in INPUTS.items():
            assert "{},{}\n".format(rel, sha) in csv
        assert csv.startswith("line,base,scenario,delta,pct\n")
        rows = [{"line": "Operating Profit (EBIT)", "base": 1.0,
                 "Pessimistic": 0.5, "Pessimistic_delta": -0.5, "Realistic": 1.0,
                 "Realistic_delta": 0.0, "Optimistic": 1.5, "Optimistic_delta": 0.5}]
        web_csv = three_case_csv_bytes(rows).decode("utf-8")
        for rel, sha in INPUTS.items():
            assert "{},{}\r\n".format(rel, sha) in web_csv
        pdf = _pdf_text(scenario_pdf_bytes(
            EXAMPLE["request"], EXAMPLE["echo"], EXAMPLE["deltas"], EXAMPLE["analysis"],
            EXAMPLE["held_constant"], EXAMPLE["explanation"], [], EXAMPLE["takeaways"]))
        for rel, sha in INPUTS.items():
            assert "{} SHA-256 {}".format(rel, lineage.short(sha)) in pdf
            assert sha not in pdf
        assert "FIGURES AND WORDS TO CHECK" in pdf


# =============================================================================
# 9d: the lock files and CI
# =============================================================================

class Test9dSuiteAndCI:
    def test_line15_the_lock_files_are_exact_pins(self):
        pin = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][^\s;]*$")
        for name in ("requirements.txt", "requirements-dev.txt"):
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                assert (not line or line.startswith("#") or line.startswith("-r ")
                        or pin.match(line)), (name, line)

    def test_line16_ci_runs_on_both_pythons_without_secrets(self):
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        assert "python-version: [\"3.13\", \"3.14\"]" in workflow
        assert "permissions:\n  contents: read" in workflow
        assert "push:" in workflow and "pull_request:" in workflow
        assert "secrets" not in workflow
        assert "pip install -r requirements.txt -r requirements-dev.txt" in workflow


class Test9dTheRealKeyCheck:
    """The key gate's own format check, unpatched. The stand-in key never
    starts with a real key's prefix, and the autouse fixtures let it through
    key_gate only; here claude_client's function runs as the app runs it."""

    def test_the_prefix_is_pinned_by_its_parts(self):
        from streamlit_app.lib import claude_client
        assert claude_client.KEY_PREFIX == "-".join(("sk", "ant", ""))

    def test_the_real_check_accepts_a_whole_key_and_rejects_the_rest(self, monkeypatch):
        # The prefix is a stand-in, so no test key starts with the real one;
        # the function reads it at each call
        from streamlit_app.lib import claude_client
        monkeypatch.setattr(claude_client, "KEY_PREFIX", "stand-in-")
        check = claude_client.looks_like_anthropic_key
        assert check("stand-in-" + "x" * 90) is True
        assert check("  stand-in-" + "x" * 90 + "  ") is True
        # Too short with the right prefix (the length rule), the wrong
        # prefix, and no key at all
        for key in ("stand-in-x", "other-" + "x" * 90, "", None):
            assert not check(key), key


# =============================================================================
# 9e: the docs
# =============================================================================

class Test9eDocs:
    def test_line18_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for said in ("claude-sonnet-5-5", "effort medium", "Figures and words to check",
                     "flags for the reviewer and never blocks", "P7's check, byte for byte",
                     "Numbers spelt out in words are not read",
                     "A number binds to the nearest figure name in its clause",
                     "need a favourable and an adverse movement", "input_files",
                     "signed_text_sha256", "CI runs the suite on Python 3.13 and 3.14",
                     "20 percent"):
            assert said in readme, said

    def test_line18_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP_DIR / "views" / "how_its_built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for said in ("claude-sonnet-5-5", "effort medium", "Figures and words to check",
                     "never blocks", "P7's check, byte for byte",
                     "Numbers spelt out in words are not read", "SHA-256",
                     "Python 3.13 and 3.14"):
            assert said in text, said


# =============================================================================
# 9f: the fixed campaign spend
# =============================================================================

CAMPAIGN = ("The fixed campaign spend is unchanged, so Marketing Spend moves by "
            "less than the change asked.")


class Test9fCampaignSpend:
    @pytest.mark.parametrize("operation, value", [
        ("scale_schedule", 0.8), ("set_schedule", 50.0), ("add_schedule", 10.0),
        ("shift_schedule", 1)], ids=["scale", "set", "add", "shift"])
    def test_line19_each_schedule_change_gains_the_sentence(self, base, operation, value):
        from src.step4_validator import validate_change
        from src.step5_scenario_engine import CAMPAIGN_HELD, apply_changes
        assert CAMPAIGN_HELD == CAMPAIGN
        status, reason, change = validate_change(
            {"target": "Marketing Spend", "operation": operation, "value": value,
             "periods": "all"}, forecast_periods=base["forecast_periods"])
        assert status == "OK", reason
        _, held_constant, *_ = apply_changes(base, [change])
        assert held_constant.count(CAMPAIGN) == 1

    def test_line19_other_changes_do_not(self, base):
        from src.step4_validator import validate_change
        from src.step5_scenario_engine import apply_changes
        for raw in ({"target": "Personnel Cost", "operation": "scale_schedule",
                     "value": 0.8, "periods": "all"},
                    {"target": "COGS", "operation": "scale_driver", "value": 1.05,
                     "periods": "all"}):
            change = validate_change(raw, forecast_periods=base["forecast_periods"])[2]
            _, held_constant, *_ = apply_changes(base, [change])
            assert CAMPAIGN not in held_constant

    def test_line19_the_stored_example_stays_as_it_is(self):
        from streamlit_app.lib.example_run import EXAMPLE
        assert CAMPAIGN not in EXAMPLE["held_constant"]


# =============================================================================
# Section 7: the owner's live check (scripts/live_check.py), with fakes only
# =============================================================================

def _live_check():
    """scripts/live_check.py as a module; each test replaces its git calls."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "live_check", ROOT / "scripts" / "live_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git_says(branch="step11", head="1" * 40, changed=""):
    answers = {("rev-parse", "--abbrev-ref", "HEAD"): branch,
               ("rev-parse", "HEAD"): head,
               ("status", "--porcelain", "--untracked-files=no"): changed}
    return lambda *args: answers[args]


def _never_built():
    pytest.fail("a client was built")


LIVE_LINE_KEYS = {"app", "call", "model_asked", "model_served", "stop_reason", "effort",
                  "input_tokens", "output_tokens", "code", "flags", "input_files",
                  "text", "seconds"}
# The key prefix, by its parts, so no file in the branch holds it whole
KEY_PREFIX = "-".join(("sk", "ant"))
# What the app shows of the parse in PARSE: its echo of what it understood,
# naming the schedule the change applies to (Step 10a)
ECHO = "You want to reduce the new-customer target behind Marketing Spend by 20 percent."


def _live_check_run(client, tmp_path, monkeypatch, ticks=None):
    """main() at the expected head with the fake client given: (lines, raw file).
    ticks, when given, are the clock's readings, in turn."""
    import dotenv
    from types import SimpleNamespace
    monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
    check = _live_check()
    monkeypatch.setattr(check, "_git", _git_says())
    monkeypatch.setattr(check, "build_client", lambda: client)
    if ticks is not None:
        clock = iter(ticks)
        monkeypatch.setattr(check, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    out = tmp_path / "results.jsonl"
    assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 0
    raw = out.read_text(encoding="utf-8")
    return [json.loads(line) for line in raw.splitlines()], raw


class TestLiveCheckGates:
    @pytest.mark.parametrize("git, said", [
        (dict(branch="main"), "not step11"),
        (dict(head="2" * 40), "the head is"),
        (dict(changed=" M config.py"), "a tracked file has changed"),
    ], ids=["another branch", "another head", "a changed file"])
    def test_it_stops_before_anything_is_sent(self, git, said, tmp_path, monkeypatch,
                                              capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says(**git))
        monkeypatch.setattr(check, "build_client", _never_built)
        out = tmp_path / "results.jsonl"
        assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 2
        printed = capsys.readouterr().out
        assert "Nothing was sent" in printed and said in printed
        assert not out.exists()

    def test_the_results_file_sits_outside_the_clone(self, tmp_path, monkeypatch, capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        monkeypatch.setattr(check, "build_client", _never_built)
        assert check.main(["--expect-head", "1" * 40,
                           "--out", str(ROOT / "results.jsonl")]) == 2
        assert "inside the clone" in capsys.readouterr().out
        assert not (ROOT / "results.jsonl").exists()
        assert check.out_problem(tmp_path / "results.jsonl") is None

    def test_the_client_is_anthropics_api_with_no_retries(self, monkeypatch):
        check = _live_check()
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
        client = check.build_client()
        assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
        assert client.max_retries == 0
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")
        with pytest.raises(SystemExit, match="Nothing was sent"):
            check.build_client()

    def test_it_names_no_model_and_reads_the_key_from_the_environment_only(self):
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "claude-" not in source
        assert source.count("ANTHROPIC_API_KEY") == 3
        assert 'os.environ.get("ANTHROPIC_API_KEY"' in source
        assert "getenv" not in source and "environ[" not in source

    def test_no_env_file_is_read(self, monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        _live_check()._no_env_file()
        assert dotenv.load_dotenv() is False


class TestLiveCheckLines:
    def test_one_line_per_call_with_its_text_and_no_key(self, tmp_path, monkeypatch, read):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        client = Scripted([_ok(PARSE), _ok(TEXT), _ok(TEXT3)])
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        # Step 11's redraft of the single what-if's explanation follows it
        # (its own tests are in test_step11); the three-case runs after it
        assert [line["call"] for line in lines] == [
            "parse", "explain", "redraft (single)", "three-case"]
        assert len(client.requests) == 4
        assert all(set(request) == REQUEST_KEYS for request in client.requests)
        redrafted = lines.pop(2)
        assert set(redrafted) == LIVE_LINE_KEYS | {"note", "attribution", "parent_sha256"}
        for line in lines:
            assert set(line) == LIVE_LINE_KEYS
            assert (line["app"], line["model_asked"], line["model_served"],
                    line["stop_reason"], line["effort"], line["code"]) == (
                "P4", "claude-sonnet-5-5", fakes.SERVED, "end_turn", "medium", None)
            assert line["input_files"] == INPUTS
        assert lines[0]["flags"] is None                  # the parse is not checked
        assert lines[1]["flags"] == [] and lines[2]["flags"] == []
        # The redraft is checked as the explanation was
        assert len(read) == 3
        # What the app shows for each call: the parse's echo, then each
        # explanation
        assert [line["text"] for line in lines] == [ECHO, TEXT, TEXT3]
        assert all(isinstance(line["seconds"], float) and line["seconds"] >= 0
                   for line in lines)
        assert "stand-in" not in raw and KEY_PREFIX not in raw and "request_id" not in raw

    def test_a_seeded_error_shows_in_the_line(self, tmp_path, monkeypatch):
        seeded = TEXT.replace("618,991", "619,891")
        lines, raw = _live_check_run(Scripted([_ok(PARSE), _ok(seeded), _ok(TEXT3)]),
                                     tmp_path, monkeypatch)
        assert [flag["text"] for flag in lines[1]["flags"]] == ["619,891"]

    @pytest.mark.parametrize("name, outcome, code, shown",
                             fakes.every_outcome(TEXT, FIRST, SECOND)[2:],
                             ids=[name for name, *_ in fakes.every_outcome(TEXT, FIRST,
                                                                           SECOND)[2:]])
    def test_a_failure_is_a_line_with_its_code(self, name, outcome, code, shown, tmp_path,
                                               monkeypatch):
        lines, raw = _live_check_run(Scripted([_ok(PARSE), outcome]), tmp_path, monkeypatch)
        assert [(line["call"], line["code"]) for line in lines] == [
            ("parse", None), ("explain", code), ("three-case", code)]
        assert lines[1]["flags"] is None and lines[2]["flags"] is None
        # A failure shows no text: its line's text is null
        assert [line["text"] for line in lines] == [ECHO, None, None]
        assert raw.count('"text": null') == 2


class TestLiveCheck9g:
    """9g.2: each line gains the text the app shows for its call (null for a
    failure) and the call's seconds; no line holds a request id or the key
    prefix."""

    def test_a_fake_replys_text_is_in_its_line(self, tmp_path, monkeypatch):
        shown = "A stand-in explanation of a few words."
        lines, raw = _live_check_run(Scripted([_ok(PARSE), _ok(shown), _ok(TEXT3)]),
                                     tmp_path, monkeypatch)
        assert lines[1]["text"] == shown

    def test_the_text_is_what_the_pages_and_the_command_line_show(
            self, tmp_path, monkeypatch, cli, capsys):
        outcomes = [_ok(PARSE), _ok(TEXT), _ok(TEXT3)]
        lines, _ = _live_check_run(Scripted(outcomes), tmp_path, monkeypatch)
        # Step 11's redraft line aside (test_step11 covers it)
        texts = [line["text"] for line in lines if line["call"] != "redraft (single)"]
        at, _ = _live("explain", [_ok(PARSE), _ok(TEXT)], monkeypatch)
        single = _result(at, "explain")
        at, _ = _live("three-case", [_ok(TEXT3)], monkeypatch)
        assert texts == [single["echo"], single["explanation"],
                         _result(at, "three-case")["explanation"]]
        stdout, _, _ = cli("single", [_ok(PARSE), _ok(TEXT)], capsys)
        assert ECHO in stdout and TEXT in stdout

    @pytest.mark.parametrize("name, outcome, code, shown",
                             fakes.every_outcome(PARSE, PARSE_FIRST, PARSE_SECOND)[2:],
                             ids=[name for name, *_ in fakes.every_outcome(
                                 PARSE, PARSE_FIRST, PARSE_SECOND)[2:]])
    def test_a_failed_parse_has_null_text(self, name, outcome, code, shown, tmp_path,
                                          monkeypatch):
        lines, raw = _live_check_run(Scripted([outcome, _ok(TEXT3)]), tmp_path,
                                     monkeypatch)
        assert [(line["call"], line["code"], line["text"]) for line in lines] == [
            ("parse", code, None), ("three-case", None, TEXT3)]

    def test_a_parse_with_nothing_to_run_has_null_text(self, tmp_path, monkeypatch):
        nothing = '```json\n{"changes": [], "ambiguity_note": "", "confidence": "low"}\n```'
        lines, raw = _live_check_run(Scripted([_ok(nothing), _ok(TEXT3)]), tmp_path,
                                     monkeypatch)
        assert [(line["call"], line["code"], line["text"]) for line in lines] == [
            ("parse", None, None), ("three-case", None, TEXT3)]

    def test_seconds_to_one_decimal_place(self, tmp_path, monkeypatch):
        lines, raw = _live_check_run(Scripted([_ok(PARSE), _ok(TEXT), _ok(TEXT3)]),
                                     tmp_path, monkeypatch,
                                     ticks=[100.0, 112.34, 200.0, 201.0, 300.0, 305.5])
        # The three calls of Step 10; Step 11's redraft times its own call
        assert [line["seconds"] for line in lines
                if line["call"] != "redraft (single)"] == [12.3, 1.0, 5.5]
        assert '"seconds": 12.3' in raw

    def test_no_line_holds_a_request_id(self, tmp_path, monkeypatch):
        replies = [_ok(PARSE), _ok(TEXT), _ok(TEXT3)]
        for number, reply in enumerate(replies):
            reply._request_id = "req_stand_in_{:04d}".format(number)
        lines, raw = _live_check_run(Scripted(replies), tmp_path, monkeypatch)
        assert "req_stand_in" not in raw and "request_id" not in raw
        assert not any("request" in key for line in lines for key in line)

    def test_the_key_prefix_is_never_in_the_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        lines, raw = _live_check_run(Scripted([_ok(PARSE), _ok(TEXT), _ok(TEXT3)]),
                                     tmp_path, monkeypatch)
        assert raw.count(KEY_PREFIX) == 0 and "stand-in" not in raw


# =============================================================================
# 9g.3: the words that were no longer true
# =============================================================================

def _prose(path):
    """A page's or README's words with adjacent string literals joined and
    whitespace collapsed, so a phrase split across source lines is found."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", text)
    return " ".join(text.split()).lower()


class Test9gWords:
    def test_no_page_or_readme_says_it_does_not_check_the_numbers(self):
        places = [ROOT / "README.md"] + sorted(APP_DIR.rglob("*.py"))
        found = [path.relative_to(ROOT).as_posix() for path in places
                 if "does not check the numbers" in _prose(path)]
        assert found == []
        home = _prose(APP_DIR / "Home.py")
        assert ("a figure check flags any number or direction word in that wording "
                "that the figures do not support. it never blocks, and signing "
                "acknowledges every flag.") in home


# =============================================================================
# 9h.1: claims from the measured run, never typed by hand
# =============================================================================

# The owner's live check, as the verdict's section 2 table gives it: the
# single what-if (the parse and the explanation) and one three-case run;
# since Step 10e, the Step 10 check of 13 December 2026
LIVE_CHECK = {
    "single": {"date": "13 December 2026", "model": "claude-sonnet-5-5",
               "input_tokens": 2902, "output_tokens": 801, "seconds": 6.6},
    "three_case": {"date": "13 December 2026", "model": "claude-sonnet-5-5",
                   "input_tokens": 635, "output_tokens": 459, "seconds": 3.4},
}
LIVE_SENTENCES = (
    "On the sample, a single what-if on 13 December 2026 used 2,902 input and 801 "
    "output tokens (thinking included), about 1.4 US cents at claude-sonnet-5-5's "
    "rates, and the model took 6.6 seconds.",
    "On the sample, a three-case run on 13 December 2026 used 635 input and 459 "
    "output tokens (thinking included), about 0.6 US cents at claude-sonnet-5-5's "
    "rates, and the model took 3.4 seconds.")
WHAT = (("single", "a single what-if"), ("three_case", "a three-case run"))
# A cost or time figure: US cents, a sub-unit amount of money, or seconds
COST_OR_TIME = re.compile(r"US cents|\d\s*cents?\b|(?:EUR|USD|US\$|\$|\u20ac)\s?0\.\d|"
                          r"\d+(?:\.\d+)?\s*seconds?\b", re.IGNORECASE)


def _rebuilt(entry, what="a run"):
    """The cost and time sentence, rebuilt here from a live check's entry and
    config.py's rates: the cents exact in Decimal, rounded half up to one
    decimal place; the seconds as measured, to one decimal place."""
    from decimal import ROUND_HALF_UP, Decimal
    from config import MODEL_RATES_USD_PER_MTOK
    rate_in, rate_out = MODEL_RATES_USD_PER_MTOK[entry["model"]]
    cents = ((Decimal(entry["input_tokens"]) * Decimal(str(rate_in))
              + Decimal(entry["output_tokens"]) * Decimal(str(rate_out)))
             / Decimal(10000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return ("On the sample, {} on {} used {:,} input and {:,} output tokens "
            "(thinking included), about {} US cents at {}'s rates, and the model "
            "took {:.1f} seconds.".format(what, entry["date"], entry["input_tokens"],
                                          entry["output_tokens"], cents, entry["model"],
                                          entry["seconds"]))


def _source(path):
    """A page's or README's text with adjacent string literals joined and
    whitespace collapsed, case kept."""
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", path.read_text(encoding="utf-8"))
    return " ".join(text.split())


def _no_other_cost_or_time_figure(built, rendered):
    """Every page's source and the README hold no cost or time figure but the
    built sentences (lib/cost.py is the builder itself), and neither does
    the rendered text given."""
    # The scan finds the kinds of line Step 9 typed by hand
    for typed in ("costs about 1.9 US cents", "costs about 2 US cents",
                  "Approximately EUR 0.02.", "Under 15 seconds."):
        assert COST_OR_TIME.search(typed), typed
    places = [ROOT / "README.md"] + [path for path in sorted(APP_DIR.rglob("*.py"))
                                     if path != APP_DIR / "lib" / "cost.py"]
    found = {}
    for path in places:
        said = _source(path)
        if path.name == "README.md":
            # A README is static, so a built sentence there is text (P1's test
            # holds it to the sentence built now). A page builds its sentence,
            # so a copy typed on a page is found.
            for sentence in built:
                said = said.replace(sentence, "")
        hits = COST_OR_TIME.findall(said)
        if hits:
            found[path.relative_to(ROOT).as_posix()] = hits
    assert found == {}
    for value in rendered:
        for sentence in built:
            value = value.replace(sentence, "")
        assert not COST_OR_TIME.search(value), value


def _home_markdown():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP_DIR / "Home.py"), default_timeout=180).run()
    assert not at.exception
    return [m.value for m in at.markdown]


class Test9hClaimsFromTheMeasuredRun:
    def test_live_check_is_the_measured_run(self):
        import config
        assert config.LIVE_CHECK == LIVE_CHECK
        # The single what-if is its two calls, summed, and so are its seconds
        assert (2135 + 767, 403 + 398, round(3.1 + 3.5, 1)) == (2902, 801, 6.6)

    def test_the_sentences_are_rebuilt_from_live_check_and_the_rates(self):
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        assert [str(live_check_cents(config.LIVE_CHECK[k])) for k, _ in WHAT] == ["1.4", "0.6"]
        built = tuple(_rebuilt(config.LIVE_CHECK[k], what) for k, what in WHAT)
        assert tuple(live_check_sentence(config.LIVE_CHECK[k], what)
                     for k, what in WHAT) == built == LIVE_SENTENCES

    def test_the_cents_round_half_up_at_one_place(self):
        """The rule in all five apps: the cents exact in Decimal, then half up
        to one decimal place. 1,250 input tokens at USD 2 per million are
        exactly 0.25 US cents: half up gives 0.3, half to even would give 0.2."""
        from decimal import Decimal
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        half = dict(config.LIVE_CHECK["single"], input_tokens=1250, output_tokens=0)
        assert live_check_cents(half) == Decimal("0.3")
        assert live_check_cents(dict(half, input_tokens=1249)) == Decimal("0.2")
        assert "about 0.3 US cents" in live_check_sentence(half)
        assert live_check_sentence(half) == _rebuilt(half)

    def test_the_home_page_gives_the_built_sentences(self):
        import config
        single, three = (_rebuilt(config.LIVE_CHECK[k], what) for k, what in WHAT)
        shown = [v for v in _home_markdown() if single in v or three in v]
        assert shown == [
            "What it costs. A single what-if makes two calls to Claude Sonnet, one to "
            "read your request and one to explain the result; a three-case run makes "
            "one call, to explain the result. " + single + " " + three + " It is a "
            "small amount, but it is not zero, so it is worth setting a spending "
            "limit in the console if you plan to run many."]

    def test_no_other_cost_or_time_figure_on_a_page_or_in_the_readme(self):
        import config
        _no_other_cost_or_time_figure(
            [_rebuilt(config.LIVE_CHECK[k], what) for k, what in WHAT], _home_markdown())
        home = _source(APP_DIR / "Home.py")
        assert "1.1 US cents" not in home and "0.7 US cents" not in home
        assert "three US dollars" not in home


# =============================================================================
# 9h.2: figures as the prompts write them
# =============================================================================

# A what-if whose Revenue sits at an exact half: the prompt writes 1,234.50
# and 1,300.50 half to even, as 1,234 and 1,300; the check alone would round
# them half up, to 1,235 and 1,301
HALF_DELTAS = [{"line": "Revenue", "base": 1234.5, "scenario": 1300.5,
                "delta": 66.0, "pct": 66.0 / 1234.5}]
HALF_TEXT = "Revenue is 1,234 in the base and 1,300 in the scenario."


class Test9hFiguresAsThePromptWritesThem:
    def test_the_prompt_writes_half_to_even(self):
        from src.step6_explainer import build_explain_prompt
        _, prompt = build_explain_prompt("r", "e", HALF_DELTAS, "sensitivity", [], "")
        assert "Revenue: base 1,234, scenario 1,300, change +66" in prompt

    def test_a_figure_written_as_the_prompt_writes_it_gives_no_flag(self):
        from src import figures
        assert figures.check(HALF_TEXT, figures.single(HALF_DELTAS)) == []
        # The half-up value is still a figure too
        assert figures.check("Revenue is 1,235 in the base.",
                             figures.single(HALF_DELTAS)) == []

    def test_without_the_prompts_value_it_would_be_flagged(self):
        from decimal import Decimal
        from src import figures
        from src.checks import check_text
        run = figures.single(HALF_DELTAS)
        kept = [f for f in run.figures if f.value not in (Decimal("1234"), Decimal("1300"))]
        assert [f.text for f in check_text(HALF_TEXT, kept, currency=run.currency,
                                           labels=run.labels)] == ["1,234", "1,300"]

    def test_only_an_exact_half_adds_a_figure(self):
        from decimal import Decimal
        from src.checks import COUNT, MONEY, PERCENT
        from src.figures import PROMPT_MONEY_FORMAT, _values
        assert PROMPT_MONEY_FORMAT == ".0f"
        assert _values(1234.5, MONEY, 2) == (Decimal("1234.5"), Decimal("1234"))
        assert _values(-30154.5, MONEY, 2) == (Decimal("-30154.5"), Decimal("-30154"))
        # -30,153.50 is -30,154 both ways, so nothing is added
        assert _values(-30153.5, MONEY, 2) == (Decimal("-30153.5"),)
        assert _values(1235.5, MONEY, 2) == (Decimal("1235.5"),)
        assert _values(30153.4, MONEY, 2) == (Decimal("30153.4"),)
        assert _values(12.5, PERCENT, 4) == (Decimal("12.5"),)
        assert _values(0.5, COUNT, 4) == (Decimal("0.5"),)

    def test_the_stored_examples_flags_do_not_change(self):
        from src import figures
        from streamlit_app.lib.example_three_case import THREE_CASE_EXAMPLE as T
        text, run = _example_flags()
        assert [(f.kind, f.text, f.figure) for f in figures.check(text, run)] == EXAMPLE_FLAGS
        text3 = figures.explained_text(T["takeaways"], T["explanation"])
        assert [(f.kind, f.text, f.figure) for f in
                figures.check(text3, figures.three_case_example(T))] == THREE_CASE_FLAGS
