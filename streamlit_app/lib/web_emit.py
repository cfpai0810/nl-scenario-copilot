# =============================================================================
# lib/web_emit.py: web-safe output (PDF to bytes, no disk, no shared file)
# =============================================================================
# The CLI's write_pdf builds a story from pure reportlab helpers, writes it to
# a file, and mutates the shared audit JSONL. On the web we want the SAME
# report as downloadable bytes, with no server-side file writes and no shared-
# file mutation (which would corrupt across users). This reuses step6's pure
# story-builders and targets a BytesIO buffer instead of a path.
# =============================================================================

from io import BytesIO
from datetime import datetime, timezone

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, HRFlowable, Image,
)

# Reuse the PURE builders from the existing explainer — no rebuild.
from src.step6_explainer import (
    _cover_block, _section_header, _assumptions_table, _delta_table,
    _held_constant_box, _takeaways_box, _monthly_table, _quarterly_table,
    _three_case_story, _figure_check_section, _input_files_section,
    _note_section, _earlier_section,
    csv_hash_footer,
    clean_markdown, pdf_safe, signed_money,
    S_BODY, S_BODY_JUST, S_META, RULE_COLOR, DARK_BLUE,
)
from reportlab.lib.styles import ParagraphStyle
from config import MODEL, DEFAULT_ENTITY, EBIT_LABEL, CURRENCY_SYMBOL

import re

# The sign-off status line under the cover of a live run's report (Step 5b)
S_STATUS = ParagraphStyle("Status", fontName="Helvetica-Bold", fontSize=10,
                          textColor=DARK_BLUE, leading=14)


def _status_paragraph(status_line):
    """The report's sign-off status line (src/signoff.py's pdf_status_line),
    escaped by pdf_safe so a reviewer's name is never read as markup."""
    return Paragraph(pdf_safe(status_line), S_STATUS)


def scenario_pdf_bytes(request, echo, deltas, analysis_type, held_constant,
                       explanation, assumption_rows, takeaways,
                       monthly=None, quarterly=None, quarterly_ebit=None,
                       status_line=None, *, model=None, figure_flags=None,
                       input_files=None, note=None, earlier=None):
    """Build the single-scenario report and return it as PDF bytes for a
    download button. Reuses the exact story-builders the CLI PDF uses; only
    the output target (a BytesIO buffer) and the skipped audit-file mutation
    differ. status_line is the live run's sign-off status (DRAFT or FINAL),
    printed under the cover; left as None, nothing is added. Step 9: model
    is the model that served the run (None is config's MODEL); after the
    held-constant box come the figure check's flags and the input files with
    the first 12 characters of each SHA-256. Step 11: note, the reviewer's
    note on the live run, follows the explanation, in the DRAFT and the
    FINAL PDF alike; explanation and figure_flags are then the draft the
    reviewer signs (or would sign now), and earlier, every other draft, each
    marked not signed, follows the note."""
    now = datetime.now(timezone.utc)
    ts_log = now.isoformat()
    buffer = BytesIO()

    story = []
    story.append(_cover_block(DEFAULT_ENTITY, request, analysis_type, ts_log))
    story.append(Spacer(1, 0.4 * cm))
    if status_line:
        story.append(_status_paragraph(status_line))
        story.append(Spacer(1, 0.3 * cm))

    story.append(_section_header("THE REQUEST"))
    story.append(Spacer(1, 0.2 * cm))
    story.append(Paragraph('<b>Asked:</b> "{}"'.format(clean_markdown(request)), S_BODY))
    story.append(Paragraph('<b>Parsed as:</b> {}'.format(clean_markdown(echo)), S_BODY))
    story.append(Spacer(1, 0.35 * cm))

    PAGE_W = A4[0] - 4 * cm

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

    if quarterly_ebit:
        from streamlit_app.lib.charts import build_quarterly_chart, chart_png_bytes
        _fig = build_quarterly_chart(quarterly_ebit)
        _imgbuf = chart_png_bytes(_fig)
        _iw, _ih = ImageReader(_imgbuf).getSize()
        _imgbuf.seek(0)
        story.append(Image(_imgbuf, width=PAGE_W,
                           height=PAGE_W * _ih / _iw))
        if quarterly:
            _ebit_ln = next((l for l in quarterly["lines"]
                             if l["line"] == EBIT_LABEL), None)
            if _ebit_ln:
                _fy = quarterly["columns"][-1]["key"]
                story.append(Paragraph(
                    '<font color="#898781">Full-year EBIT moves from '
                    '{sym}{:,.0f} to {sym}{:,.0f} ({}).</font>'.format(
                        _ebit_ln["base"][_fy],
                        _ebit_ln["scenario"][_fy],
                        signed_money(_ebit_ln["scenario"][_fy] - _ebit_ln["base"][_fy]),
                        sym=CURRENCY_SYMBOL),
                    S_META))
        story.append(Spacer(1, 0.35 * cm))

    atbl = _assumptions_table(assumption_rows)
    if atbl is not None:
        story.append(_section_header("ASSUMPTIONS"))
        story.append(Spacer(1, 0.2 * cm))
        story.append(atbl)
        story.append(Spacer(1, 0.35 * cm))

    story.append(_section_header("BASE VERSUS SCENARIO"))
    story.append(Spacer(1, 0.2 * cm))
    story.append(_delta_table(deltas))
    story.append(Spacer(1, 0.35 * cm))

    if quarterly:
        story.append(_section_header("FULL YEAR (QUARTERLY)"))
        story.append(Spacer(1, 0.2 * cm))
        story.append(_quarterly_table(quarterly))
        story.append(Spacer(1, 0.1 * cm))
        story.append(Paragraph(
            '<font color="#898781">Columns marked (A) are actuals; '
            '(F) are scenario forecast. FY combines them.</font>',
            S_META))
        story.append(Spacer(1, 0.35 * cm))

    if monthly:
        story.append(_section_header("MONTHLY CHANGE VS BASE"))
        story.append(Spacer(1, 0.2 * cm))
        story.append(_monthly_table(monthly, "delta"))
        story.append(Spacer(1, 0.35 * cm))

    story.append(_section_header("ANALYSIS"))
    story.append(Spacer(1, 0.25 * cm))
    tbox = _takeaways_box(takeaways)
    if tbox is not None:
        story.append(Paragraph("<b>Key takeaways</b>", S_BODY))
        story.append(Spacer(1, 0.15 * cm))
        story.append(tbox)
        story.append(Spacer(1, 0.45 * cm))

    for i, para in enumerate(re.split(r'\n\s*\n', clean_markdown(explanation))):
        para = " ".join(para.split())
        if para:
            story.append(Paragraph(para, S_BODY_JUST))
            story.append(Spacer(1, 0.22 * cm))

    story.extend(_note_section(note))
    story.extend(_earlier_section(earlier))
    story.append(Spacer(1, 0.1 * cm))
    story.append(_held_constant_box(held_constant))
    story.append(Spacer(1, 0.4 * cm))
    story.extend(_figure_check_section(figure_flags))
    story.extend(_input_files_section(input_files))
    story.append(HRFlowable(width="100%", thickness=0.5, color=RULE_COLOR))
    story.append(Spacer(1, 0.15 * cm))
    story.append(Paragraph(
        "Scenario Modelling Copilot  ·  {}  ·  {}  ·  The request is parsed by "
        "the model, validated and computed deterministically, then explained. "
        "Figures are illustrative.".format(model or MODEL, ts_log[:10]), S_META))

    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
        title="Scenario Analysis", author="Scenario Modelling Copilot")
    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def three_case_pdf_bytes(spreads, delta_rows, explanation, takeaways,
                         basis_text, case_monthly=None, status_line=None,
                         *, model=None, figure_flags=None, input_files=None,
                         note=None, earlier=None):
    """Build the three-case report and return it as PDF bytes. Reuses the same
    shared story builder the CLI PDF uses; only the output target differs.
    status_line is the live run's sign-off status (DRAFT or FINAL), printed
    under the cover; left as None, nothing is added. Step 9: model, the
    figure check's flags and the input files, as the CLI's report. Step 11:
    note, the reviewer's note on the live run, after the explanation, then
    earlier, the drafts not signed."""
    buffer = BytesIO()
    story = _three_case_story(spreads, delta_rows, explanation, takeaways,
                              basis_text, model=model or MODEL,
                              figure_flags=figure_flags, input_files=input_files,
                              note=note, earlier=earlier)

    if case_monthly:
        PAGE_W = A4[0] - 4 * cm
        from streamlit_app.lib.charts import build_three_case_chart, chart_png_bytes
        _fig = build_three_case_chart(case_monthly)
        _imgbuf = chart_png_bytes(_fig)
        _iw, _ih = ImageReader(_imgbuf).getSize()
        _imgbuf.seek(0)
        story.insert(2, Image(
            _imgbuf, width=PAGE_W, height=PAGE_W * _ih / _iw))
        story.insert(3, Spacer(1, 0.25 * cm))

    if status_line:
        # Under the cover and its spacer, above the chart and the cases
        story.insert(2, _status_paragraph(status_line))
        story.insert(3, Spacer(1, 0.3 * cm))

    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm,
        title="Three Case Scenario Analysis",
        author="Scenario Modelling Copilot")
    doc.build(story)
    buffer.seek(0)
    return buffer.getvalue()


def three_case_csv_bytes(delta_rows, input_files=None):
    """Build the three-case CSV and return it as bytes for a download button.
    Step 9c: the input files and their full SHA-256 follow the table, as in
    the CLI's CSV (None hashes the five input files in config.py)."""
    import csv
    from io import StringIO
    from src.step6_explainer import CASE_NAMES
    buf = StringIO()
    fields = ["line", "base"]
    for case in CASE_NAMES:
        fields.extend([case.lower(), case.lower() + "_delta"])
    w = csv.DictWriter(buf, fieldnames=fields)
    w.writeheader()
    for r in delta_rows:
        row = {"line": r["line"], "base": round(r["base"], 2)}
        for case in CASE_NAMES:
            row[case.lower()] = round(r[case], 2)
            row[case.lower() + "_delta"] = round(r[case + "_delta"], 2)
        w.writerow(row)
    # The csv module ends its rows with \r\n; the footer's rows end the same way
    footer = csv_hash_footer(input_files).replace("\n", "\r\n")
    return (buf.getvalue() + footer).encode("utf-8")
