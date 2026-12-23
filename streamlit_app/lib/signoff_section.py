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
#
# Step 11, the redraft: Redraft with this note, under a saved note, asks the
# model again for the explanation only, with the page's own prompts, the
# current text and the note (lib/redraft.py). The redraft waits for Use the
# redraft or Keep the current text; Sign off waits with it. The result keeps
# the first draft's fingerprint, so the note and the drafts stand when a
# redraft is used; what is shown, printed and signed is the current draft
# (shown). The page gives, when it runs the result, the prompts and the
# run's figures (keep_basis).
#
# Step 11c: what is shown adds the earlier-note flag when the note the text
# was redrafted with has been replaced, and the tokens of every redraft
# attempt, failures included, to the result's own.
# =============================================================================

import hashlib
import html
import json
import time

import streamlit as st

from src.signoff import (
    SCOPE_NOTE, STALE_CAPTION, WORD_HELP, WORD_LABEL, pdf_status_line, sign_off,
)
from src.review_note import (
    CHOOSE_FIRST, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_SIGNED_REFUSAL,
    add_note, diff_html,
)
from config import MODEL
from src import figures, lineage
from streamlit_app.lib import audit, redraft
from streamlit_app.lib.errors import model_failure_message
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from streamlit_app.lib.theme import status_chip_html

# What signing means, under the heading (the same on both pages)
SENTENCE = ("Signing says you have read the result against the figures above. "
            "The figures come from Python. The figure check flags numbers and "
            "direction words in the model's wording that the figures do not "
            "support; it never blocks, and signing acknowledges every flag "
            "listed below.")


# Under Redraft with this note, with no key in the sidebar (Step 11)
NO_KEY_FOR_REDRAFT = "Paste your API key in the sidebar to ask for a redraft."
DIFF_CAPTION = ("The changes from the current text: removed words are struck "
                "through, added words are underlined.")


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


def timed(call, *args, **kwargs):
    """The explanation's call and its seconds, to one decimal place, for
    the first draft's record (Step 11)."""
    started = time.monotonic()
    result = call(*args, **kwargs)
    return result, round(time.monotonic() - started, 1)


def keep_basis(prefix, run_id, *, system, user, run_figures, reply, seconds):
    """What a redraft of this run needs (Step 11), kept when the page runs
    it: the explanation's prompts, the run's own figures for the check, and
    the first call's model, tokens and seconds for the first draft."""
    st.session_state[prefix + "basis"] = {
        "run_id": run_id, "system": system, "user": user,
        "figures": run_figures, "model_served": reply.costed_model,
        "input_tokens": reply.input_tokens, "output_tokens": reply.output_tokens,
        "seconds": seconds}


def _basis(prefix, result):
    basis = st.session_state.get(prefix + "basis")
    return basis if basis and basis["run_id"] == result.get("run_id") else None


def standing_drafts(prefix, result):
    """The drafts of the result on screen: for a new result, one, the
    run's explanation. Run before the explanation is drawn."""
    ss, result_print = st.session_state, fingerprint(result)
    if ss.get(prefix + "drafts_for") != result_print:
        basis = _basis(prefix, result) or {}
        ss[prefix + "drafts"] = [redraft.first_draft(
            result.get("explanation") or "",
            figures.flag_records(result.get("figure_flags") or []),
            system=basis.get("system", ""), user=basis.get("user", ""),
            model_asked=MODEL,
            model_served=basis.get("model_served", result.get("model")),
            input_tokens=basis.get("input_tokens", 0),
            output_tokens=basis.get("output_tokens", 0),
            seconds=basis.get("seconds"))]
        ss[prefix + "drafts_for"] = result_print
    return ss[prefix + "drafts"]


def shown(prefix, result):
    """The result as shown, printed and signed: with the current draft's
    explanation and flags (the first draft's, until a redraft is used).
    Step 11c: the flags add the earlier-note flag when the note the text was
    redrafted with has been replaced, and the tokens are every call's, each
    redraft attempt's added to the run's, failures included."""
    drafts = standing_drafts(prefix, result)
    entry = redraft.current(drafts)
    now = dict(result, explanation=entry["text"],
               figure_flags=redraft.flags_shown(entry, note_for(prefix, result)))
    if result.get("tokens_in") is not None:
        more_in, more_out = redraft.redraft_tokens(drafts)
        now.update(tokens_in=result["tokens_in"] + more_in,
                   tokens_out=result["tokens_out"] + more_out)
    return now


def all_tokens(record):
    """(input, output) tokens of an audit row's run, every redraft attempt's
    added to its own, failures included (Step 11c); the row's own token
    fields stay the first calls'."""
    more_in, more_out = redraft.redraft_tokens(record.get("drafts") or [])
    return record["tokens_in"] + more_in, record["tokens_out"] + more_out


def _redraft(prefix, result, note, client):
    """One redraft of the current explanation with the note (Step 11), the
    explanation only, never retried: checked as the first was, the
    takeaways and the redraft against the run's own figures. Returns the
    failure code, or None."""
    drafts = standing_drafts(prefix, result)
    basis = _basis(prefix, result)
    parent = redraft.current(drafts)["text"]
    system, user, reply, seconds = redraft.ask(
        client, basis["system"], basis["user"], parent, note)
    if reply.ok:
        flags = figures.check(
            figures.explained_text(result.get("takeaways"), reply.text),
            basis["figures"])
        entry = redraft.redraft_entry(
            drafts, parent_text=parent, note=note, system=system, user=user,
            result=reply, seconds=seconds, text=reply.text,
            figure_check=figures.flag_records(flags))
    else:
        entry = redraft.redraft_entry(
            drafts, parent_text=parent, note=note, system=system, user=user,
            result=reply, seconds=seconds)
    drafts.append(entry)
    audit.keep_drafts(result.get("run_id"), redraft.records(drafts))
    return None if reply.ok else reply.code


def _press_redraft(prefix, result, stale, client):
    """Redraft with this note (on_click). It runs before the page is drawn,
    as Sign off does, so the boxes below it keep what was typed in them. The
    rule decides first: a press on a refused button is refused, and nothing
    is sent. Then one call, never retried."""
    ss = st.session_state
    drafts = standing_drafts(prefix, result)
    note = note_for(prefix, result)
    why = redraft.refusal(signed=_signed_for(prefix, result), note=note,
                          drafts=drafts, stale=stale)
    if why is None and redraft.waiting(drafts) is not None:
        why = CHOOSE_FIRST
    if why is None and client is None:
        why = NO_KEY_FOR_REDRAFT
    if why is not None:
        ss[prefix + "redraft_refused"] = why
        return
    with st.spinner("Asking the model for a redraft..."):
        ss[prefix + "redraft_failed"] = _redraft(prefix, result, note, client)


def _choose(prefix, result, n, use):
    """Use the redraft, or Keep the current text (on_click). The choice is
    never undone; a further redraft can be asked for, up to the limit."""
    drafts = standing_drafts(prefix, result)
    redraft.choose(drafts, n, use)
    audit.keep_drafts(result.get("run_id"), redraft.records(drafts))


def _render_waiting(prefix, result, cards):
    """The redraft waiting for the reviewer's choice, as Redraft N (its
    attempt): its text (cards, the page's own), its changes from the current
    text, its own box, and Use the redraft or Keep the current text. The
    box adds the earlier-note flag once the note the redraft was asked with
    is replaced (Step 11c)."""
    drafts = standing_drafts(prefix, result)
    entry = redraft.waiting(drafts)
    if entry is None:
        return
    st.markdown("#### Redraft {}".format(entry["n"] - 1))
    cards(entry["text"])
    st.caption(DIFF_CAPTION)
    st.markdown("<div class='sc-redraft-diff'>{}</div>".format(
        diff_html(redraft.current(drafts)["text"], entry["text"]).replace("$", "&#36;")),
        unsafe_allow_html=True)
    st.markdown(figure_box_html(redraft.flags_shown(entry, note_for(prefix, result))),
                unsafe_allow_html=True)
    use, keep = st.columns(2)
    use.button(redraft.USE, key=prefix + "use_redraft", type="primary",
               on_click=_choose, args=(prefix, result, entry["n"], True))
    keep.button(redraft.KEEP, key=prefix + "keep_text", on_click=_choose,
                args=(prefix, result, entry["n"], False))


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


def render_note(prefix, result, *, client=None, stale=False, cards=None):
    """The Reviewer's note section (Step 11), under the explanation and its
    box and before the Sign-off section: what a note is, the note that
    stands, then the box to write one, Add note, and Redraft with this note,
    with the redraft waiting for the reviewer's choice under it (cards draws
    its text as the page draws the explanation). The name is the Sign-off
    section's. Once the result is signed, the note is read only."""
    note = _standing_note(prefix, result)
    signed = _signed_for(prefix, result)
    refusal = st.session_state.pop(prefix + "note_refusal", None)
    failed = st.session_state.pop(prefix + "redraft_failed", None)
    refused = st.session_state.pop(prefix + "redraft_refused", None)
    drafts = standing_drafts(prefix, result)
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
    # The redraft (Step 11): offered while no redraft waits for a choice,
    # for a result this session ran
    offered = cards is not None and _basis(prefix, result) is not None
    if offered and redraft.waiting(drafts) is None:
        why = redraft.refusal(signed=signed, note=note, drafts=drafts, stale=stale)
        if why is None and client is None:
            why = NO_KEY_FOR_REDRAFT
        st.button(redraft.BUTTON, key=prefix + "btn_redraft", disabled=why is not None,
                  on_click=_press_redraft, args=(prefix, result, stale, client))
        if why is not None and why != NOTE_SIGNED_REFUSAL:
            st.caption(why)
    if signed:
        st.caption(NOTE_SIGNED_REFUSAL)
    for line in (refusal, refused):
        if line:
            st.warning(line)
    if failed:
        st.warning(model_failure_message(failed))
    if offered:
        _render_waiting(prefix, result, cards)


def _sign_off(prefix, result, outstanding):
    """The Sign off button (on_click). The rule decides; the page keeps the
    sign-off, the result it was signed for, and its audit row, with the note
    that stands, or none, the drafts and the draft signed (Step 11). A
    redraft waiting for the reviewer's choice is chosen first."""
    _keep_name(prefix)
    drafts = standing_drafts(prefix, result)
    if redraft.waiting(drafts) is not None:
        st.session_state[prefix + "signoff_refusal"] = CHOOSE_FIRST
        return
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
        _links(shown(prefix, result), note),
        reviewer_note=None if note is None else note.record(),
        drafts=redraft.records(drafts), signed_draft=redraft.current(drafts)["n"]))


def _download(build_pdf, signed, file_name, unavailable, key, note=None,
              earlier=None):
    """The report download: the DRAFT PDF, or the FINAL PDF once signed. The
    PDF carries the status line, the note that stands and the drafts not
    signed (Step 11); if it cannot be built, the page's own plain line shows
    instead and the rest of the page still works."""
    try:
        pdf = build_pdf(pdf_status_line(signed), note, earlier)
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
    FINAL and read only. build_pdf(status_line, note, earlier) returns the
    report's bytes, of the current draft (shown). stale: the inputs on
    screen no longer match the result, so Sign off waits for a new run; so
    it does while a redraft waits for the reviewer's choice."""
    signed = current_signoff(prefix, result)
    refusal = st.session_state.pop(prefix + "signoff_refusal", None)
    key = prefix + "dl_pdf"
    note = note_for(prefix, result)
    drafts = standing_drafts(prefix, result)
    waiting = redraft.waiting(drafts) is not None
    earlier = redraft.earlier(drafts, redraft.current(drafts)["n"])
    now = shown(prefix, result)

    st.markdown("#### Sign-off")
    st.markdown(SENTENCE)

    if signed is not None:
        st.markdown("{}&nbsp; {}".format(
            status_chip_html(audit.FINAL), html.escape(signed.line)),
            unsafe_allow_html=True)
        if refusal:
            st.warning(refusal)
        _download(build_pdf, signed, file_name, unavailable, key, note, earlier)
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
    st.markdown(figure_box_html(now.get("figure_flags") or []),
                unsafe_allow_html=True)
    if prefix + "reviewer" not in st.session_state and \
            prefix + "reviewer_kept" in st.session_state:
        st.session_state[prefix + "reviewer"] = st.session_state[prefix + "reviewer_kept"]
    st.text_input("Reviewer name", key=prefix + "reviewer",
                  on_change=_keep_name, args=(prefix,))
    st.text_input(WORD_LABEL, key=prefix + "sign", help=WORD_HELP)
    st.button("Sign off", key=prefix + "btn_signoff", type="primary",
              on_click=_sign_off, args=(prefix, result, outstanding),
              disabled=stale or waiting)
    if stale:
        st.caption(STALE_CAPTION)
    if waiting:
        st.caption(CHOOSE_FIRST)
    st.caption(SCOPE_NOTE)
    if refusal:
        st.warning(refusal)
    _download(build_pdf, None, file_name, unavailable, key, note, earlier)
