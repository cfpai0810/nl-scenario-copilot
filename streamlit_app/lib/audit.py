# =============================================================================
# lib/audit.py - per-session audit trail (foundation component)
# =============================================================================
# On the web the audit log is PER SESSION and resets - no server-side disk
# writes, no shared JSONL file that two users could corrupt (the CLI's
# _update_audit_field rewrites a shared file, which is unsafe for multi-user).
# This keeps the demo GDPR-clean and honest: it is labelled "this session's
# audit". The PERSISTENT audit log remains a feature of the downloaded
# local version.
#
# A web record is smaller than the CLI's (write_audit): the request, the
# interpretation, a status, the deltas, what was held constant and the
# tokens, with no parsed values. Since Step 9 a finished run's record also
# keeps the model that served it and the effort, the input files with their
# SHA-256 (input_files, the same hashes as the CLI's), and the figure
# check's flags on the explanation (figure_check, with checks_sha256). A
# finished run is a DRAFT until a named reviewer signs it off in the page's
# Sign-off section (the rule is src/signoff.py); its row then becomes FINAL
# and carries the sign-off: who, when, the warnings shown at sign-off, every
# figure-check flag acknowledged (acknowledged_flags), the input files and
# the SHA-256 of the explanation signed (signed_text_sha256). The CLI's own
# sign-off is review.py.
# =============================================================================

import streamlit as st
from datetime import datetime, timezone

# The status of a finished web run: DRAFT, then FINAL once a named reviewer
# signs it off (both from the shared rule). A request that did not run is
# "refused" or "caution". The web never records "approved" or "locked": those
# belong to the production lifecycle (approve, lock, re-issue), which this
# demo does not run.
from src.signoff import DRAFT, FINAL, SignOff


def _ensure_store():
    if "audit_runs" not in st.session_state:
        st.session_state["audit_runs"] = []


def record_run(raw_request, interpretation, status,
               revenue_delta=None, ebit_delta=None, held_constant=None,
               analysis_type=None, extra=None,
               tokens_in=None, tokens_out=None, cost_estimate=None,
               model=None, figure_flags=None, input_files=None):
    """Append one run to this session's audit trail. status is DRAFT for a
    finished run, or refused or caution for a request that did not run.
    Step 9: model is the model that served the run; a finished run passes
    its figure check's flags (figure_flags) and its input_files."""
    _ensure_store()
    run = {
        "run_id":        datetime.now(timezone.utc).isoformat(),
        "raw_request":   raw_request,
        "interpretation": interpretation,
        "status":        status,
        "analysis_type": analysis_type,
        "revenue_delta": revenue_delta,
        "ebit_delta":    ebit_delta,
        "held_constant": held_constant or [],
        "tokens_in":     tokens_in,
        "tokens_out":    tokens_out,
        "cost_estimate": cost_estimate,
    }
    if model is not None:
        from config import EFFORT
        run.update({"model": model, "effort": EFFORT})
    if input_files is not None:
        run["input_files"] = dict(input_files)
    if figure_flags is not None:
        from src import figures
        run.update(figures.figure_check_record(figure_flags))
    if extra:
        run.update(extra)
    st.session_state["audit_runs"].append(run)
    return run


def sign_run(run_id, signed, acknowledged, links=None):
    """Record a sign-off on the finished run it was made for: the row's status
    becomes FINAL and it gains signed.record(acknowledged), the name, the time
    and the warnings shown at sign-off, and the links (Step 9:
    src/lineage.py's signoff_links, the flags acknowledged, the input files
    and the signed text's SHA-256). Returns the row, or None when the run is
    not in this session's list."""
    _ensure_store()
    for run in reversed(st.session_state["audit_runs"]):
        if run["run_id"] == run_id:
            run.update(signed.record(acknowledged))
            run.update(links or {})
            # Step 11: the row keeps the notes replaced before sign-off
            run.setdefault("notes_replaced", [])
            return run
    return None


def keep_note(run_id, note_record, replaced_record=None):
    """Put the reviewer's note on the run it was written for (Step 11).
    note_record is Note.record() from src/review_note.py, kept as
    reviewer_note; replaced_record, when given, is the note it replaced,
    kept in notes_replaced. Returns the row, or None when the run is not in
    this session's list."""
    _ensure_store()
    for run in reversed(st.session_state["audit_runs"]):
        if run["run_id"] == run_id:
            kept = run.setdefault("notes_replaced", [])
            if replaced_record is not None:
                kept.append(replaced_record)
            run["reviewer_note"] = note_record
            return run
    return None


def keep_drafts(run_id, drafts):
    """Put the drafts of a run's explanation on its row (Step 11): every
    draft, the first included, in order, as lib/redraft.py's records keep
    them. Returns the row, or None when the run is not in this session's
    list."""
    _ensure_store()
    for run in reversed(st.session_state["audit_runs"]):
        if run["run_id"] == run_id:
            run["drafts"] = drafts
            return run
    return None


def signed_line(run):
    """The sign-off line of a FINAL row, as the Sign-off section shows it, or
    None for a row that is not signed off."""
    if run.get("status") != FINAL:
        return None
    return SignOff(run["signed_off_by"],
                   datetime.fromisoformat(run["signed_off_at"])).line


def get_runs():
    """Return this session's runs, most recent first."""
    _ensure_store()
    return list(reversed(st.session_state["audit_runs"]))


def clear_runs():
    st.session_state["audit_runs"] = []
