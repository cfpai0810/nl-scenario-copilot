"""Step 11 on Project 4: the reviewer's note on the live result of both tool
pages, Single what-if and Three-case, line by line (the brief's section 6).

Stage 1, the note: the section under the explanation and its box; the
refusals and the cleaning on the page; the saved note with its line; the
sign-off record (reviewer_note, signed_note_sha256, notes_replaced); a note
clears nothing; the note in the DRAFT and the FINAL web PDF, once, and the
command line's PDFs as before; read only after sign-off; a new result has no
note.

No test reaches the network or needs a key: a fake client plays the model.
"""

import hashlib

import pytest
from streamlit.testing.v1.element_tree import Block

from src import lineage
from src.review_note import (
    NOTE_EMPTY_REFUSAL, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_NAME_REFUSAL,
    NOTE_SIGNED_REFUSAL, clean_note,
)
from src.signoff import FINAL, when_text
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from tests.test_pipeline import _pdf_text, downloads  # noqa: F401  (fixtures and helpers)
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    PARSE, ROOT, TEXT, TEXT3, _live, _ok, _stand_in_key_accepted,
)

# The shared parts, the same bytes in all five projects (section 2)
SHARED = {
    "src/review_note.py":
        "0928d09a595311a625f48fc05a2d217dd31486831ff66c8c566b5b3bc86c9629",
    "tests/test_review_note.py":
        "b2fc1e7fbb597ed82eae8f2a0832a380c01b65b1d9751b9a15de385ed2485a3d",
    "src/lineage.py":
        "b3af93b4a8d261c982bc81f8d18db9fda561811609c445af54d0a0d94958f599",
    "streamlit_app/lib/note_box.py":
        "667b6f5cab32e1dcac8d3ca1a060ffefc20744d3d30ea4c0309c4154fffd67b7",
}
NOTE = ("The lower new-customer target reflects pausing the paid-search channel, "
        "agreed at the July steering meeting. R&D is unchanged.")
HEADING = "#### " + NOTE_HEADING
REFUSALS = (NOTE_NAME_REFUSAL, NOTE_EMPTY_REFUSAL, NOTE_SIGNED_REFUSAL)
EMPTY_SECTION = [("markdown", HEADING), ("markdown", NOTE_MEANS),
                 ("text_area", "Note"), ("button", "Add note")]
# The single what-if's explanation with one figure typed wrong
SEEDED = TEXT.replace("76,800", "76,000")
# The two pages: (path, key prefix, the result's key, the explanation's
# outcomes with no flag, with a flag)
PAGES = {
    "single": ("single", "swi_", "result", [_ok(PARSE), _ok(TEXT)],
               [_ok(PARSE), _ok(SEEDED)]),
    "three-case": ("three-case", "tc_", "tc_result", [_ok(TEXT3)],
                   [_ok(TEXT3 + " EBIT rises by 30,154.")]),
}
PAGE_IDS = list(PAGES)


def _flow(block):
    """Everything under a block in the order the page draws it, as (type,
    text): a markdown's or a caption's text, or a widget's label."""
    out = []
    for index in sorted(block.children):
        node = block.children[index]
        if isinstance(node, Block):
            out += _flow(node)
        elif node.type in ("markdown", "caption", "warning"):
            out.append((node.type, node.value))
        else:
            out.append((node.type, getattr(node, "label", None)))
    return out


def _note_section(at):
    """The Reviewer's note section in "Run it yourself", from its heading to
    the next download, rule or heading."""
    flow = _flow(at.tabs[1])
    start = flow.index(("markdown", HEADING))
    found = []
    for kind, text in flow[start:]:
        if found and (kind in ("download_button", "divider") or (
                kind == "markdown" and (text == "---" or text.startswith("#### ")))):
            break
        found.append((kind, text))
    return found


def _signoff_section(at):
    values = [m.value for m in at.tabs[1].markdown]
    return values[values.index("#### Sign-off"):]


def _run(page, monkeypatch, flagged=False):
    path, prefix, key, plain, seeded = PAGES[page]
    at, _ = _live(path, seeded if flagged else plain, monkeypatch)
    return at, prefix, key


def _name(at, prefix, name):
    at.text_input(key=prefix + "reviewer").input(name).run()


def _add(at, prefix, text, name=None):
    """Writes the note (set_value, so a note over the limit still reaches the
    page) and presses Add note."""
    if name is not None:
        _name(at, prefix, name)
    at.text_area(key=prefix + "note_text").set_value(text).run()
    at.button(key=prefix + "btn_note").click().run()
    assert not at.exception, at.exception


def _sign(at, prefix, name=None):
    if name is not None:
        _name(at, prefix, name)
    at.text_input(key=prefix + "sign").input("SIGN").run()
    at.button(key=prefix + "btn_signoff").click().run()
    assert not at.exception, at.exception


def _note_refusals(at):
    return [w.value for w in at.tabs[1].warning if w.value in REFUSALS]


def _row(at, key):
    (row,) = [r for r in at.session_state["audit_runs"]
              if r["run_id"] == at.session_state[key]["run_id"]]
    return row


def _squeezed(text):
    return "".join(text.split())


class Test11Shared:
    def test_line1_the_shared_files_are_the_series_bytes(self):
        for rel, sha in SHARED.items():
            assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha, rel


@pytest.mark.parametrize("page", PAGE_IDS)
class Test11Stage1TheNote:
    def test_the_section_sits_between_the_box_and_signoff(self, page, monkeypatch):
        at, prefix, key = _run(page, monkeypatch, flagged=True)
        flags = at.session_state[key]["figure_flags"]
        assert flags
        values = [m.value for m in at.tabs[1].markdown]
        assert values.index(figure_box_html(flags)) < values.index(HEADING) < values.index(
            "#### Sign-off")
        assert _note_section(at) == EMPTY_SECTION
        (area,) = at.tabs[1].text_area
        assert (area.key, area.max_chars, area.value) == (prefix + "note_text", NOTE_LIMIT, "")
        assert not at.button(key=prefix + "btn_note").disabled

    def test_line3_the_refusals_on_the_page(self, page, monkeypatch):
        at, prefix, key = _run(page, monkeypatch)
        for name in ("", "\x07\x1b "):
            _add(at, prefix, NOTE, name=name)
            assert _note_refusals(at) == [NOTE_NAME_REFUSAL]
            assert prefix + "note" not in at.session_state
        for text in ("   \n  ", "\x00\x07\x1b"):
            _add(at, prefix, text, name="A. Reviewer")
            assert _note_refusals(at) == [NOTE_EMPTY_REFUSAL]
            assert prefix + "note" not in at.session_state
        assert "reviewer_note" not in _row(at, key)
        assert "notes_replaced" not in _row(at, key)
        # The refusal shows once, under the button; the next run, the section
        # is as it was
        assert _note_section(at) == EMPTY_SECTION + [("warning", NOTE_EMPTY_REFUSAL)]
        at.run()
        assert _note_section(at) == EMPTY_SECTION

    def test_line3_the_cleaning_on_the_page(self, page, monkeypatch):
        at, prefix, key = _run(page, monkeypatch)
        raw = "  \x07Line one\n\nLine\ttwo \x1b  "
        _add(at, prefix, raw, name="A. Reviewer")
        assert at.session_state[prefix + "note"].text == clean_note(raw) == (
            "Line one\n\nLinetwo")
        assert not _note_refusals(at)
        _add(at, prefix, "x" * (NOTE_LIMIT + 1))
        assert at.session_state[prefix + "note"].text == "x" * NOTE_LIMIT

    def test_line4_a_saved_note_shows_under_the_heading_with_its_line(self, page,
                                                                     monkeypatch):
        at, prefix, key = _run(page, monkeypatch)
        _add(at, prefix, NOTE, name="A. Reviewer")
        note = at.session_state[prefix + "note"]
        assert (note.by, note.text) == ("A. Reviewer", NOTE)
        assert note.line == "Added by A. Reviewer on {}.".format(when_text(note.at))
        assert _note_section(at) == EMPTY_SECTION[:2] + [
            ("markdown", note_html(note))] + EMPTY_SECTION[2:]
        assert "R&amp;D" in note_html(note) and note.line in note_html(note)

    def test_line5_the_record_with_a_note_and_a_replaced_note(self, page, monkeypatch):
        at, prefix, key = _run(page, monkeypatch)
        _add(at, prefix, "A first note.", name="A. Reviewer")
        first = at.session_state[prefix + "note"]
        assert _row(at, key)["reviewer_note"] == first.record()
        assert _row(at, key)["notes_replaced"] == []
        _add(at, prefix, NOTE)
        note = at.session_state[prefix + "note"]
        assert _note_section(at)[2] == ("markdown", note_html(note))
        assert _row(at, key)["notes_replaced"] == [first.record()]
        _sign(at, prefix)
        row = _row(at, key)
        assert row["status"] == FINAL
        assert row["reviewer_note"] == note.record() == {
            "text": NOTE, "by": "A. Reviewer", "at": note.at.isoformat(),
            "sha256": lineage.text_sha256(NOTE)}
        assert row["signed_note_sha256"] == lineage.text_sha256(NOTE)
        assert row["notes_replaced"] == [first.record()]
        assert row["signed_text_sha256"] == lineage.text_sha256(
            at.session_state[key]["explanation"])

    def test_line5_without_a_note_both_are_null(self, page, monkeypatch):
        at, prefix, key = _run(page, monkeypatch)
        _sign(at, prefix, "A. Reviewer")
        row = _row(at, key)
        assert row["status"] == FINAL
        assert row["reviewer_note"] is None and row["signed_note_sha256"] is None
        assert row["notes_replaced"] == []

    def test_line6_a_note_clears_nothing(self, page, monkeypatch):
        def run(with_note):
            at, prefix, key = _run(page, monkeypatch, flagged=True)
            assert at.session_state[key]["figure_flags"]
            if with_note:
                _add(at, prefix, "This explains the warnings.", name="A. Reviewer")
                assert prefix + "note" in at.session_state
            else:
                _name(at, prefix, "A. Reviewer")
            section = _signoff_section(at)
            assert "Outstanding before you sign:" in section
            _sign(at, prefix)
            row = _row(at, key)
            return section, row["acknowledged_flags"], row["acknowledged_at_sign_off"]

        without, with_note = run(False), run(True)
        assert with_note == without
        assert without[1] and without[2]

    def test_line7_the_web_pdf_holds_the_note_once_in_draft_and_final(
            self, page, monkeypatch, downloads):
        at, prefix, key = _run(page, monkeypatch)
        assert NOTE_HEADING.upper() not in _pdf_text(downloads(at, "Download the DRAFT PDF"))
        _add(at, prefix, NOTE + "\nA second line.", name="Zo\u00eb \u674e")
        note = at.session_state[prefix + "note"]
        line = "Added by Zo\u00eb ? on {}.".format(when_text(note.at))

        def holds_it_once(pdf):
            # The PDF draws "R&D" in three runs, so the words are compared
            # without their spaces
            pdf = _squeezed(pdf)
            heading, said, line_ = (_squeezed(part) for part in (
                NOTE_HEADING.upper(), note.text, line))
            for part in (heading, said, line_):
                assert pdf.count(part) == 1, part
            assert (pdf.index("ANALYSIS") < pdf.index(heading) < pdf.index(said)
                    < pdf.index(line_) < pdf.index("FIGURESANDWORDSTOCHECK"))

        draft = _pdf_text(downloads(at, "Download the DRAFT PDF"))
        assert "DRAFT: not signed off" in draft
        holds_it_once(draft)
        _sign(at, prefix)
        final = _pdf_text(downloads(at, "Download the FINAL PDF"))
        assert "FINAL: signed off by Zo\u00eb ?" in final
        holds_it_once(final)

    def test_line8_after_signoff_the_note_cannot_change(self, page, monkeypatch):
        at, prefix, key = _run(page, monkeypatch)
        _add(at, prefix, NOTE, name="A. Reviewer")
        note = at.session_state[prefix + "note"]
        _sign(at, prefix)
        assert _note_section(at) == [
            ("markdown", HEADING), ("markdown", NOTE_MEANS), ("markdown", note_html(note)),
            ("button", "Add note"), ("caption", NOTE_SIGNED_REFUSAL)]
        assert not at.tabs[1].text_area
        assert at.button(key=prefix + "btn_note").disabled
        at.button(key=prefix + "btn_note").click().run()
        assert not at.exception
        assert _note_refusals(at) == [NOTE_SIGNED_REFUSAL]
        assert at.session_state[prefix + "note"] is note
        assert _row(at, key)["reviewer_note"] == note.record()
        assert _row(at, key)["notes_replaced"] == []

    def test_line9_a_new_result_has_no_note(self, page, monkeypatch):
        from tests.test_pipeline import _ask, _derive
        path, prefix, key, plain, _ = PAGES[page]
        # Two runs: the stand-in answers the second as it did the first
        at, _ = _live(path, plain * 2, monkeypatch)
        _add(at, prefix, NOTE, name="A. Reviewer")
        note = at.session_state[prefix + "note"]
        old_run = at.session_state[key]["run_id"]
        if page == "single":
            next(b for b in at.button if b.label == "Run another what-if").click().run()
            _ask(at, "Cut marketing spend by 20 percent")
        else:
            next(b for b in at.button if b.label == "Run another analysis").click().run()
            _derive(at, ["COGS margin"])
        assert not at.exception
        assert at.session_state[key]["run_id"] != old_run
        assert prefix + "note" not in at.session_state
        assert _note_section(at) == EMPTY_SECTION
        assert at.text_area(key=prefix + "note_text").value == ""
        assert at.text_input(key=prefix + "reviewer").value == "A. Reviewer"
        assert "reviewer_note" not in _row(at, key)
        (old,) = [r for r in at.session_state["audit_runs"] if r["run_id"] == old_run]
        assert old["reviewer_note"] == note.record()


# The command line's two PDFs, as their text reads at a fixed time from the
# stand-in runs below: the same SHA-256 as at the start head, 7b74df8 (the
# evidence script p4_cli_pdf_text.py builds both with the old and the new
# step6_explainer and finds them equal)
CLI_PDF_TEXT_SHA256 = [
    "3d6d904c4556f40ca6d02a31237b597bc695c1691f36f9ddb6cd0a67e2b88b36",
    "4924130e4a4d56f7edb36c3cc82a124bf45a370c41577d540e1777996692c6ef"]


def cli_pdf_texts(module, out, single, three):
    """The text of the command line's single what-if and three-case PDFs,
    built by module (src/step6_explainer.py, or its start-head copy) from
    a page's result dicts, at 22 December 2026 09:05 UTC, as SHA-256s."""
    from datetime import datetime as _datetime, timezone

    class _Fixed(_datetime):
        @classmethod
        def now(cls, tz=None):
            return _datetime(2026, 12, 22, 9, 5, tzinfo=timezone.utc)

    out.mkdir(parents=True, exist_ok=True)
    module.OUTPUT_DIR, module.AUDIT_LOG, module.datetime = out, out / "audit.jsonl", _Fixed
    paths = [
        module.write_pdf(single["request"], single["echo"], single["deltas"],
                         single["analysis"], single["held_constant"],
                         single["explanation"], single["assumption_rows"],
                         single["takeaways"]),
        module.write_three_case_pdf(three["spreads"], three["delta_rows"],
                                    three["explanation"], three["takeaways"],
                                    three["basis_text"])]
    return [hashlib.sha256(_pdf_text(path.read_bytes()).encode("utf-8")).hexdigest()
            for path in paths]


def stand_in_results(monkeypatch):
    """The result dicts of a stand-in single what-if and three-case run."""
    from tests.test_pipeline import SWI_PAGE, TC_PAGE, _ask, _derive, _live_page
    single = _live_page(SWI_PAGE, monkeypatch)
    _ask(single, "Cut marketing spend by 20 percent")
    three = _live_page(TC_PAGE, monkeypatch)
    _derive(three, ["COGS margin"])
    return single.session_state["result"], three.session_state["tc_result"]


class Test11TheCommandLinePdfs:
    """The command line has no note (section 8): its two PDF builders take
    none, and with Step 11 they print the same text as before."""

    def test_the_cli_builders_take_no_note(self):
        import inspect
        from src import step6_explainer
        for builder in (step6_explainer.write_pdf, step6_explainer.write_three_case_pdf):
            assert "note" not in inspect.signature(builder).parameters
        assert step6_explainer._note_section(None) == []

    def test_the_cli_pdfs_print_as_at_the_start_head(self, tmp_path, monkeypatch):
        from src import step6_explainer
        single, three = stand_in_results(monkeypatch)
        texts = cli_pdf_texts(step6_explainer, tmp_path / "out", single, three)
        assert texts == CLI_PDF_TEXT_SHA256


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step11.py").read_text(encoding="utf-8")
