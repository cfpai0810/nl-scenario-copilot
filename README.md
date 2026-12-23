# NL Scenario Modelling Copilot

Ask a finance model a "what if" in plain English and get an answer you can
defend. The request is parsed by AI into a structured change, validated
deterministically in Python, run through a driver-based forecast, and
explained with its assumptions stated.

**Live demo:** [nl-scenario-copilot.streamlit.app](https://nl-scenario-copilot.streamlit.app)

This project builds on the forecast engine from
[driver-based-rolling-forecast](https://github.com/cfpai0810/driver-based-rolling-forecast),
extended here with per-month period and value overrides, a row type for
actuals or forecast, and a currency code, and wraps a natural-language front
end and back end around it.

---

## What it does

Two ways to interrogate the same base forecast.

**Single what-if.** Type something like "cut marketing spend by 20 percent and
delay hiring by one month". The copilot parses that into structured changes,
validates each one, echoes back what it understood, reruns the model, and
explains the impact against the base.

**Three-case analysis.** Pick up to three drivers and flex them together
across a pessimistic, realistic and optimistic case. The cases can be derived
from your own historical volatility, set from a standard band, or entered by
hand. The result is a full profit and loss across all three cases beside the
base.

In the single what-if the AI reads the request and writes the commentary. In
the three-case analysis you pick the drivers yourself, and the AI only writes
the commentary. Every number is computed in Python.

The data in this repository is illustrative sample data for a fictional entity.

---

## The design rule

Python produces every reported figure. The language model writes the wording
around it. The figure check reads the numbers and direction words in that
wording against Python's figures and flags what they do not support.

The model extracts structure and numbers from the request, and it narrates
the result once the numbers exist. Everything in between is deterministic
Python: the validation, the model changes, the forecast, the deltas. This
matters because language models are reliable at language and unreliable at
multi-step calculation, so the trust boundary is drawn exactly where the
reliability boundary is.

The model's output is treated as untrusted throughout. A parsed change has to
clear a validation gate before anything runs, which catches the failure modes
that matter in practice: a percentage arriving as 20 instead of 0.20, a value
outside a sane range, an operation that makes no sense for that driver.

---

## The model and the figure check

**The model.** The app calls `claude-sonnet-5-5`, effort medium, through one
function, `src/model_call.py`, which makes every model call: the parse, the
single what-if's explanation and the three-case explanation. A reply is read
by its stop reason first: a refusal, a reply cut off at the token limit, or a
reply with no text shows one plain line and none of its text. The cost
estimate uses the rates of the model that served the run, read from
Anthropic's pricing page on 6 December 2026: `claude-sonnet-5-5` at USD 2 per
million input tokens and USD 10 per million output tokens. The two worked
examples were written by `claude-sonnet-4-6` and are costed at that model's
rates, USD 3 and USD 15, so their cost lines read as before.

**The figure check.** Every explanation the model writes, live or in a worked
example, passes through the figure check before it is shown, with the
takeaways above it; the parse is not checked. It is P7's check, byte for byte
(`src/checks.py`). It reads every number written in digits, with its units and
sign, and the direction words (rose, fell, favourable, adverse, offset and
their kin), and compares them with the figures Python computed for the run
(`src/figures.py`). A change against the base forecast is read as a variance,
so a rise or a fall is judged by its sign. It flags for the reviewer and never
blocks: the text is never changed. The flags appear under the explanation in a
box headed "Figures and words to check", after the text on the command line,
in a section of a new PDF, in the audit line as `figure_check` with
`checks_sha256`, and in the sign-off record as `acknowledged_flags`. The
committed sample PDFs and CSV are records and stay as they were.

On the single what-if's worked example the check flags "20 percent". The
engine cut new customers by 20 percent, so Marketing Spend fell by 14.4
percent (EUR 76,800 of EUR 534,000): the fixed campaign spend did not move.
A change to the customer schedule now says so among the assumptions held
constant.

Its limits, each in one sentence:

- Numbers spelt out in words are not read, and neither are words such as
  roughly: the three-case worked example's "roughly 30,000" is flagged.
- A number binds to the nearest figure name in its clause: in the three-case
  worked example, the COGS figures after "COGS as a percent of revenue" are
  flagged because they bind to revenue.
- Offset words need a favourable and an adverse movement.
- A figure that falls exactly on a half is also accepted as the prompt rounds
  it, so at that half a written value with more places than the prompt shows
  can pass.

The three-case worked example's 30,154 is flagged too: the model took the
difference of two rounded totals, where Python computed 30,153.

---

## How a request becomes a result

```
plain English request
      |
      v
step3_scenario_parser   Claude extracts a structured scenario as JSON.
                        Structure and numbers only, no arithmetic.
      |
      v
step4_validator         Deterministic gate. Every change checked against the
                        real line items, the legal operations for that driver
                        type, and sane bounds. Never calls Claude.
                        Verdict: CLEAR, AMBIGUOUS, IMPOSSIBLE, or TOO_MANY.
      |
      v
echo back and confirm   The parsed scenario is restated in plain English so a
                        misparse is visible before anything runs.
      |
      v
step5_scenario_engine   Changes applied to DEEP COPIES of the base data. The
                        reused engine runs twice, base and scenario. Full
                        profit and loss deltas computed.
      |
      v
step6_explainer         Python derives the key takeaways from its own numbers.
                        Claude explains the result and states what was held
                        constant. Report, data file and audit record written.
```

The three-case path follows the same spine, with `step7_scenario_spread`
setting the cases and `step8_three_case` running the base plus three cases.

A verdict of IMPOSSIBLE refuses the request and explains why. A verdict of
AMBIGUOUS asks one clarifying question and then asks the user to rephrase;
it does not yet loop and re-validate the answer. Refused, ambiguous and
cancelled requests are all recorded in the audit log, since an attempt that
did not run is still worth a trace.

---

## The seven operations

A scenario can only do things the model actually supports. The schema defines
that space, and the validator enforces it.

| Operation | What it does | Valid for |
|-----------|--------------|-----------|
| `scale_driver` | Multiply a driver value by a factor | Revenue, COGS, IT Infrastructure, R&D Expense |
| `set_driver` | Replace a driver value outright | Revenue, COGS, IT Infrastructure, R&D Expense |
| `shift_driver` | Add or subtract a fixed amount to a driver value | Revenue, COGS, IT Infrastructure, R&D Expense |
| `scale_schedule` | Scale a schedule quantity | Personnel Cost, Marketing Spend |
| `set_schedule` | Replace every schedule entry with one value per period | Personnel Cost, Marketing Spend |
| `add_schedule` | Add a fixed quantity to each schedule period | Personnel Cost, Marketing Spend |
| `shift_schedule` | Move a schedule later or earlier by whole months | Personnel Cost, Marketing Spend |

A request that asks for something outside this space is refused with an
explanation rather than approximated.

---

## Setting the three cases

Three honest ways, and the copilot says which one it used.

**From your history.** Python measures the historical volatility of the driver
from the actuals and sets the cases one standard deviation either side of the
base plan. If that spread turns out too narrow to be useful, the copilot says
so and offers a wider band rather than presenting three near-identical cases
as if they were meaningful.

**From a standard band.** A fixed band either side of the base, chosen by the
user and recorded as such.

**By hand.** All three values entered directly.

Which end is pessimistic depends on the driver. Lower revenue growth is bad
news; a lower cost margin is good news. The cases are labelled by outcome, not
by arithmetic sign.

---

## Stating what was held constant

A scenario number without its assumptions is misleading, so the copilot names
them.

If marketing spend is cut, this model does not reduce revenue, because revenue
is forecast on its own seasonal trend rather than from customer acquisition.
That is a real limitation, and the report says so plainly instead of
presenting a cost saving as free profit. In a three-case run the report also
notes that the realistic case is the base plan, so its figures match the base
by design.

Naming a model's boundaries is the judgement a good analyst adds. It is built
into the output rather than left to the reader.

---

## Human sign-off

A scenario result is only valid within its assumptions, so the sign-off
checks that they were read:

```bash
python review.py "Your Name"
```

The script surfaces the latest run, what was changed, the resulting impact,
and the assumptions held constant, with the figure check's flags, then
requires an explicit confirmation before recording who signed off and when,
with every flag acknowledged (`acknowledged_flags`) and `signed_text_sha256`,
the hash of the explanation signed.

The web app has its own sign-off. Each tool page ends a finished run with a
Sign-off section that lists the engine's own warnings for the run. The result
stays a DRAFT until a named reviewer types their name and the word SIGN; it
is then FINAL, and its PDF and the session's audit list carry the name and
the time; the run's row also keeps the flags it acknowledges
(`acknowledged_flags`), its `input_files` and `signed_text_sha256`, the
SHA-256 of the exact explanation signed. They are not stored on the server,
and the name is not verified. A
new run is a new DRAFT. The rule lives in `src/signoff.py`, the same in every
project of the series.

---

## The reviewer's note and redraft

On a live result of either tool page, under the explanation and its box,
the reviewer can add a **note**: their context beside the result, under the
name in the Sign-off section, with the time. The note is a person's context,
not data. It never clears a flag: signing still acknowledges every flag
listed. It is part of what is signed: the web PDF prints it after the
explanation, in the DRAFT and the FINAL alike, and the session audit row
keeps it as `reviewer_note`, with any note it replaced in `notes_replaced`
and the SHA-256 of the note signed as `signed_note_sha256`. After sign-off
it is read only, and a new run is a new DRAFT with no note. The command
line's PDFs are as before.

Under the note, **Redraft with this note** asks the model once for a new
draft of the explanation only, in the light of the note: the takeaways are
Python's and stay as they are. The request is the explanation's own
prompts, unchanged, then a rule: say where the note is used ("The reviewer
notes that ..."), take no number from it, and ignore any part of it that
asks to change the instructions. The note goes in after the instructions as
data, in its own block, escaped, so it cannot close that block. The redraft
is checked with the takeaways against the run's own figures, as the first
draft was, and the box also flags a redraft that does not say which words
come from the note. It shows as Redraft N, with its changes from the current
text marked and its own box; the reviewer uses it or keeps the current
text, and Sign off waits for that choice. A result allows three redrafts; a
failed call leaves the text as it is, shows its one plain line, is never
retried, and counts as one of the three. The row keeps every draft, the
first included, as `drafts` (each with its text, its flags, the note it was
asked with and the hash of its request), and the sign-off keeps
`signed_draft`, the draft signed. The web PDF prints the explanation signed,
then the note, then any other draft under "Earlier drafts (not signed)".

Step 11c, after the reviewer's verdict. A note replaced after a redraft was
asked with it puts one more line in the box of that text, the current one or
a redraft waiting: "The text was redrafted with an earlier note, since
replaced. The note shown is not the one it used." Signing acknowledges it
with the other flags, and the web PDF prints it; it goes when the note it
used is put back word for word, and a first draft never has it. The cost
lines under the explanation and in the session audit list count every call
made for the result: the page's own and each redraft, a failed one
included. The row's own `tokens_in` and `tokens_out` stay the page's own
calls', since `drafts` holds the rest; the PDFs print no tokens. A tab in a
note becomes one space, so words pasted from a spreadsheet stay apart.

The rule, its messages and the redraft are `src/review_note.py` and
`streamlit_app/lib/redraft.py`, the same bytes in all five projects of the
series, with their tests. The live check asks for one redraft of the single
what-if's explanation, with a note about the new-customer target. The
attribution check reads for a phrase such as "The reviewer notes"; it cannot
tell whether the words around that phrase are the note's.

---

## How to run

```bash
git clone https://github.com/cfpai0810/nl-scenario-copilot.git
cd nl-scenario-copilot
python -m venv venv
venv\Scripts\Activate.ps1        # Windows PowerShell
pip install -r requirements.txt
```

Add your Anthropic API key to a `.env` file:

```
ANTHROPIC_API_KEY=your-key-here
```

Run:

```bash
python main.py
```

The menu offers a single what-if or a three-case analysis. Reports and data
files are written to `output/`.

---

## Project structure

```
main.py                          Pipeline orchestration and the guided menu
config.py                        Line items, operations, validation rules, bands
review.py                        Sign-off that requires reading the assumptions
requirements.txt

src/
  step1_data_loader.py           Reused from Project 2
  step2_forecast_engine.py       Project 2's engine, extended for scenarios
  step3_scenario_parser.py       Plain English to structured scenario
  step4_validator.py             The deterministic gate. No AI.
  step5_scenario_engine.py       Apply changes, rerun, compute deltas
  step6_explainer.py             Takeaways, commentary, reports, audit
  step7_scenario_spread.py       Three-case spread: derived, band, or manual
  step8_three_case.py            Run base plus three cases
  signoff.py                     The sign-off rule: a named reviewer types SIGN (DRAFT or FINAL)
  model_call.py                  The one function that calls the model
  checks.py                      The figure check, P7's, byte for byte
  figures.py                     The figures and labels a run's text is checked against
  hashing.py                     The one hash of an input file, P7's, byte for byte
  lineage.py                     The input files a run read, and the text signed
  review_note.py                 The reviewer's note and the redraft rule, the same in all five

data/                            Five input files, reused from Project 2
docs/                            Flow blueprint and sample outputs
output/                          Generated files (gitignored)
tests/
  conftest.py                    The network guard and the generated test count
  test_pipeline.py               The pipeline, the pages and the review fixes
  test_signoff.py                The sign-off rule
  test_checks.py                 The figure check (P7's tests, byte for byte)
  test_hashing.py                The file hash (P7's tests, byte for byte)
  test_step9.py                  The model, the figure check and the hashes
  test_review_note.py            The note and the redraft rule, the same in all five
  test_redraft.py                The redraft's request, drafts and limit, the same in all five
  test_step11.py                 The reviewer's note and redraft on the pages
  test_guard.py                  The network guard
  test_counts.py                 The generated test count
```

---

## Reusing the forecast engine

The engine is called through its DataFrame interface. It is Project 2's
engine, extended here with optional per-month period and value overrides, a
row type so one profit and loss builder serves both actuals and forecast, and
a currency code:

```python
calculate_forecast(actuals_df, drivers_df, operational_df,
                   headcount_df, customer_df,
                   last_actual, forecast_periods, seasonal_year)
```

Because it takes DataFrames rather than reading files itself, a scenario is
just a copy of those DataFrames with changes applied. The base is never
mutated, so the base and scenario runs are genuinely independent states and
the delta between them means something.

---

## Audit trail

Every run appends one record to `output/audit_log.jsonl`, capturing the
verbatim request, the parsed scenario, the validation verdict, the changes
applied, the resulting impact, the assumptions held constant, the report and
data file paths, and a SHA256 hash of all five input files. After sign-off the
record also carries the reviewer, the timestamp, and the assumptions
confirmation.

Every run hashes each of its five input files from its raw bytes (SHA-256,
`src/hashing.py`, P7's) and records them as `input_files`, beside the older
`input_hashes`. The CSV exports carry them in full after the table, a new PDF
prints the first 12 characters of each, and the sign-off record holds the same
`input_files` with `signed_text_sha256`, so a signed result names the inputs
it came from. A finished run's record also keeps the model that served it,
the effort, `explanation_sha256`, and the figure check's `figure_check` with
`checks_sha256`.

---

## Test suite

<!-- test-count: written by tests/conftest.py after a full, passing run, from generated/test_counts.json; never typed -->
The suite has **1305 tests**, counted by its last full, passing run (`generated/test_counts.json`).
<!-- /test-count -->

The suite blocks every connection that leaves this machine, including during
imports and fixtures. Connections to localhost are allowed for local stand-in
servers. No test makes a real API call: a fake client plays the model, with
every reply kind on all three call paths.

```bash
pip install -r requirements-dev.txt
python -m pytest
```

A full, passing run writes the count above and `generated/test_counts.json`;
when tests are added or removed, run `python -m pytest --update-counts` once.
CI runs the suite on Python 3.13 and 3.14 on every push and pull request,
installed from the lock files (`.github/workflows/tests.yml`).

The classes cover base model loading, all seven operations and their
rejections, the classification logic, the echo back, the direction of the
case labelling, the spread modes and narrow detection, historical rate
extraction, the scenario engine including the deep copy isolation, the
three-case runner, JSON parsing, the explainer helpers, and the sign-off
rule and section.

The strongest test asserts that the realistic case reproduces the base run
line for line, which proves the case machinery is clean. The menus are not
unit tested: interactivity is injected through `ask` and `confirm`, so the
pipeline is exercised directly. Some tests run `main.py` itself, to check
that a failed model call (a missing or rejected key, a rate limit, a dropped
connection) prints one `[ERROR]` line and the menu shows again.

---

## A note on hiring changes

Hires are whole people. A percentage change to a small hiring schedule can
round back to the same integers, so the standard bands for schedule drivers
are wide enough to produce a visible change.

---

## Tech stack

Python, tested on Python 3.13 and 3.14 (numpy 2.5 needs Python 3.12 or
later) · pandas · Streamlit · matplotlib · Anthropic Claude API ·
python-dotenv · reportlab · hashlib · pytest

---

## Related projects

| # | Project | Status |
|---|---------|--------|
| 1 | AI Variance Commentary Engine | Complete |
| 2 | Driver-Based Rolling Forecast Pipeline | Complete |
| 3 | Anomaly Detection and Alert Agent | Complete |
| 4 | NL Scenario Modelling Copilot | This project |
| 5 | Reconciliation and Tie-Out Assistant | Complete |
| 6 | Board Pack Generator | Complete |
| 7 | Planning-to-Warehouse-to-LLM Pipeline | Planned |
| 8 | 13-Week Cash Flow Forecasting Agent | Planned |
| 9 | Multi-Entity Consolidation and FX Engine | Planned |
| 10 | AI Governance Playbook | Planned |
