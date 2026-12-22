# =============================================================================
# lib/signoff_section.py: the Sign-off section of both tool pages
# =============================================================================
# After Project 6. The rule, its messages and the signed lines live in
# src/signoff.py; this module only draws the section, the same way on the
# Single what-if and the Three-case page, each under its own key prefix
# (swi_ and tc_), so the two pages never share a sign-off.
#
# A sign-off belongs to the one result it was made for. The page keeps that
# result's fingerprint (everything its PDF prints, and the audit run id), so
# a new run is a new DRAFT: the name stays filled in and SIGN is typed again.
# Sign off is an on_click callback, as in Project 6, so it runs before the
# boxes are drawn.
#
# Step 11: the Reviewer's note section (render_note), under the explanation
# and its box, on both pages. The rule lives in src/review_note.py. The note
# belongs to the result it was written for, as a sign-off does, is written
# under the Sign-off section's name, and is part of what is signed: in the
# PDF and in the run's audit row. It never clears a warning or a flag, and
# it is read only once the result is signed.
# =============================================================================

import hashlib
import html
import json

import streamlit as st

from src.signoff import (
    SCOPE_NOTE, STALE_CAPTION, WORD_HELP, WORD_LABEL, pdf_status_line, sign_off,
)
from src.review_note import (
    NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_SIGNED_REFUSAL, add_note,
)
from src import figures, lineage
from streamlit_app.lib import audit
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from streamlit_app.lib.theme import status_chip_html

# What signing means, under the heading (the same on both pages)
SENTENCE = ("Signing says you have read the result against the figures above. "
            "The figures come from Python. The figure check flags numbers and "
            "direction words in the model's wording that the figures do not "
            "support; it never blocks, and signing acknowledges every flag "
            "listed below.")


def fingerprint(result):
    """The result as one hash: every field its PDF prints (the request or
    the cases, the interpretation, the figures, the model's wording) and its
    audit run id, so a new run is a new result even when it repeats the
    figures and the wording."""
    text = json.dumps(result, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def current_signoff(prefix, result):
    """The sign-off that stands for this result, or None. One made for
    another result no longer applies: it is dropped, the reviewer's name
    stays filled in and the SIGN box is cleared."""
    signed = st.session_state.get(prefix + "signed_off")
    if signed is not None and \
            st.session_state.get(prefix + "signed_for") != fingerprint(result):
        del st.session_state[prefix + "signed_off"]
        del st.session_state[prefix + "signed_for"]
        st.session_state[prefix + "reviewer_kept"] = signed.name
        st.session_state[prefix + "reviewer"] = signed.name
        st.session_state[prefix + "sign"] = ""
        signed = None
    return signed


def _keep_name(prefix):
    """Keep the name as typed under a key of its own: the box's own state is
    dropped while the page shows no result, between one run and the next."""
    st.session_state[prefix + "reviewer_kept"] = st.session_state.get(
        prefix + "reviewer", "")


def _links(result, note=None):
    """What the sign-off record links (Steps 9 and 11): the figure check's
    flags on the explanation, the run's input files, the explanation's
    SHA-256, and the SHA-256 of the note that stands, or None."""
    return lineage.signoff_links(
        flags=figures.flag_records(result.get("figure_flags") or []),
        input_files_used=result.get("input_files") or {},
        signed_text=result.get("explanation") or "",
        note_text=None if note is None else note.text)


def note_for(prefix, result):
    """The note that stands for this result, or None, read only (Step 11)."""
    if st.session_state.get(prefix + "note_for") != fingerprint(result):
        return None
    return st.session_state.get(prefix + "note")


def _standing_note(prefix, result):
    """The note that stands for this result, or None. One written for
    another result stays on its own run's audit row: a new result is a new
    DRAFT with no note. The note box is cleared whenever the result it was
    written for changes. Run before the note box is drawn."""
    ss, result_print = st.session_state, fingerprint(result)
    if prefix + "note" in ss and ss.get(prefix + "note_for") != result_print:
        del ss[prefix + "note"]
        del ss[prefix + "note_for"]
    if ss.get(prefix + "note_text_for") != result_print:
        ss[prefix + "note_text"] = ""
        ss[prefix + "note_text_for"] = result_print
    return ss.get(prefix + "note")


def _signed_for(prefix, result):
    return (prefix + "signed_off" in st.session_state
            and st.session_state.get(prefix + "signed_for") == fingerprint(result))


def _add_note(prefix, result):
    """The Add note button (on_click). The rule in src/review_note.py decides;
    the page keeps the note, the result it was written for, and puts it on
    the run's audit row. A note added again replaces the one before, which
    the row keeps in notes_replaced. The warnings, the box and what signing
    acknowledges do not change."""
    ss = st.session_state
    _keep_name(prefix)
    note, refusal = add_note(ss.get(prefix + "reviewer"), ss.get(prefix + "note_text"),
                             already_signed=_signed_for(prefix, result))
    if refusal:
        ss[prefix + "note_refusal"] = refusal
        return
    replaced = note_for(prefix, result)
    ss[prefix + "note"] = note
    ss[prefix + "note_for"] = fingerprint(result)
    audit.keep_note(result.get("run_id"), note.record(),
                    None if replaced is None else replaced.record())


def render_note(prefix, result):
    """The Reviewer's note section (Step 11), under the explanation and its
    box and before the Sign-off section: what a note is, the note that
    stands, then the box to write one and Add note. The name is the Sign-off
    section's. Once the result is signed, the note is read only."""
    note = _standing_note(prefix, result)
    signed = _signed_for(prefix, result)
    refusal = st.session_state.pop(prefix + "note_refusal", None)
    st.markdown("#### " + NOTE_HEADING)
    st.markdown(NOTE_MEANS)
    if note is not None:
        st.markdown(note_html(note), unsafe_allow_html=True)
    if not signed:
        st.text_area("Note", key=prefix + "note_text", max_chars=NOTE_LIMIT,
                     help="Added under the reviewer name in the Sign-off section "
                          "below. Adding a note again replaces it.")
    st.button("Add note", key=prefix + "btn_note", on_click=_add_note,
              args=(prefix, result), disabled=signed)
    if signed:
        st.caption(NOTE_SIGNED_REFUSAL)
    if refusal:
        st.warning(refusal)


def _sign_off(prefix, result, outstanding):
    """The Sign off button (on_click). The rule decides; the page keeps the
    sign-off, the result it was signed for, and its audit row, with the note
    that stands, or none (Step 11)."""
    _keep_name(prefix)
    signed, refusal = sign_off(
        st.session_state.get(prefix + "reviewer"),
        st.session_state.get(prefix + "sign"),
        already_signed=prefix + "signed_off" in st.session_state)
    if refusal:
        st.session_state[prefix + "signoff_refusal"] = refusal
        return
    st.session_state[prefix + "signed_off"] = signed
    st.session_state[prefix + "signed_for"] = fingerprint(result)
    note = note_for(prefix, result)
    audit.sign_run(result.get("run_id"), signed, outstanding, dict(
        _links(result, note), reviewer_note=None if note is None else note.record()))


def _download(build_pdf, signed, file_name, unavailable, key, note=None):
    """The report download: the DRAFT PDF, or the FINAL PDF once signed. The
    PDF carries the status line and the note that stands (Step 11); if it
    cannot be built, the page's own plain line shows instead and the rest of
    the page still works."""
    try:
        pdf = build_pdf(pdf_status_line(signed), note)
    except Exception:
        st.caption(unavailable)
        return
    label = "Download the FINAL PDF" if signed is not None else "Download the DRAFT PDF"
    st.download_button(label, data=pdf, file_name=file_name,
                       mime="application/pdf", key=key)


def render_signoff(prefix, result, outstanding, build_pdf, *, file_name,
                   unavailable, stale=False):
    """The Sign-off section, after the result and before the session audit:
    DRAFT with the outstanding warnings, the two boxes and the button, or
    FINAL and read only. build_pdf(status_line, note) returns the report's
    bytes. stale: the inputs on screen no longer match the result, so Sign
    off waits for a new run."""
    signed = current_signoff(prefix, result)
    refusal = st.session_state.pop(prefix + "signoff_refusal", None)
    key = prefix + "dl_pdf"
    note = note_for(prefix, result)

    st.markdown("#### Sign-off")
    st.markdown(SENTENCE)

    if signed is not None:
        st.markdown("{}&nbsp; {}".format(
            status_chip_html(audit.FINAL), html.escape(signed.line)),
            unsafe_allow_html=True)
        if refusal:
            st.warning(refusal)
        _download(build_pdf, signed, file_name, unavailable, key, note)
        st.caption(SCOPE_NOTE)
        return

    st.markdown(status_chip_html(audit.DRAFT), unsafe_allow_html=True)
    if outstanding:
        st.markdown("Outstanding before you sign:")
        st.markdown("\n".join("{}. {}".format(i, line) for i, line
                              in enumerate(outstanding, start=1)))
    else:
        st.markdown("Nothing is outstanding.")
    # The figure check's flags, each acknowledged by signing (Step 9b)
    st.markdown(figure_box_html(result.get("figure_flags") or []),
                unsafe_allow_html=True)
    if prefix + "reviewer" not in st.session_state and \
            prefix + "reviewer_kept" in st.session_state:
        st.session_state[prefix + "reviewer"] = st.session_state[prefix + "reviewer_kept"]
    st.text_input("Reviewer name", key=prefix + "reviewer",
                  on_change=_keep_name, args=(prefix,))
    st.text_input(WORD_LABEL, key=prefix + "sign", help=WORD_HELP)
    st.button("Sign off", key=prefix + "btn_signoff", type="primary",
              on_click=_sign_off, args=(prefix, result, outstanding),
              disabled=stale)
    if stale:
        st.caption(STALE_CAPTION)
    st.caption(SCOPE_NOTE)
    if refusal:
        st.warning(refusal)
    _download(build_pdf, None, file_name, unavailable, key, note)
