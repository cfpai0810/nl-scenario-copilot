"""The owner's live check (Step 9, section 7; Step 10d; Step 11): the app's
model path on the sample, with the owner's own key.

    python scripts/live_check.py --expect-head <step11 head> --out <results.jsonl>

It runs the single what-if "Cut marketing spend by 20 percent" (the parse,
then the explanation) and one three-case run (Revenue and COGS, the cases
derived from history), through the app's own functions, so every request
goes through src/model_call.py as the app's do. The prompts are Step 10a's:
the explanation gives what was applied to the customer schedule and each
moved line's own change, and the three-case prompt gives each case's
difference from the base.

For each model call it writes one JSON line to --out: the model asked for
and the model served, the stop reason, the effort, the input and output
tokens, the failure code if any, the figure check's flags on the text the
app would show, the input files' SHA-256, the text (exactly what the app
would show for that call: the parse's echo of what it understood, or each
explanation; null for a failure, or for a parse that gives nothing to run)
and the seconds the call took, to one decimal place (Step 9g).

After the single what-if's explanation (Step 11) it asks for one redraft of
it, "redraft (single)", with the note in REDRAFTS, as the page's Redraft
with this note asks (streamlit_app/lib/redraft.py): the explanation only,
checked with the takeaways as the first was. Its line also holds its note,
its attribution flag (or null) and the SHA-256 of the draft it came from
(parent_sha256). An explanation that fails leaves no draft, so no redraft
is asked for. It writes no
key, no request id and no model text beyond what the app itself shows (a
flag quotes the words it flags, as the app's box does). It writes nothing
else, anywhere: no report, no CSV and no audit line.

Before anything is sent it checks that the clone is on branch step11, at
the head given, with no change to a tracked file; and that --out is outside
the clone. The key is read from ANTHROPIC_API_KEY only, and no .env file is
read. The client is built
for https://api.anthropic.com with no retries, whatever ANTHROPIC_BASE_URL
says.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

API_URL = "https://api.anthropic.com"
BRANCH = "step11"
APP = "P4"
# The redraft call (Step 11): its name and its note, exactly
REDRAFTS = [
    ("redraft (single)", "The lower new-customer target reflects pausing the "
                         "paid-search channel, agreed at the July steering meeting."),
]
NOTE_BY = "The owner (live check)"
REQUEST = "Cut marketing spend by 20 percent"
THREE_CASE_DRIVERS = ("Revenue", "COGS")


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()


def head_problems(expected_head: str) -> list[str]:
    """What stops the check before anything is sent: another branch, another
    head, or a change to a tracked file."""
    problems = []
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != BRANCH:
        problems.append("the clone is on {}, not {}".format(branch, BRANCH))
    head = _git("rev-parse", "HEAD")
    if head != expected_head:
        problems.append("the head is {}, not {}".format(head, expected_head))
    if _git("status", "--porcelain", "--untracked-files=no"):
        problems.append("a tracked file has changed")
    return problems


def out_problem(out: Path):
    """The results file must sit outside the clone."""
    try:
        out.resolve().relative_to(ROOT)
    except ValueError:
        return None
    return "the results file is inside the clone"


def _no_env_file():
    """The app's modules call load_dotenv(); here it reads nothing, so the key
    and every setting come from the environment the launcher set."""
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False


def build_client():
    """The owner's key from the environment only; api.anthropic.com, no retries."""
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY is not set. Nothing was sent.")
    return anthropic.Anthropic(api_key=key, base_url=API_URL, max_retries=0)


def _line(call, result, flags, input_files, text, seconds) -> dict:
    """One call's line: text is what the app shows for it (None for a
    failure), seconds the call's elapsed time."""
    from src import figures
    return {
        "app": APP, "call": call,
        "model_asked": result.model, "model_served": result.served_by,
        "stop_reason": result.stop_reason, "effort": result.effort,
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "code": result.code,
        "flags": None if flags is None else figures.flag_records(flags),
        "input_files": input_files,
        "text": text,
        "seconds": round(seconds, 1),
    }


class _Calls:
    """Keeps the CallResult of each call the app's functions make, and the
    seconds each took."""

    def __init__(self):
        import src.model_call as model_call
        self.results = []
        self.seconds = []
        self._real = model_call.call_model

    def __call__(self, client, **kwargs):
        started = time.monotonic()
        result = self._real(client, **kwargs)
        self.seconds.append(time.monotonic() - started)
        self.results.append(result)
        return result


def _redraft_lines(client, system_prompt, user_prompt, draft, takeaways,
                   run_figures, input_files) -> list[dict]:
    """The redraft of the single what-if's explanation (Step 11), asked with
    its note as the page asks, never retried: the explanation only, checked
    with the takeaways against the run's figures, as the first was."""
    from datetime import datetime, timezone
    from src import figures, lineage
    from src.review_note import Note, attribution_flag
    from streamlit_app.lib import redraft
    lines = []
    for call, said in REDRAFTS:
        note = Note(NOTE_BY, said, datetime.now(timezone.utc))
        _, _, result, seconds = redraft.ask(client, system_prompt, user_prompt, draft,
                                            note)
        flags = text = None
        if result.ok:
            text = result.text
            flags = figures.check(figures.explained_text(takeaways, text), run_figures)
        line = _line(call, result, flags, input_files, text, seconds)
        line.update({"note": note.text,
                     "attribution": None if text is None else attribution_flag(text, note),
                     "parent_sha256": lineage.text_sha256(draft)})
        lines.append(line)
    return lines


def run(client, out: Path) -> list[dict]:
    """The two runs, each call's line written to out as it comes, the
    single what-if's redraft after its explanation. Returns the lines."""
    import src.step3_scenario_parser as parser
    import src.step6_explainer as explainer
    from main import load_base_model
    from src import figures
    from src.step4_validator import classify_request, echo_back, validate_change
    from src.step5_scenario_engine import (
        apply_changes, classify_analysis, compute_deltas, run_forecast,
    )
    from src.step7_scenario_spread import derive_spread, history_rates_for, preset_spread
    from src.step8_three_case import (
        build_case_monthly_ebit, multi_case_deltas, run_three_case, spread_base_for,
    )
    from config import DRIVER_DIRECTION, LINE_ITEMS, PRESET_BANDS, SCHEDULE_DRIVER_TYPES
    from streamlit_app.lib.errors import ModelCallFailed

    calls = _Calls()
    parser.call_model = explainer.call_model = calls
    input_files = explainer.run_input_files()
    lines = []

    def write(call, flags=None, text=None):
        line = _line(call, calls.results[-1], flags, input_files, text,
                     calls.seconds[-1])
        lines.append(line)
        with open(out, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(line) + "\n")

    base = load_base_model()

    # The single what-if: the parse, then the explanation
    scenario = normalised = None
    try:
        scenario, _ = parser.call_claude_parse(REQUEST, base["forecast_periods"],
                                               client=client)
    except ModelCallFailed:
        pass
    if scenario and scenario.get("changes"):
        results = [validate_change(c, forecast_periods=base["forecast_periods"])
                   for c in scenario["changes"]]
        if classify_request(results) in ("CLEAR", "TOO_MANY"):
            normalised = [r[2] for r in results if r[0] == "OK"]
    # The parse's line: the echo the app shows of what it understood
    write("parse", text=echo_back(normalised) if normalised else None)
    if normalised:
        model, held, context, po, vo = apply_changes(base, normalised)
        base_pnl = run_forecast(base)
        scenario_pnl = run_forecast(model, po, vo)
        deltas = compute_deltas(base_pnl, scenario_pnl)
        analysis = classify_analysis(normalised)
        takeaways = explainer.build_takeaways(deltas, analysis)
        try:
            explained = explainer.call_claude_explain(
                REQUEST, echo_back(normalised), deltas, analysis,
                held, explainer.build_base_context_text(context), client=client,
                changes=normalised)
        except ModelCallFailed:
            write("explain")
        else:
            run_figures = figures.single(
                deltas, base_context=context, changes=normalised,
                monthly=explainer.build_monthly_rows(base_pnl, scenario_pnl,
                                                     base["forecast_periods"]),
                periods=base["forecast_periods"])
            write("explain", figures.check(
                figures.explained_text(takeaways, explained.text), run_figures),
                explained.text)
            system_prompt, user_prompt = explainer.build_explain_prompt(
                REQUEST, echo_back(normalised), deltas, analysis, held,
                explainer.build_base_context_text(context), changes=normalised)
            for line in _redraft_lines(client, system_prompt, user_prompt,
                                       explained.text, takeaways, run_figures,
                                       input_files):
                lines.append(line)
                with open(out, "a", encoding="utf-8", newline="\n") as fh:
                    fh.write(json.dumps(line) + "\n")

    # One three-case run: Revenue and COGS, the cases derived from history
    spreads = {}
    for line in THREE_CASE_DRIVERS:
        kind = LINE_ITEMS[line]
        value = spread_base_for(line, base["drivers_df"])
        spread = derive_spread(kind, value, history_rates_for(line, kind, base["actuals_df"]),
                               DRIVER_DIRECTION[line])
        if spread is None:
            band = PRESET_BANDS["schedule" if kind in SCHEDULE_DRIVER_TYPES else "value"][0]
            spread = preset_spread(value, band, DRIVER_DIRECTION[line])
        spreads[line] = spread
    cases = {case: {li: sp[case] for li, sp in spreads.items()}
             for case in ("pessimistic", "realistic", "optimistic")}
    results = run_three_case(base, cases)
    rows = multi_case_deltas(results)
    takeaways = explainer.build_three_case_takeaways(rows, list(spreads))
    basis = "; ".join(sorted({sp["basis"] for sp in spreads.values()}))
    try:
        explained = explainer.call_claude_explain_three_case(rows, spreads, basis,
                                                             client=client)
    except ModelCallFailed:
        write("three-case")
    else:
        run_figures = figures.three_case(
            rows, spreads,
            case_monthly=build_case_monthly_ebit(results, base["forecast_periods"]))
        write("three-case", figures.check(
            figures.explained_text(takeaways, explained.text), run_figures),
            explained.text)
    return lines


def main(argv=None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--expect-head", required=True)
    args.add_argument("--out", required=True, type=Path)
    opts = args.parse_args(argv)
    _no_env_file()
    problems = head_problems(opts.expect_head)
    if out_problem(opts.out):
        problems.append(out_problem(opts.out))
    if problems:
        print("[STOP] Nothing was sent: {}.".format("; ".join(problems)))
        return 2
    lines = run(build_client(), opts.out)
    for line in lines:
        print("[OK] {}: {}, stop reason {}, {} flag(s)".format(
            line["call"], line["code"] or "a reply",
            line["stop_reason"], len(line["flags"] or [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
