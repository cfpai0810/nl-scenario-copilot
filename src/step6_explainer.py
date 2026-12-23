# =============================================================================
# step6_explainer.py: EXPLAIN and OUTPUT
# =============================================================================
# Claude narrates the computed result: what changed, what happened to Revenue
# and EBIT, whether it was a sensitivity or a scenario, and any assumption
# held constant. Claude never invents or recomputes a number. This layer also
# owns the output files and the audit trail.
#
#   build_explain_prompt(), call_claude_explain()
#   impact_lines(), three_case_lines()   (the figures the prompts give, Step 10a)
#   write_pdf(), export_deltas_csv()   (added in Step 5)
#   write_audit()
# =============================================================================

import json
import re
import anthropic
import pandas as pd
from datetime import datetime, timezone

from reportlab.lib.pagesizes import A4
from reportlab.lib.units     import cm
from reportlab.lib           import colors
from reportlab.lib.styles    import ParagraphStyle
from reportlab.lib.enums     import TA_CENTER, TA_RIGHT
from reportlab.platypus      import (
    SimpleDocTemplate, Paragraph, Spacer, HRFlowable, Table, TableStyle,
)

from config import (
    ANTHROPIC_API_KEY, MODEL, EFFORT, OUTPUT_DIR, AUDIT_LOG, DEFAULT_ENTITY,
    ACTUALS_FILE, DRIVERS_FILE, OPERATIONAL_FILE, HEADCOUNT_FILE, CUSTOMER_FILE,
    EBIT_LABEL, LINE_ITEMS, SCHEDULE_DRIVER_TYPES,
    CURRENCY_CODE, CURRENCY_SYMBOL, COGS_ITEMS, OPEX_ITEMS,
)
from src import figures, lineage
from src.hashing import file_sha256
from src.review_note import EARLIER_HEADING, NOTE_HEADING
from src.signoff import pdf_name
from src.model_call import call_model, text_of
from src.step4_validator import (
    SCHEDULE_PHRASE, applied_lines, rate_percent, scale_percent, scenario_value,
)

# Step 10a: the model uses only the figures the prompt gives. Each system
# prompt holds this text once; the three-case prompt also holds the second.
NO_NEW_ARITHMETIC = (
    "Use only the figures given. Do not work out any new figure: no totals, "
    "shares, averages, differences, growth rates or what-ifs of your own. If a "
    "figure you want is not given, make the point without a number.")
DIFFERENCES_RULE = "Use only the differences given."


def input_paths():
    """The five input files every run reads, in the order it reads them."""
    return [ACTUALS_FILE, DRIVERS_FILE, OPERATIONAL_FILE, HEADCOUNT_FILE,
            CUSTOMER_FILE]


def run_input_files():
    """input_files for a run (Step 9c): each input file's path, as the audit
    keys it, mapped to the SHA-256 of its raw bytes (src/hashing.py)."""
    return lineage.input_files(input_paths())


def _input_hashes():
    """The audit's older input_hashes field, from the same one hash."""
    return {key: "sha256:" + file_sha256(path) for key, path in (
        ("actuals", ACTUALS_FILE), ("drivers", DRIVERS_FILE),
        ("operational", OPERATIONAL_FILE), ("headcount", HEADCOUNT_FILE),
        ("customer", CUSTOMER_FILE))}


def _figure_check_section(figure_flags):
    """The report's figure check section (Step 9b): one line per flag, or
    the line that says nothing was flagged."""
    out = [_section_header(figures.BOX_TITLE.upper()), Spacer(1, 0.2 * cm)]
    for line in figures.box_lines(figure_flags or []):
        out.append(Paragraph(pdf_safe(line), S_BODY))
        out.append(Spacer(1, 0.1 * cm))
    out.append(Spacer(1, 0.3 * cm))
    return out


def _input_files_section(input_files):
    """The report's input files (Step 9c), each with the first 12 characters
    of its SHA-256; the audit line and the CSV carry them in full."""
    files = input_files if input_files is not None else run_input_files()
    out = [_section_header("INPUT FILES"), Spacer(1, 0.2 * cm)]
    for path, sha in files.items():
        out.append(Paragraph("{}  SHA-256 {}".format(
            pdf_safe(path), lineage.short(sha)), S_BODY))
    out.append(Spacer(1, 0.4 * cm))
    return out


def _note_section(note):
    """The reviewer's note on a live web run (Step 11): its text, line
    breaks kept, then who added it and when. Both are the reviewer's words,
    so they are printed in the standard fonts' characters (pdf_name) and
    escaped (pdf_safe). Nothing when there is no note."""
    if note is None:
        return []
    return [_section_header(NOTE_HEADING.upper()), Spacer(1, 0.2 * cm),
            Paragraph(pdf_safe(pdf_name(note.text)).replace("\n", "<br/>"), S_BODY),
            Spacer(1, 0.1 * cm),
            Paragraph(pdf_safe(pdf_name(note.line)), S_NOTE_LINE),
            Spacer(1, 0.3 * cm)]


def _earlier_section(earlier):
    """The drafts not signed on a live web run (Step 11): under
    EARLIER_HEADING, each draft's label and "not signed", its text, then its
    flags, or the line that says nothing was flagged. Nothing when there are
    none (lib/redraft.py's earlier)."""
    if not earlier:
        return []
    out = [_section_header(EARLIER_HEADING.upper()), Spacer(1, 0.2 * cm)]
    for item in earlier:
        out.append(Paragraph("<b>{}</b>, {}".format(
            pdf_safe(item["label"]), pdf_safe(item["status"])), S_BODY))
        out.append(Spacer(1, 0.1 * cm))
        for para in re.split(r'\n\s*\n', clean_markdown(item["text"])):
            para = " ".join(para.split())
            if para:
                out.append(Paragraph(para, S_NOTE_LINE))
                out.append(Spacer(1, 0.1 * cm))
        for line in item["flags"] or [figures.NOTHING_TO_FLAG]:
            out.append(Paragraph(pdf_safe(line), S_NOTE_LINE))
        out.append(Spacer(1, 0.25 * cm))
    return out


def csv_hash_footer(input_files=None):
    """The CSV's input files (Step 9c): a blank line, then each input file
    with its full SHA-256, after the table."""
    files = input_files if input_files is not None else run_input_files()
    return "\ninput_file,sha256\n" + "".join(
        "{},{}\n".format(path, sha) for path, sha in files.items())

# ── Page geometry and palette (same system as Projects 1 to 3) ────────────────
PAGE_W = A4[0] - 4 * cm

DARK_BLUE  = colors.HexColor("#1A3A5C")
MID_BLUE   = colors.HexColor("#2D6A9F")
LIGHT_BLUE = colors.HexColor("#EAF2FB")
FLAG_RED   = colors.HexColor("#A32D2D")
GREEN      = colors.HexColor("#1D6B0F")
AMBER      = colors.HexColor("#854F0B")
AMBER_BG   = colors.HexColor("#FAEEDA")
BODY_DARK  = colors.HexColor("#1A1A19")
MUTED      = colors.HexColor("#898781")
RULE_COLOR = colors.HexColor("#D3D1C7")
ROW_ALT    = colors.HexColor("#F8F7F2")
TBL_HEADER = colors.HexColor("#E6F1FB")

S_BODY    = ParagraphStyle("Body",   fontName="Helvetica", fontSize=10,
                textColor=BODY_DARK, leading=15)
S_BODY_JUST = ParagraphStyle("BodyJust", fontName="Helvetica", fontSize=10,
                textColor=BODY_DARK, leading=15, alignment=4)  # 4 = justified
S_META    = ParagraphStyle("Meta",   fontName="Helvetica", fontSize=8,
                textColor=MUTED, leading=12, alignment=TA_CENTER)
S_NOTE_LINE = ParagraphStyle("NoteLine", fontName="Helvetica", fontSize=8,
                textColor=MUTED, leading=12)
S_TBL     = ParagraphStyle("Tbl",    fontName="Helvetica", fontSize=8.5,
                textColor=BODY_DARK, leading=11)
S_TBL_HDR = ParagraphStyle("TblHdr", fontName="Helvetica-Bold", fontSize=8.5,
                textColor=DARK_BLUE, leading=11)
S_TBL_NUM = ParagraphStyle("TblNum", fontName="Helvetica", fontSize=8.5,
                textColor=BODY_DARK, leading=11, alignment=TA_RIGHT)

SUBTOTAL_LINES = {"Gross Profit", "Total OpEx", EBIT_LABEL}


def pdf_safe(text):
    """Escape text for a reportlab Paragraph: "&" first, then "<" and ">".
    Every piece of data, model or reviewer text goes through this before it
    is placed in Paragraph markup, so a stray "<" can never break the PDF."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# Older names for the same helper, kept so their callers read unchanged.
_esc = pdf_safe
_esc_text = pdf_safe


# Lines where a rise is bad news (every cost line and the cost subtotal). A
# rise is good news on every other line: revenue and the profit lines.
COST_LINES = frozenset(COGS_ITEMS + OPEX_ITEMS + ["Total OpEx"])


def signed_money(value, symbol=CURRENCY_SYMBOL):
    """A money change with its sign before the symbol: -€30,153, +€76,800,
    and €0 for no change. A minus sign first is also what makes st.metric
    draw a down arrow for a loss."""
    whole = round(value)
    if whole == 0:
        return "{}0".format(symbol)
    return "{}{}{:,.0f}".format("-" if whole < 0 else "+", symbol, abs(whole))


def delta_color_for(line):
    """The st.metric delta_color for a P&L line: "normal" where a rise is
    good (revenue and profit), "inverse" where a rise is bad (a cost)."""
    return "inverse" if line in COST_LINES else "normal"


def clean_markdown(text):
    """Strip markdown artefacts before PDF rendering. Escape the text first
    (see pdf_safe), then turn **bold** into the PDF's own bold markup."""
    text = pdf_safe(text)
    text = re.sub(r'\*\*([^*]+)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'^#{1,3}\s*', '', text, flags=re.MULTILINE)
    return text.strip()


def describe_base_change(ctx):
    """Describe one change relative to its base assumption, phrased per driver
    type. ctx has target, driver_type, base_value, operation, new_value. A
    rate and a scale's change are written as the echo writes them, by one
    rule (Step 10e2: rate_percent and scale_percent); a shift's points and a
    euro amount are written as before. A change for some months names them
    (Step 10e2: describe_months_change)."""
    dt   = ctx["driver_type"]
    bv   = ctx["base_value"]
    nv   = ctx["new_value"]
    op   = ctx["operation"]
    tgt  = ctx["target"]

    if ctx.get("periods", "all") != "all":
        return describe_months_change(ctx)

    if op == "set_driver":
        if dt == "seasonal_yoy":
            return "The base plan assumes {} annual growth for {}; this scenario sets it to {}.".format(rate_percent(bv), tgt, rate_percent(nv))
        if dt == "margin_pct":
            return "The base assumes a {} margin for {}; this scenario sets it to {}.".format(rate_percent(bv), tgt, rate_percent(nv))
        if dt == "growth_pct":
            return "The base assumes {} monthly growth for {}; this scenario sets it to {}.".format(rate_percent(bv), tgt, rate_percent(nv))
        if dt == "fixed":
            return "The base assumes {} {:,.0f} for {}; this scenario sets it to {} {:,.0f}.".format(CURRENCY_CODE, bv, tgt, CURRENCY_CODE, nv)
    if op == "shift_driver":
        if dt == "fixed":
            direction = "adds" if (nv - bv) > 0 else "subtracts"
            return "The base assumes {} {:,.0f} for {}; this scenario {} {} {:,.0f}, bringing it to {} {:,.0f}.".format(CURRENCY_CODE, bv, tgt, direction, CURRENCY_CODE, abs(nv - bv), CURRENCY_CODE, nv)
        pp = abs(nv - bv) * 100
        direction = "adds" if (nv - bv) > 0 else "subtracts"
        return "The base assumes {} for {}; this scenario {} {:.1f} percentage points, bringing it to {}.".format(rate_percent(bv), tgt, direction, pp, rate_percent(nv))
    if op == "scale_driver":
        pct = (nv - 1) * 100
        direction = "increases" if pct > 0 else "reduces"
        return "The base value for {} is scaled: this scenario {} it by {} percent.".format(tgt, direction, scale_percent(nv))
    return ""


_MONTHS_HEAD = {
    "seasonal_yoy": "The base plan assumes {} annual growth for {}",
    "margin_pct":   "The base assumes a {} margin for {}",
    "growth_pct":   "The base plan assumes {} monthly growth for {}",
}


def month_groups(ctx):
    """The months a change for some months names, grouped by equal value, in
    month order (Step 10e2): [(value, [months])]. A value is what the engine
    hands the words for that month: a set's value, a shift's base plus the
    shift, a scale's factor."""
    by_period = ctx.get("by_period") or {p: ctx["new_value"] for p in ctx["periods"]}
    groups = {}
    for p in sorted(by_period):
        groups.setdefault(by_period[p], []).append(p)
    return sorted(groups.items(), key=lambda g: g[1][0])


def _month_number(p):
    year, month = p.split("-")
    return int(year) * 12 + int(month)


def months_text(months):
    """Months as the words name them (Step 10e2): one month as it is, three
    or more months in a row as one range, any others listed."""
    if len(months) == 1:
        return months[0]
    numbers = [_month_number(p) for p in months]
    if len(months) >= 3 and numbers == list(range(numbers[0], numbers[0] + len(months))):
        return "{} to {}".format(months[0], months[-1])
    return "{} and {}".format(", ".join(months[:-1]), months[-1])


def _applied_words(dt, value):
    """A month's applied value in the base context's words: a euro amount,
    or a rate with no unit after it ("to 36.6% that month": the check binds
    "36.6% of revenue" to Revenue)."""
    if dt == "fixed":
        return "{} {:,.0f}".format(CURRENCY_CODE, value)
    return rate_percent(value)


def _month_change(ctx, value, months):
    """What a change does in one group of months, after "this scenario"."""
    dt, bv, op = ctx["driver_type"], ctx["base_value"], ctx["operation"]
    that = "that month" if len(months) == 1 else "in each of those months"
    if op == "scale_driver":
        direction = "increases" if value > 1 else "reduces"
        if dt == "seasonal_yoy":
            whose = "that month's" if len(months) == 1 else "each of those months'"
            return "{} {} revenue by {} percent".format(
                direction, whose, scale_percent(value))
        return "{} it by {} percent, to {} {}".format(
            direction, scale_percent(value),
            _applied_words(dt, scenario_value(ctx, value)), that)
    if op == "shift_driver":
        direction = "adds" if (value - bv) > 0 else "subtracts"
        if dt == "fixed":
            amount = "{} {:,.0f}".format(CURRENCY_CODE, abs(value - bv))
        else:
            amount = "{:.1f} percentage points".format(abs(value - bv) * 100)
        return "{} {}, bringing it to {} {}".format(
            direction, amount, _applied_words(dt, value), that)
    return "sets it to {} {}".format(_applied_words(dt, value), that)


def describe_months_change(ctx):
    """Describe a change for some months only (Step 10e2): the base, then for
    each group of months with one value, the months and what the change does
    in them. "The base plan assumes 6% monthly growth for R&D Expense; in
    2026-08 this scenario adds 0.5 percentage points, bringing it to 6.5%
    that month." The forecast is not read here; the engine has applied it.
    A rate's head names the base plan, as Revenue's does: the check reads
    "growth" beside a line as a rise, and the plan as the comparator."""
    dt, bv, tgt = ctx["driver_type"], ctx["base_value"], ctx["target"]
    if dt == "fixed":
        head = "The base assumes {} {:,.0f} for {}".format(CURRENCY_CODE, bv, tgt)
    elif dt in _MONTHS_HEAD:
        head = _MONTHS_HEAD[dt].format(rate_percent(bv), tgt)
    else:
        return ""
    clauses = ["in {} this scenario {}".format(
                   months_text(months), _month_change(ctx, value, months))
               for value, months in month_groups(ctx)]
    return head + "; " + "; ".join(clauses) + "."


def build_base_context_text(base_context):
    """Join the per-change base descriptions into one block for the prompt."""
    lines = [describe_base_change(c) for c in base_context]
    lines = [l for l in lines if l]
    return " ".join(lines) if lines else ""


def describe_driver_value(driver_type, value):
    """Human-readable driver value, per driver type. Used in every table cell.
    A rate is written by the rule the echo uses (Step 10e2: rate_percent)."""
    if driver_type == "seasonal_yoy":
        return "{} YoY growth".format(rate_percent(value))
    if driver_type == "margin_pct":
        return "{} of revenue".format(rate_percent(value))
    if driver_type == "growth_pct":
        return "{} MoM growth".format(rate_percent(value))
    if driver_type == "fixed":
        return "{} {:,.0f}".format(CURRENCY_CODE, value)
    if driver_type == "headcount_driven":
        return "per hiring schedule"
    if driver_type == "cac_driven":
        return "per customer targets"
    return str(value)


def _month_cell_value(ctx, value):
    """One group of months' value in the scenario cell (Step 10e2)."""
    dt = ctx["driver_type"]
    if dt == "seasonal_yoy" and ctx["operation"] == "scale_driver":
        return "revenue {} percent {}".format(
            scale_percent(value), "higher" if value > 1 else "lower")
    applied = scenario_value(ctx, value)
    if dt == "fixed":
        return "{} {:,.0f}".format(CURRENCY_CODE, applied)
    return rate_percent(applied)


def scenario_cell(ctx):
    """The scenario cell for one change. Over the whole horizon, the value
    the engine applies; for some months only, the base value and then each
    group of months with its applied value (Step 10e2): "6% MoM growth;
    2026-08: 6.5%"."""
    dt = ctx["driver_type"]
    if ctx.get("periods", "all") == "all":
        return describe_driver_value(dt, scenario_value(ctx))
    parts = [describe_driver_value(dt, ctx["base_value"])]
    for value, months in month_groups(ctx):
        parts.append("{}: {}".format(months_text(months), _month_cell_value(ctx, value)))
    return "; ".join(parts)


def build_assumptions_rows(base_context):
    """Build assumptions-table rows from the base context of one scenario.
    Each row: the changed driver, its base value, and its scenario value,
    both described in the driver's own units; for a scale, the value the
    engine applies, not the factor, and for some months, each month's
    value (Step 10e2: scenario_cell). Structured to extend to several
    scenarios later by adding more value columns."""
    rows = []
    for ctx in base_context:
        dt = ctx["driver_type"]
        rows.append({
            "line":       ctx["target"],
            "base":       describe_driver_value(dt, ctx["base_value"]),
            "scenario":   scenario_cell(ctx),
        })
    return rows


def build_takeaways(deltas, analysis_type):
    """Derive the key takeaways from the computed deltas. Pure Python, no AI:
    the numbers come from Python's own calculation, the block only states them.
    Returns a list of plain strings, most material first."""
    by_line = {d["line"]: d for d in deltas}
    rev  = by_line.get("Revenue")
    ebit = by_line.get(EBIT_LABEL)
    takeaways = []

    # 1. Headline: the EBIT impact, with its percentage if the base is meaningful
    if ebit and ebit["delta"] != 0:
        if ebit["pct"] is not None and abs(ebit["base"]) > 1000:
            takeaways.append(
                "EBIT changes by {:+,.0f} ({:+.1%}), from {:,.0f} to {:,.0f}.".format(
                    ebit["delta"], ebit["pct"], ebit["base"], ebit["scenario"]))
        else:
            takeaways.append(
                "EBIT changes by {:+,.0f}, from {:,.0f} to {:,.0f}.".format(
                    ebit["delta"], ebit["base"], ebit["scenario"]))

    # 2. Operating leverage: EBIT percentage versus revenue percentage
    if rev and ebit and rev["pct"] and ebit["pct"] and rev["delta"] != 0:
        if abs(rev["base"]) > 1000 and abs(ebit["base"]) > 1000:
            ratio = abs(ebit["pct"] / rev["pct"]) if rev["pct"] else None
            if ratio and ratio >= 1.5:
                takeaways.append(
                    "Operating leverage: revenue moves {:+.1%} but EBIT moves {:+.1%}, "
                    "about {:.0f} times larger, because the cost base is largely fixed.".format(
                        rev["pct"], ebit["pct"], ratio))

    # 3. What flowed through and what stayed flat, straight from the data
    exclude = {"Gross Profit", "Total OpEx", EBIT_LABEL}
    moved = [d["line"] for d in deltas if d["delta"] != 0 and d["line"] not in exclude]
    flat  = [d["line"] for d in deltas if d["delta"] == 0 and d["line"] not in exclude]
    if moved and flat:
        takeaways.append(
            "Lines that moved: {}. Lines held flat: {}.".format(
                ", ".join(moved), ", ".join(flat)))

    return takeaways


def build_monthly_rows(base_pnl, scenario_pnl, forecast_periods):
    """Return a compact per-month structure for the monthly breakdown.

    Shape:
      {"periods": ["2026-07", ...],
       "lines": [{"line": "Revenue",
                  "scenario": {p: value, ...},
                  "base":     {p: value, ...},
                  "delta":    {p: scenario - base, ...}}, ...]}
    """
    def _row(df, line):
        m = df[df["line"] == line]
        return m.iloc[0] if len(m) else None

    lines_out = []
    for line in base_pnl["line"]:
        b = _row(base_pnl, line)
        s = _row(scenario_pnl, line)
        base_by = {}
        scen_by = {}
        delta_by = {}
        for p in forecast_periods:
            bv = float(b[p]) if b is not None and p in b else 0.0
            sv = float(s[p]) if s is not None and p in s else bv
            base_by[p] = bv
            scen_by[p] = sv
            delta_by[p] = sv - bv
        lines_out.append({"line": line, "scenario": scen_by,
                          "base": base_by, "delta": delta_by})
    return {"periods": list(forecast_periods), "lines": lines_out}


def build_quarterly_rows(actuals_pnl, base_pnl, scenario_pnl,
                         actual_periods, forecast_periods, fy_label="FY 2026"):
    """Build the quarterly + FY structure for the full-year view.

    Returns {columns: [{key, kind}, ...], lines: [{line, scenario, base, delta}]}
    """
    def _quarter(ym):
        m = int(ym.split("-")[1])
        y = ym.split("-")[0]
        return "Q{} {}".format((m - 1) // 3 + 1, y)

    def _row(df, line):
        m = df[df["line"] == line]
        return m.iloc[0] if len(m) else None

    actual_set = set(actual_periods)
    forecast_set = set(forecast_periods)
    all_periods = sorted(set(actual_periods) | set(forecast_periods))

    quarter_order = []
    quarter_periods = {}
    for p in all_periods:
        q = _quarter(p)
        if q not in quarter_periods:
            quarter_periods[q] = []
            quarter_order.append(q)
        quarter_periods[q].append(p)

    columns = []
    for q in quarter_order:
        plist = quarter_periods[q]
        if all(p in actual_set for p in plist):
            columns.append({"key": q, "kind": "actual"})
        else:
            columns.append({"key": q, "kind": "forecast"})
    columns.append({"key": fy_label, "kind": "fy"})

    lines_out = []
    for line in base_pnl["line"]:
        ab = _row(actuals_pnl, line)
        bb = _row(base_pnl, line)
        sb = _row(scenario_pnl, line)
        scen_by = {}
        base_by = {}
        delta_by = {}
        for col in columns:
            if col["kind"] == "fy":
                continue
            q = col["key"]
            plist = quarter_periods[q]
            if col["kind"] == "actual":
                val = sum(float(ab[p]) for p in plist) if ab is not None else 0.0
                scen_by[q] = val
                base_by[q] = val
                delta_by[q] = 0.0
            else:
                bv = sum(float(bb[p]) for p in plist) if bb is not None else 0.0
                sv = sum(float(sb[p]) for p in plist) if sb is not None else 0.0
                base_by[q] = bv
                scen_by[q] = sv
                delta_by[q] = sv - bv
        fy_base = sum(base_by.values())
        fy_scen = sum(scen_by.values())
        base_by[fy_label] = fy_base
        scen_by[fy_label] = fy_scen
        delta_by[fy_label] = fy_scen - fy_base
        lines_out.append({"line": line, "scenario": scen_by,
                          "base": base_by, "delta": delta_by})
    return {"columns": columns, "lines": lines_out}


client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None


def impact_lines(deltas):
    """Step 10a: the impact block. Every line whose change is not zero, plus
    Revenue and EBIT, in P&L order, each with its change as a percentage of
    its base (left out where the base is zero). deltas is compute_deltas'
    list."""
    lines = []
    for d in deltas:
        if d["delta"] == 0 and d["line"] not in ("Revenue", EBIT_LABEL):
            continue
        text = "  {}: base {:,.0f}, scenario {:,.0f}, change {:+,.0f}".format(
            d["line"], d["base"], d["scenario"], d["delta"])
        if d.get("pct") is not None:
            text += " ({:+.1%})".format(d["pct"])
        lines.append(text)
    return lines


def build_explain_prompt(request, echo, deltas, analysis_type, held_constant,
                         base_context_text, changes=()):
    """Build the prompt for the explanation. deltas is every P&L line's
    change (compute_deltas), changes the normalised changes, for what the
    engine applied to a schedule (Step 10a). The numbers are already
    computed; Claude only explains."""
    hc = " ".join(held_constant) if held_constant else "None stated."
    delta_block = "\n".join(impact_lines(deltas))
    applied = "".join(line + "\n\n" for line in applied_lines(changes))

    system_prompt = (
        "You are an FP&A analyst explaining a what-if result to a finance "
        "team. The numbers are already computed. You explain them clearly and "
        "you never invent or recompute a figure. All monetary figures are in "
        "{ccy}.\n\n"
        "<rules>\n"
        "- Lead with the single most important result. State what changed and "
        "what happened to Revenue and EBIT over the forecast horizon, and name "
        "the percentage magnitude in context, not just the {ccy} figure.\n"
        "- Say whether this was a sensitivity (one driver moved) or a scenario "
        "(several moved together).\n"
        "- If any assumption was held constant, state it clearly as a "
        "limitation. This matters: a reader must know what the model did not "
        "capture.\n"
        "- {rule}\n"
        "- Keep it to a short, professional paragraph. Standard ASCII only, "
        "no arrows or dashes.\n"
        "</rules>"
    ).format(ccy=CURRENCY_CODE, rule=NO_NEW_ARITHMETIC)

    user_prompt = (
        "Original request: \"{request}\"\n"
        "Parsed as: {echo}\n"
        "Analysis type: {atype}\n\n"
        "Base assumption versus this scenario:\n{base_ctx}\n\n"
        "{applied}"
        "Computed impact over the forecast horizon:\n"
        "{deltas}\n\n"
        "Assumptions held constant: {hc}\n\n"
        "Explain the result. Begin by stating what the base assumed and what "
        "this scenario changed it to, so the reader understands why the "
        "numbers move in the direction they do."
    ).format(request=request, echo=echo, atype=analysis_type,
             base_ctx=base_context_text or "Not applicable.", applied=applied,
             deltas=delta_block, hc=hc)

    return system_prompt, user_prompt


def call_claude_explain(request, echo, deltas, analysis_type,
                        held_constant, base_context_text, client=None, changes=()):
    """Call the model to explain the result, through src/model_call.py.
    Returns the call's CallResult, whose text is the explanation; a reply
    with no text to show raises ModelCallFailed with its code."""
    client = client or globals().get("client")
    if client is None:
        raise RuntimeError("No Anthropic client available.")
    system_prompt, user_prompt = build_explain_prompt(
        request, echo, deltas, analysis_type, held_constant, base_context_text,
        changes=changes)
    print("\n[..] Explaining result with Claude...")
    result = call_model(client, system=system_prompt, user=user_prompt)
    text_of(result)
    return result


def write_audit(request, parsed, normalised, classification, analysis_type,
                headline, held_constant, parse_tokens=None,
                explain_tokens=None, stop_reason=None, outcome="completed",
                *, model=MODEL, explanation=None, figure_flags=(),
                input_files=None):
    """Append one audit record. outcome is completed, refused, ambiguous, or
    cancelled, so a request that never ran still leaves a trace.

    Step 9: model is the model that served the run; input_files maps each
    input file to its SHA-256 (None hashes the five input files in
    config.py); with an explanation, the record keeps its SHA-256 and the
    figure check's flags on it (figure_check) with checks_sha256."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    if input_files is None:
        input_files = run_input_files()

    headline = headline or {}
    rev  = headline.get("Revenue")
    ebit = headline.get("EBIT")

    requires_review = (
        outcome == "completed"
        or classification in ("AMBIGUOUS", "TOO_MANY")
        or stop_reason == "max_tokens"
    )

    audit = {
        "run_id":          now.isoformat(),
        "project":         "nl-scenario-copilot",
        "entity":          DEFAULT_ENTITY,
        "outcome":         outcome,
        "raw_request":     request,
        "parsed_scenario": parsed,
        "classification":  classification,
        "analysis_type":   analysis_type,
        "changes_applied": normalised,
        "revenue_delta":   rev["delta"]  if rev  else None,
        "ebit_delta":      ebit["delta"] if ebit else None,
        "held_constant":   held_constant,
        "model":           model,
        "effort":          EFFORT,
        "parse_tokens":    parse_tokens,
        "explain_tokens":  explain_tokens,
        "stop_reason":     stop_reason,
        "pdf_file":        None,
        "csv_file":        None,
        "input_hashes":    _input_hashes(),
        "input_files":     dict(input_files),
        "requires_review": requires_review,
        "human_reviewed":  False,
    }
    if explanation is not None:
        audit["explanation_sha256"] = lineage.text_sha256(explanation)
        audit.update(figures.figure_check_record(figure_flags))
    with open(AUDIT_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(audit) + "\n")
    print("\n[OK] Audit record written ({})".format(outcome))
    return audit


def _cover_block(entity, request, analysis_type, ts):
    rows = [
        [Paragraph('<font color="white"><b>WHAT-IF SCENARIO ANALYSIS</b></font>',
            ParagraphStyle("CT", fontName="Helvetica-Bold", fontSize=15,
                textColor=colors.white, alignment=TA_CENTER))],
        [Paragraph('<font color="#AACCEE">{}  ·  {}  ·  {}</font>'.format(
                pdf_safe(entity), pdf_safe(analysis_type.capitalize()), ts[:10]),
            ParagraphStyle("CS", fontName="Helvetica", fontSize=9,
                textColor=colors.HexColor("#AACCEE"), alignment=TA_CENTER))],
    ]
    t = Table(rows, colWidths=[PAGE_W])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), DARK_BLUE),
        ("TOPPADDING",    (0, 0), (0, 0),   16),
        ("BOTTOMPADDING", (0, 0), (0, 0),   5),
        ("TOPPADDING",    (0, 1), (0, 1),   3),
        ("BOTTOMPADDING", (0, 1), (0, 1),   14),
        ("LEFTPADDING",   (0, 0), (-1, -1), 20),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 20),
    ]))
    return t


def _section_header(title):
    t = Table([[Paragraph('<font color="white"><b>{}</b></font>'.format(title),
        ParagraphStyle("SH", fontName="Helvetica-Bold", fontSize=11,
            textColor=colors.white, leading=14))]], colWidths=[PAGE_W])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), MID_BLUE),
        ("LEFTPADDING",   (0, 0), (-1, -1), 10),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 10),
        ("TOPPADDING",    (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    return t


def _delta_table(deltas):
    rows = [[
        Paragraph("<b>Line</b>", S_TBL_HDR),
        Paragraph("<b>Base</b>", S_TBL_HDR),
        Paragraph("<b>Scenario</b>", S_TBL_HDR),
        Paragraph("<b>Change</b>", S_TBL_HDR),
        Paragraph("<b>%</b>", S_TBL_HDR),
    ]]
    for d in deltas:
        dc = "#A32D2D" if d["delta"] < 0 else ("#1D6B0F" if d["delta"] > 0 else "#898781")
        pct = "" if d["pct"] is None else "{:+.1%}".format(d["pct"])
        safe = pdf_safe(d["line"])
        name = "<b>{}</b>".format(safe) if d["line"] in SUBTOTAL_LINES else safe
        rows.append([
            Paragraph(name, S_TBL),
            Paragraph("{:,.0f}".format(d["base"]), S_TBL_NUM),
            Paragraph("{:,.0f}".format(d["scenario"]), S_TBL_NUM),
            Paragraph('<font color="{}">{:+,.0f}</font>'.format(dc, d["delta"]), S_TBL_NUM),
            Paragraph('<font color="{}">{}</font>'.format(dc, pct), S_TBL_NUM),
        ])
    t = Table(rows, colWidths=[PAGE_W - 13*cm, 3.25*cm, 3.25*cm, 3.25*cm, 3.25*cm])
    style = [
        ("BACKGROUND",    (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("TOPPADDING",    (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
    ]
    for i, d in enumerate(deltas, start=1):
        if d["line"] in SUBTOTAL_LINES:
            style.append(("LINEABOVE", (0, i), (-1, i), 0.5, RULE_COLOR))
        if d["line"] == EBIT_LABEL:
            style.append(("BACKGROUND", (0, i), (-1, i), LIGHT_BLUE))
    t.setStyle(TableStyle(style))
    return t


def _quarterly_table(quarterly):
    """Render the quarterly/FY scenario table for the PDF. Actual quarters
    are labelled with (A), forecast with (F), FY is the total."""
    cols = quarterly["columns"]
    hdr = [Paragraph("<b>Line</b>", S_TBL_HDR)]
    for c in cols:
        suffix = {"actual": " (A)", "forecast": " (F)", "fy": ""}[c["kind"]]
        hdr.append(Paragraph("<b>{}{}</b>".format(pdf_safe(c["key"]), suffix), S_TBL_HDR))
    rows = [hdr]
    for ln in quarterly["lines"]:
        name = "<b>{}</b>".format(_esc(ln["line"])) \
               if ln["line"] in SUBTOTAL_LINES else _esc(ln["line"])
        cells = [Paragraph(name, S_TBL)]
        for c in cols:
            v = ln["scenario"][c["key"]]
            cells.append(Paragraph("{:,.0f}".format(v), S_TBL_NUM))
        rows.append(cells)
    label_w = 3.6 * cm
    num_w = (PAGE_W - label_w) / len(cols)
    t = Table(rows, colWidths=[label_w] + [num_w] * len(cols))
    style = [
        ("BACKGROUND",    (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING",   (0, 0), (-1, -1), 4),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 4),
    ]
    for i, ln in enumerate(quarterly["lines"], start=1):
        if ln["line"] in SUBTOTAL_LINES:
            style.append(("LINEABOVE", (0, i), (-1, i), 0.5, RULE_COLOR))
        if ln["line"] == EBIT_LABEL:
            style.append(("BACKGROUND", (0, i), (-1, i), LIGHT_BLUE))
    t.setStyle(TableStyle(style))
    return t


def _monthly_table(monthly, which):
    """Render one monthly table (which = 'scenario' | 'base' | 'delta').
    Rows = P&L lines, columns = months."""
    periods = monthly["periods"]
    hdr = [Paragraph("<b>Line</b>", S_TBL_HDR)]
    for p in periods:
        hdr.append(Paragraph("<b>{}</b>".format(pdf_safe(p)), S_TBL_HDR))
    rows = [hdr]
    for ln in monthly["lines"]:
        name = "<b>{}</b>".format(_esc(ln["line"])) \
               if ln["line"] in SUBTOTAL_LINES else _esc(ln["line"])
        cells = [Paragraph(name, S_TBL)]
        for p in periods:
            v = ln[which][p]
            if which == "delta":
                c = "#A32D2D" if v < 0 else ("#1D6B0F" if v > 0 else "#898781")
                cells.append(Paragraph(
                    '<font color="{}">{:+,.0f}</font>'.format(c, v), S_TBL_NUM))
            else:
                cells.append(Paragraph("{:,.0f}".format(v), S_TBL_NUM))
        rows.append(cells)
    label_w = 3.6 * cm
    num_w = (PAGE_W - label_w) / len(periods)
    t = Table(rows, colWidths=[label_w] + [num_w] * len(periods))
    style = [
        ("BACKGROUND",    (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("TOPPADDING",    (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("LEFTPADDING",   (0, 0), (-1, -1), 4),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 4),
    ]
    for i, ln in enumerate(monthly["lines"], start=1):
        if ln["line"] in SUBTOTAL_LINES:
            style.append(("LINEABOVE", (0, i), (-1, i), 0.5, RULE_COLOR))
        if ln["line"] == EBIT_LABEL:
            style.append(("BACKGROUND", (0, i), (-1, i), LIGHT_BLUE))
    t.setStyle(TableStyle(style))
    return t


def _held_constant_box(held_constant):
    if held_constant:
        txt = pdf_safe(" ".join(held_constant))
    else:
        txt = "No cross-driver assumptions were held constant for this scenario."
    inner = Paragraph(
        '<font color="#854F0B"><b>Assumptions held constant.</b></font> ' + txt,
        ParagraphStyle("hc", fontName="Helvetica", fontSize=9,
            textColor=BODY_DARK, leading=13))
    t = Table([[inner]], colWidths=[PAGE_W])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), AMBER_BG),
        ("LEFTPADDING",   (0, 0), (-1, -1), 10),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 10),
        ("TOPPADDING",    (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LINEABOVE",     (0, 0), (-1, -1), 2, AMBER),
        ("LINEBELOW",     (0, 0), (-1, -1), 2, AMBER),
    ]))
    return t


def _takeaways_box(takeaways):
    """Render the key takeaways as a highlighted block above the prose."""
    if not takeaways:
        return None
    bullets = []
    for t in takeaways:
        bullets.append(Paragraph(
            '<font color="#1A3A5C">•</font>  {}'.format(_esc_text(t)),
            ParagraphStyle("tk", fontName="Helvetica", fontSize=9.5,
                textColor=BODY_DARK, leading=14, leftIndent=4)))
    inner = [[b] for b in bullets]
    t = Table(inner, colWidths=[PAGE_W])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), LIGHT_BLUE),
        ("LEFTPADDING",   (0, 0), (-1, -1), 12),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 12),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LINEABOVE",     (0, 0), (-1, 0), 2, MID_BLUE),
        ("LINEBELOW",     (0, -1), (-1, -1), 2, MID_BLUE),
    ]))
    return t


def _assumptions_table(assumption_rows):
    """Render the base-versus-scenario assumptions comparison. Rows are the
    changed drivers; columns are the base and the scenario value."""
    if not assumption_rows:
        return None
    rows = [[
        Paragraph("<b>Driver</b>", S_TBL_HDR),
        Paragraph("<b>Base assumption</b>", S_TBL_HDR),
        Paragraph("<b>Scenario</b>", S_TBL_HDR),
    ]]
    for r in assumption_rows:
        rows.append([
            Paragraph(_esc(r["line"]), S_TBL),
            Paragraph(_esc(r["base"]), S_TBL),
            Paragraph('<font color="#2D6A9F"><b>{}</b></font>'.format(_esc(r["scenario"])), S_TBL),
        ])
    t = Table(rows, colWidths=[PAGE_W - 12*cm, 6*cm, 6*cm])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("LINEBELOW",     (0, 1), (-1, -1), 0.25, RULE_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 6),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 6),
        ("VALIGN",        (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return t


def _update_audit_field(field, value):
    """Patch a field on the most recent audit record."""
    if not AUDIT_LOG.exists():
        return
    lines = AUDIT_LOG.read_text(encoding="utf-8").strip().split("\n")
    if not lines or not lines[-1].strip():
        return
    last = json.loads(lines[-1])
    last[field] = value
    lines[-1] = json.dumps(last)
    AUDIT_LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_pdf(request, echo, deltas, analysis_type, held_constant, explanation, assumption_rows, takeaways,
              *, model=MODEL, figure_flags=None, input_files=None):
    """Build the scenario report: cover, the parse, the base vs scenario delta
    table, the explanation, and the held-constant box. Step 9: then the
    figure check's flags and the input files with their hashes; model is the
    model that served the run."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now      = datetime.now(timezone.utc)
    ts_file  = now.strftime("%Y-%m-%d_%H-%M-%S")
    ts_log   = now.isoformat()
    pdf_path = OUTPUT_DIR / "scenario_{}.pdf".format(ts_file)

    story = []
    story.append(_cover_block(DEFAULT_ENTITY, request, analysis_type, ts_log))
    story.append(Spacer(1, 0.4 * cm))

    story.append(_section_header("THE REQUEST"))
    story.append(Spacer(1, 0.2 * cm))
    story.append(Paragraph('<b>Asked:</b> "{}"'.format(clean_markdown(request)), S_BODY))
    story.append(Paragraph('<b>Parsed as:</b> {}'.format(clean_markdown(echo)), S_BODY))
    story.append(Spacer(1, 0.35 * cm))

    ebit_d = next((d for d in deltas if d["line"] == EBIT_LABEL), None)
    if ebit_d and ebit_d["delta"] != 0:
        _pct = (" ({:+.1%})".format(ebit_d["pct"])
                if ebit_d["pct"] is not None else "")
        story.append(Paragraph(
            '<b>EBIT moves {}{}, from {sym}{:,.0f} to {sym}{:,.0f} over the '
            'forecast horizon.</b>'.format(
                signed_money(ebit_d["delta"]), _pct,
                ebit_d["base"], ebit_d["scenario"],
                sym=CURRENCY_SYMBOL),
            S_BODY))
        story.append(Spacer(1, 0.35 * cm))

    assumptions_tbl = _assumptions_table(assumption_rows)
    if assumptions_tbl is not None:
        story.append(_section_header("ASSUMPTIONS"))
        story.append(Spacer(1, 0.2 * cm))
        story.append(assumptions_tbl)
        story.append(Spacer(1, 0.35 * cm))

    story.append(_section_header("BASE VERSUS SCENARIO"))
    story.append(Spacer(1, 0.2 * cm))
    story.append(_delta_table(deltas))
    story.append(Spacer(1, 0.35 * cm))

    story.append(_section_header("ANALYSIS"))
    story.append(Spacer(1, 0.25 * cm))
    takeaways_box = _takeaways_box(takeaways)
    if takeaways_box is not None:
        story.append(Paragraph("<b>Key takeaways</b>", S_BODY))
        story.append(Spacer(1, 0.15 * cm))
        story.append(takeaways_box)
        story.append(Spacer(1, 0.45 * cm))

    # Split the explanation into paragraphs on blank lines, and give each
    # paragraph its own spacing so the prose reads cleanly.
    para_text = clean_markdown(explanation)
    paragraphs = re.split(r'\n\s*\n', para_text)
    for i, para in enumerate(paragraphs):
        para = " ".join(para.split())   # collapse internal single newlines
        if not para:
            continue
        story.append(Paragraph(para, S_BODY_JUST))
        if i < len(paragraphs) - 1:
            story.append(Spacer(1, 0.22 * cm))
    story.append(Spacer(1, 0.3 * cm))
    story.append(_held_constant_box(held_constant))
    story.append(Spacer(1, 0.4 * cm))
    story.extend(_figure_check_section(figure_flags))
    story.extend(_input_files_section(input_files))

    story.append(HRFlowable(width="100%", thickness=0.5, color=RULE_COLOR))
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(
        "NL Scenario Modelling Copilot  ·  {}  ·  {}  ·  The request is parsed "
        "by AI, validated and computed deterministically, then explained. "
        "Figures are illustrative.".format(model, ts_log[:10]), S_META))

    doc = SimpleDocTemplate(
        str(pdf_path), pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
        title="What-if Scenario Analysis", author="NL Scenario Modelling Copilot")
    doc.build(story)
    _update_audit_field("pdf_file", str(pdf_path))

    print("[OK] PDF written")
    print("     PDF:  {}".format(pdf_path.name))
    return pdf_path


def export_deltas_csv(deltas, request, echo, held_constant, *, input_files=None):
    """Export the full P&L delta as the working artefact. Uses pandas to_csv
    so any commas are quoted correctly. Step 9c: the input files and their
    full SHA-256 follow the table."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now      = datetime.now(timezone.utc)
    ts_file  = now.strftime("%Y-%m-%d_%H-%M-%S")
    csv_path = OUTPUT_DIR / "scenario_deltas_{}.csv".format(ts_file)

    rows = []
    for d in deltas:
        rows.append({
            "line":     d["line"],
            "base":     round(d["base"], 2),
            "scenario": round(d["scenario"], 2),
            "delta":    round(d["delta"], 2),
            "pct":      "" if d["pct"] is None else round(d["pct"], 4),
        })
    df = pd.DataFrame(rows)
    csv_path.write_bytes((df.to_csv(index=False, lineterminator="\n")
                          + csv_hash_footer(input_files)).encode("utf-8"))
    _update_audit_field("csv_file", str(csv_path))

    print("[OK] Deltas CSV exported")
    print("     CSV:  {}".format(csv_path.name))
    return csv_path


# =============================================================================
# THREE-CASE REPORT — multi-column PDF, CSV, audit, explanation
# =============================================================================
CASE_NAMES = ["Pessimistic", "Realistic", "Optimistic"]

S_CARD = ParagraphStyle("Card", fontName="Helvetica", fontSize=9,
            textColor=MUTED, leading=12)


def format_case_value(line_item, value):
    """Show a case value in the driver's own units. Schedule drivers carry a
    scale factor, value drivers carry their real driver value."""
    dtype = LINE_ITEMS[line_item]
    if dtype in SCHEDULE_DRIVER_TYPES:
        return "{:.2f}x".format(value)
    if dtype == "fixed":
        return "{} {:,.0f}".format(CURRENCY_CODE, value)
    return "{:.2%}".format(value)


def _assumptions_table_multi(spreads):
    """Drivers down the side, cases across the top."""
    hdr = [Paragraph("<b>Driver</b>", S_TBL_HDR),
           Paragraph("<b>Base</b>", S_TBL_HDR)]
    for name in CASE_NAMES:
        hdr.append(Paragraph("<b>{}</b>".format(name), S_TBL_HDR))
    rows = [hdr]

    for line_item, sp in spreads.items():
        base_val = sp["realistic"]
        cells = [Paragraph(_esc(line_item), S_TBL),
                 Paragraph(_esc(format_case_value(line_item, base_val)), S_TBL)]
        for key, name in zip(("pessimistic", "realistic", "optimistic"), CASE_NAMES):
            txt = _esc(format_case_value(line_item, sp[key]))
            if name == "Realistic":
                cells.append(Paragraph(txt, S_TBL))
            else:
                cells.append(Paragraph(
                    '<font color="#2D6A9F">{}</font>'.format(txt), S_TBL))
        rows.append(cells)

    col = (PAGE_W - 3.4*cm) / 4
    t = Table(rows, colWidths=[3.4*cm, col, col, col, col])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("LINEBELOW",     (0, 1), (-1, -1), 0.25, RULE_COLOR),
        ("TOPPADDING",    (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
    ]))
    return t


def _multicase_table(delta_rows):
    """The full P&L: base plus the three cases, levels."""
    hdr = [Paragraph("<b>Line</b>", S_TBL_HDR),
           Paragraph("<b>Base</b>", S_TBL_HDR)]
    for name in CASE_NAMES:
        hdr.append(Paragraph("<b>{}</b>".format(name), S_TBL_HDR))
    rows = [hdr]

    for r in delta_rows:
        name = "<b>{}</b>".format(_esc(r["line"])) if r["line"] in SUBTOTAL_LINES \
               else _esc(r["line"])
        cells = [Paragraph(name, S_TBL),
                 Paragraph("{:,.0f}".format(r["base"]), S_TBL_NUM)]
        for case in CASE_NAMES:
            cells.append(Paragraph("{:,.0f}".format(r[case]), S_TBL_NUM))
        rows.append(cells)

    label_w = 5.0 * cm
    num_w   = (PAGE_W - label_w) / 4
    t = Table(rows, colWidths=[label_w, num_w, num_w, num_w, num_w])
    style = [
        ("BACKGROUND",    (0, 0), (-1, 0), TBL_HEADER),
        ("LINEBELOW",     (0, 0), (-1, 0), 0.75, MID_BLUE),
        ("TOPPADDING",    (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
    ]
    for i, r in enumerate(delta_rows, start=1):
        if r["line"] in SUBTOTAL_LINES:
            style.append(("LINEABOVE", (0, i), (-1, i), 0.5, RULE_COLOR))
        if r["line"] == EBIT_LABEL:
            style.append(("BACKGROUND", (0, i), (-1, i), LIGHT_BLUE))
    t.setStyle(TableStyle(style))
    return t


def _ebit_strip(ebit_row):
    """A highlighted strip showing EBIT against the base for each case."""
    if not ebit_row:
        return None
    label_w = 5.0 * cm
    num_w   = (PAGE_W - label_w) / 4
    cells = [Paragraph("<b>EBIT versus base</b>", S_TBL_HDR),
             Paragraph("", S_TBL_NUM)]
    for case in CASE_NAMES:
        d = ebit_row[case + "_delta"]
        c = "#A32D2D" if d < 0 else ("#1D6B0F" if d > 0 else "#898781")
        cells.append(Paragraph(
            '<font color="{}"><b>{:+,.0f}</b></font>'.format(c, d), S_TBL_NUM))
    t = Table([cells], colWidths=[label_w, num_w, num_w, num_w, num_w])
    t.setStyle(TableStyle([
        ("BACKGROUND",    (0, 0), (-1, -1), AMBER_BG),
        ("TOPPADDING",    (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING",   (0, 0), (-1, -1), 5),
        ("RIGHTPADDING",  (0, 0), (-1, -1), 5),
        ("LINEABOVE",     (0, 0), (-1, -1), 1.5, AMBER),
        ("LINEBELOW",     (0, 0), (-1, -1), 1.5, AMBER),
    ]))
    return t


def build_three_case_takeaways(delta_rows, driver_names):
    """Derive the key takeaways for a three-case run. Pure Python."""
    by = {r["line"]: r for r in delta_rows}
    e  = by.get(EBIT_LABEL)
    if not e:
        return []
    b, p, o = e["base"], e["Pessimistic"], e["Optimistic"]
    down, up = p - b, o - b
    t = [
        "EBIT ranges from {:,.0f} in the pessimistic case to {:,.0f} in the "
        "optimistic case, against a base of {:,.0f}.".format(p, o, b),
        "Downside {:+,.0f}, upside {:+,.0f}, a total spread of {:,.0f}.".format(
            down, up, o - p),
    ]
    if down != 0 and up != 0:
        skew = abs(down) / abs(up)
        if skew > 1.15:
            t.append("The downside is about {:.0%} of the upside in size, so the "
                     "risk outweighs the reward here.".format(skew))
        elif skew < 0.87:
            t.append("The upside exceeds the downside by roughly {:.0%}.".format(1 / skew))
        else:
            t.append("The downside and upside are broadly symmetric.")
    t.append("Drivers flexed together: {}.".format(", ".join(driver_names)))
    return t


def _plain(value):
    """A number to as many places as it needs, up to two: 50, 12.5, 33.33."""
    return "{:g}".format(round(float(value), 2))


def _spread_name(line_item):
    """A flexed driver as the spread line names it."""
    kind = LINE_ITEMS[line_item]
    if kind in ("seasonal_yoy", "growth_pct"):
        return line_item + " growth"
    if kind in SCHEDULE_DRIVER_TYPES:
        return SCHEDULE_PHRASE[line_item]
    return line_item


def _spread_gap(line_item, gap):
    """How far a case sits from the realistic case, in the driver's units:
    points for a rate, money for a fixed cost, percent for a schedule's
    scale factor."""
    kind = LINE_ITEMS[line_item]
    if kind in SCHEDULE_DRIVER_TYPES:
        return "{} percent".format(_plain(abs(gap) * 100))
    if kind == "fixed":
        return "{} {:,.0f}".format(CURRENCY_CODE, abs(gap))
    return "{:.2f} points".format(abs(gap) * 100)


def _spread_text(line_item, sp):
    """One driver's spread: "Revenue growth 0.15 points either side", or each
    side's own distance when the two differ as written."""
    down = _spread_gap(line_item, sp["realistic"] - sp["pessimistic"])
    up = _spread_gap(line_item, sp["optimistic"] - sp["realistic"])
    name = _spread_name(line_item)
    if down == up:
        return "{} {} either side".format(name, down)
    return "{} {} to the pessimistic case and {} to the optimistic case".format(
        name, down, up)


def three_case_lines(delta_rows, spreads):
    """Step 10a: the differences the three-case prompt gives. EBIT's and
    Revenue's difference from the base in each case, their range, and which
    side is the larger and by how much; then each driver's spread. Each is
    worked from the run's exact values and rounded once. For the sample:
    "EBIT difference from base: pessimistic -30,153, optimistic +30,217;
    range 60,371; the upside is larger by 64." """
    by = {r["line"]: r for r in delta_rows}
    lines = []
    for label, line in (("EBIT", EBIT_LABEL), ("Revenue", "Revenue")):
        r = by.get(line)
        if r is None:
            continue
        down, up = r["Pessimistic_delta"], r["Optimistic_delta"]
        cases = ["pessimistic {:+,.0f}".format(down)]
        if r["Realistic_delta"] != 0:
            cases.append("realistic {:+,.0f}".format(r["Realistic_delta"]))
        cases.append("optimistic {:+,.0f}".format(up))
        text = "{} difference from base: {}; range {:,.0f}".format(
            label, ", ".join(cases), abs(r["Optimistic"] - r["Pessimistic"]))
        larger = abs(up) - abs(down)
        if "{:,.0f}".format(abs(larger)) != "0":
            text += "; the {} is larger by {:,.0f}".format(
                "upside" if larger > 0 else "downside", abs(larger))
        lines.append(text + ".")
    if spreads:
        lines.append("Spread of each driver: {}.".format(
            "; ".join(_spread_text(li, sp) for li, sp in spreads.items())))
    return lines


def build_three_case_prompt(delta_rows, spreads, basis_text):
    """The prompts for the three-case explanation, (system, user). Apart
    from the call (Step 11), so the page can ask for a redraft with the
    same prompts; the words are as before."""
    by = {r["line"]: r for r in delta_rows}
    e  = by.get(EBIT_LABEL)
    driver_lines = []
    for line_item, sp in spreads.items():
        driver_lines.append("  {}: pessimistic {}, realistic {}, optimistic {}".format(
            line_item,
            format_case_value(line_item, sp["pessimistic"]),
            format_case_value(line_item, sp["realistic"]),
            format_case_value(line_item, sp["optimistic"])))

    system_prompt = (
        "You are an FP&A analyst explaining a three case scenario analysis to a "
        "finance team. The numbers are already computed. You explain them and "
        "you never invent or recompute a figure. All monetary figures are in "
        "{ccy}.\n\n"
        "<rules>\n"
        "- Lead with the EBIT range across the three cases and what it means "
        "for planning.\n"
        "- Note whether the downside or the upside is larger, and say what that "
        "implies.\n"
        "- Name the drivers that were flexed and how they move together.\n"
        "- State clearly that the realistic case is the base plan, so its "
        "figures match the base.\n"
        "- State what the model holds constant: drivers not selected do not "
        "move, and this model does not link marketing or customers to revenue.\n"
        "- {rule} {differences}\n"
        "- Two short paragraphs. Standard ASCII only, no arrows or dashes.\n"
        "</rules>"
    ).format(ccy=CURRENCY_CODE, rule=NO_NEW_ARITHMETIC,
             differences=DIFFERENCES_RULE)
    user_prompt = (
        "Drivers flexed:\n{drivers}\n\n"
        "How the cases were set: {basis}\n\n"
        "EBIT: base {b:,.0f}, pessimistic {p:,.0f}, realistic {r:,.0f}, "
        "optimistic {o:,.0f}\n"
        "{differences}\n\n"
        "Explain the analysis."
    ).format(
        drivers="\n".join(driver_lines), basis=basis_text,
        b=e["base"], p=e["Pessimistic"], r=e["Realistic"], o=e["Optimistic"],
        differences="\n".join(three_case_lines(delta_rows, spreads)),
    )

    return system_prompt, user_prompt


def call_claude_explain_three_case(delta_rows, spreads, basis_text, client=None):
    """The model narrates across the three cases; the numbers are already
    computed. Through src/model_call.py: returns the CallResult, whose text
    is the explanation; a reply with no text raises ModelCallFailed."""
    client = client or globals().get("client")
    if client is None:
        raise RuntimeError("No Anthropic client available.")
    system_prompt, user_prompt = build_three_case_prompt(
        delta_rows, spreads, basis_text)

    print("\n[..] Explaining the three cases with Claude...")
    result = call_model(client, system=system_prompt, user=user_prompt)
    text_of(result)
    return result


def _three_case_story(spreads, delta_rows, explanation, takeaways, basis_text,
                      *, model=MODEL, figure_flags=None, input_files=None, note=None,
                      earlier=None):
    """Build the reportlab story (list of flowables) for the three-case report.
    Shared by write_three_case_pdf (CLI, writes to file) and
    three_case_pdf_bytes (web, writes to BytesIO). Step 9: after the
    explanation, the figure check's flags and the input files with their
    hashes; model is the model that served the run. Step 11: note, the
    reviewer's note on a live web run, follows the explanation, and earlier,
    the drafts not signed, follows the note."""
    now = datetime.now(timezone.utc)
    ts_log = now.isoformat()
    ebit_row = next((r for r in delta_rows if r["line"] == EBIT_LABEL), None)

    story = []
    story.append(_cover_block(DEFAULT_ENTITY, "three case analysis", "three-case", ts_log))
    story.append(Spacer(1, 0.4 * cm))

    story.append(_section_header("CASES"))
    story.append(Spacer(1, 0.2 * cm))
    story.append(_assumptions_table_multi(spreads))
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(
        '<font color="#898781">How the cases were set: {}. The realistic case '
        'is the base plan.</font>'.format(_esc(basis_text)), S_CARD))
    story.append(Spacer(1, 0.35 * cm))

    story.append(_section_header("PROFIT AND LOSS ACROSS CASES"))
    story.append(Spacer(1, 0.2 * cm))
    story.append(_multicase_table(delta_rows))
    strip = _ebit_strip(ebit_row)
    if strip is not None:
        story.append(Spacer(1, 0.2 * cm))
        story.append(strip)
    story.append(Spacer(1, 0.4 * cm))

    story.append(_section_header("ANALYSIS"))
    story.append(Spacer(1, 0.25 * cm))
    tk = _takeaways_box(takeaways)
    if tk is not None:
        story.append(Paragraph("<b>Key takeaways</b>", S_BODY))
        story.append(Spacer(1, 0.15 * cm))
        story.append(tk)
        story.append(Spacer(1, 0.45 * cm))
    for i, para in enumerate(re.split(r'\n\s*\n', clean_markdown(explanation))):
        para = " ".join(para.split())
        if para:
            story.append(Paragraph(para, S_BODY_JUST))
            story.append(Spacer(1, 0.22 * cm))
    story.append(Spacer(1, 0.2 * cm))
    story.extend(_note_section(note))
    story.extend(_earlier_section(earlier))
    story.extend(_figure_check_section(figure_flags))
    story.extend(_input_files_section(input_files))

    story.append(HRFlowable(width="100%", thickness=0.5, color=RULE_COLOR))
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(
        "NL Scenario Modelling Copilot  ·  {}  ·  {}  ·  Cases are set "
        "deterministically and computed by the model; the commentary explains "
        "them. Figures are illustrative.".format(model, ts_log[:10]), S_META))
    return story


def write_three_case_pdf(spreads, delta_rows, explanation, takeaways, basis_text,
                         *, model=MODEL, figure_flags=None, input_files=None):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    ts_file = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    pdf_path = OUTPUT_DIR / "three_case_{}.pdf".format(ts_file)

    story = _three_case_story(spreads, delta_rows, explanation, takeaways, basis_text,
                              model=model, figure_flags=figure_flags,
                              input_files=input_files)

    doc = SimpleDocTemplate(
        str(pdf_path), pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
        title="Three Case Scenario Analysis", author="NL Scenario Modelling Copilot")
    doc.build(story)
    _update_audit_field("pdf_file", str(pdf_path))
    print("[OK] PDF written")
    print("     PDF:  {}".format(pdf_path.name))
    return pdf_path


def export_three_case_csv(delta_rows, *, input_files=None):
    """The three-case CSV; Step 9c: the input files and their full SHA-256
    follow the table."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    ts_file  = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    csv_path = OUTPUT_DIR / "three_case_{}.csv".format(ts_file)
    rows = []
    for r in delta_rows:
        row = {"line": r["line"], "base": round(r["base"], 2)}
        for case in CASE_NAMES:
            row[case.lower()]                = round(r[case], 2)
            row[case.lower() + "_delta"]     = round(r[case + "_delta"], 2)
        rows.append(row)
    csv_path.write_bytes((pd.DataFrame(rows).to_csv(index=False, lineterminator="\n")
                          + csv_hash_footer(input_files)).encode("utf-8"))
    _update_audit_field("csv_file", str(csv_path))
    print("[OK] CSV exported")
    print("     CSV:  {}".format(csv_path.name))
    return csv_path


def write_three_case_audit(spreads, delta_rows, basis_text, *, model=MODEL,
                           explanation=None, figure_flags=(), input_files=None):
    """Append the three-case run's audit record. Step 9: as write_audit, the
    model that served it, input_files and, with an explanation, its SHA-256
    and the figure check's flags."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    if input_files is None:
        input_files = run_input_files()

    ebit = next((r for r in delta_rows if r["line"] == EBIT_LABEL), None)
    audit = {
        "run_id":        now.isoformat(),
        "project":       "nl-scenario-copilot",
        "entity":        DEFAULT_ENTITY,
        "analysis_type": "three-case",
        "drivers_flexed": list(spreads.keys()),
        "cases": {li: {k: sp[k] for k in ("pessimistic", "realistic", "optimistic")}
                  for li, sp in spreads.items()},
        "basis":         basis_text,
        "ebit_base":         ebit["base"] if ebit else None,
        "ebit_pessimistic":  ebit["Pessimistic"] if ebit else None,
        "ebit_realistic":    ebit["Realistic"] if ebit else None,
        "ebit_optimistic":   ebit["Optimistic"] if ebit else None,
        "model":         model,
        "effort":        EFFORT,
        "held_constant": [
            "Drivers not selected do not move in this run.",
            "The realistic case is the base plan, so it matches the base by design.",
            "This model does not link marketing or customer changes to revenue, "
            "which is forecast on its own trend.",
        ],
        "pdf_file":      None,
        "csv_file":      None,
        "input_hashes":  _input_hashes(),
        "input_files":   dict(input_files),
        "requires_review": True,
        "human_reviewed": False,
    }
    if explanation is not None:
        audit["explanation_sha256"] = lineage.text_sha256(explanation)
        audit.update(figures.figure_check_record(figure_flags))
    with open(AUDIT_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(audit) + "\n")
    print("\n[OK] Audit record written")
    return audit
