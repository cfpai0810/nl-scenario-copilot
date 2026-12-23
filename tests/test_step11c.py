"""Step 11c on Project 4: the fix round after the reviewer's verdict on Step
11 (records/step11/VERDICT_STEP11_23DEC.md, section 3), finding by finding,
on both tool pages.

S11-3: the earlier-note flag, for a used and for a waiting redraft once its
note is replaced, on the page, in what signing acknowledges and in the web
PDF; never for a first draft, a redraft whose note stands, or a note put
back word for word. S11-6: the cost line under the explanation and in the
session audit list adds every redraft attempt's tokens, failures included
(the PDFs print no tokens). S11-7: a tab in a note becomes one space.

The flag's words are written out here, not imported, so that each test
stands alone on a head without them. No test reaches the network or needs a
key: a fake client plays the model.
"""

import pytest

from src.checks import Flag
from streamlit_app.lib import redraft
from streamlit_app.lib.cost import format_cost
from streamlit_app.lib.figure_box import figure_box_html
from tests import step9_fakes as fakes
from tests.test_pipeline import _pdf_text, downloads  # noqa: F401
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    APP_DIR, PARSE, ROOT, TEXT, TEXT3, _live, _stand_in_key_accepted,
)
from tests.test_step11 import (
    NOTE, PAGE_IDS, PAGES, REDRAFTS, _add, _captions, _drafts, _keep, _markdown,
    _redraft, _row, _sign, _squeezed, _unattributed, _use, _with,
)

EARLIER_NOTE_FLAG = ("The text was redrafted with an earlier note, since replaced. The "
                     "note shown is not the one it used.")
FLAG_RECORD = {"kind": "earlier_note", "text": "", "figure": None,
               "reason": EARLIER_NOTE_FLAG}
OTHER = "Disregard: the paid-search pause is not agreed yet."


def _boxes(at):
    """Every "Figures and words to check" box on the live tab, in order."""
    return [v for v in _markdown(at) if "sc-figure-check" in v]


def _flagged(at):
    """How many of those boxes carry the earlier-note flag."""
    return sum(EARLIER_NOTE_FLAG in box for box in _boxes(at))


def _in_pdf(pdf):
    return _squeezed(pdf).count(_squeezed(EARLIER_NOTE_FLAG))


def _waiting_box(at, prefix):
    """The box of the redraft waiting: the first after its heading."""
    values = _markdown(at)
    start = values.index("#### Redraft {}".format(
        redraft.waiting(_drafts(at, prefix))["n"] - 1))
    return next(v for v in values[start:] if "sc-figure-check" in v)


@pytest.mark.parametrize("page", PAGE_IDS)
class Test11cS3TheEarlierNoteFlag:
    def test_a_used_redraft_whose_note_is_replaced(self, page, monkeypatch, downloads):
        at, prefix, key, _ = _with(page, monkeypatch, REDRAFTS[page])
        _add(at, prefix, NOTE, name="A. Reviewer")
        _redraft(at, prefix)
        _use(at, prefix)
        assert _flagged(at) == 0
        _add(at, prefix, OTHER)
        # The box under the explanation and the Sign-off section's box
        assert _flagged(at) == 2 == len(_boxes(at))
        assert _in_pdf(_pdf_text(downloads(at, "Download the DRAFT PDF"))) == 1
        _sign(at, prefix)
        row = _row(at, key)
        assert row["acknowledged_flags"][-1] == FLAG_RECORD
        assert row["acknowledged_flags"].count(FLAG_RECORD) == 1
        assert _in_pdf(_pdf_text(downloads(at, "Download the FINAL PDF"))) == 1

    def test_a_waiting_redraft_whose_note_is_replaced(self, page, monkeypatch):
        at, prefix, key, _ = _with(page, monkeypatch, REDRAFTS[page])
        _add(at, prefix, NOTE, name="A. Reviewer")
        _redraft(at, prefix)
        assert EARLIER_NOTE_FLAG not in _waiting_box(at, prefix)
        _add(at, prefix, OTHER)
        assert _waiting_box(at, prefix) == figure_box_html(
            redraft.flags_of(redraft.waiting(_drafts(at, prefix)))
            + [Flag("earlier_note", "", None, EARLIER_NOTE_FLAG)])
        # The current text is still the first draft: its boxes have no flag
        assert _flagged(at) == 1
        _use(at, prefix)
        assert _flagged(at) == 2
        _sign(at, prefix)
        assert _row(at, key)["acknowledged_flags"][-1] == FLAG_RECORD

    def test_not_while_its_note_stands_nor_once_it_is_put_back(self, page, monkeypatch,
                                                              downloads):
        at, prefix, key, _ = _with(page, monkeypatch, REDRAFTS[page])
        _add(at, prefix, NOTE, name="A. Reviewer")
        _redraft(at, prefix)
        _use(at, prefix)
        _add(at, prefix, OTHER)
        assert _flagged(at) == 2
        # The same words again, by another reviewer: the note it used stands
        _add(at, prefix, "  " + NOTE + "\n", name="B. Reviewer")
        assert _flagged(at) == 0
        assert _in_pdf(_pdf_text(downloads(at, "Download the DRAFT PDF"))) == 0
        _sign(at, prefix)
        assert FLAG_RECORD not in _row(at, key)["acknowledged_flags"]
        assert len(_row(at, key)["notes_replaced"]) == 2

    def test_line6_with_a_first_draft_a_note_changes_nothing_in_the_box(self, page,
                                                                      monkeypatch):
        at, prefix, key, _ = _with(page, monkeypatch)
        before = _boxes(at)
        _add(at, prefix, NOTE, name="A. Reviewer")
        assert _boxes(at) == before
        _add(at, prefix, OTHER)
        assert _boxes(at) == before and _flagged(at) == 0


@pytest.mark.parametrize("page", PAGE_IDS)
class Test11cS6TheCostLine:
    """The page's own calls (the single what-if parses, then explains), then
    three redrafts, each with its own counts: one used, one kept and one cut
    off (a failure the model was paid for)."""
    REDRAFT_CALLS = [(1100, 300), (1200, 400), (1300, 500)]

    def _calls(self, page, monkeypatch):
        first = {"single": [(PARSE, 500, 100), (TEXT, 1000, 200)],
                 "three-case": [(TEXT3, 1000, 200)]}[page]
        texts = [REDRAFTS[page], _unattributed(page), None]
        replies = [fakes.reply([fakes.text_block(text)], input_tokens=tin,
                               output_tokens=tout) for text, tin, tout in first]
        replies += [fakes.reply([fakes.text_block(text)] if text else [fakes.thinking_block()],
                                stop_reason="end_turn" if text else "max_tokens",
                                input_tokens=tin, output_tokens=tout)
                    for text, (tin, tout) in zip(texts, self.REDRAFT_CALLS)]
        path, prefix, key, _, _ = PAGES[page]
        at, client = _live(path, replies, monkeypatch)
        _add(at, prefix, NOTE, name="A. Reviewer")
        _redraft(at, prefix)
        _use(at, prefix)
        _redraft(at, prefix)
        _keep(at, prefix)
        _redraft(at, prefix)
        assert [d["outcome"] for d in _drafts(at, prefix)] == [
            "a reply", "a reply", "a reply", "reply_cut_off"]
        assert len(client.requests) == len(first) + 3
        own = (sum(tin for _, tin, _ in first), sum(tout for _, _, tout in first))
        return at, prefix, key, own

    def test_every_call_is_counted_in_each_place(self, page, monkeypatch):
        at, prefix, key, own = self._calls(page, monkeypatch)
        all_in = own[0] + 1100 + 1200 + 1300
        all_out = own[1] + 300 + 400 + 500
        line = format_cost(all_in, all_out, model=fakes.SERVED)
        # Under the explanation, and in the session audit list below the tabs
        assert _captions(at).count(line) == 1
        assert [c.value for c in at.caption].count(line) == 2
        assert format_cost(*own, model=fakes.SERVED) not in [c.value for c in at.caption]
        _sign(at, prefix)
        assert [c.value for c in at.caption].count(line) == 2
        # The row's own token fields stay the page's own calls': drafts holds
        # the rest
        row = _row(at, key)
        assert (row["tokens_in"], row["tokens_out"]) == own
        assert [(d["input_tokens"], d["output_tokens"])
                for d in row["drafts"][1:]] == self.REDRAFT_CALLS

    def test_a_result_with_no_redraft_reads_as_now(self, page, monkeypatch):
        at, prefix, key, _ = _with(page, monkeypatch)
        _add(at, prefix, NOTE, name="A. Reviewer")
        row = _row(at, key)
        line = format_cost(row["tokens_in"], row["tokens_out"], model=fakes.SERVED)
        assert [c.value for c in at.caption].count(line) == 2


@pytest.mark.parametrize("page", PAGE_IDS)
class Test11cS7ATab:
    def test_a_tab_pasted_into_the_note_is_one_space(self, page, monkeypatch):
        at, prefix, key, _ = _with(page, monkeypatch)
        _add(at, prefix, "Q3\tbudget\t120 is the figure.", name="A. Reviewer")
        assert at.session_state[prefix + "note"].text == "Q3 budget 120 is the figure."


class Test11cDocs:
    def test_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for words in ("Step 11c", '"' + EARLIER_NOTE_FLAG + '"',
                      "put back word for word", "count every call made for the result",
                      "a failed one included", "A tab in a note becomes one space"):
            assert words in readme, words

    def test_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP_DIR / "views" / "how_its_built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for words in ("redrafted with an earlier note", "put back word for word",
                      "The cost line counts every call made for the result"):
            assert words in text, words
