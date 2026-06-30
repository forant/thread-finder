"""Thread Finder — local review UI (Streamlit).

Run with:  streamlit run app.py

A lightweight review *queue*: find, review, mark, and track opportunities.
Generic across projects and sources — it only reads/writes the review store.

Discovery only. There are no post/comment/DM actions anywhere in this UI.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.core.models import community_label
from src.core.project import list_projects, load_project
from src.core.store import ACTIONS_TAKEN, DECISIONS, DEFAULT_DB_PATH, ReviewStore

st.set_page_config(page_title="Thread Finder", page_icon="🔭", layout="wide")

STATUS_OPTIONS = ["new", "seen", "reviewed", "acted", "dismissed"]
STATUS_EMOJI = {"new": "🆕", "seen": "👁", "reviewed": "✔", "acted": "🚀", "dismissed": "🗑"}
DECISION_LABEL = {"useful": "👍 useful", "not_useful": "👎 not useful", "maybe": "🤔 maybe"}


def _render_outcomes(store: ReviewStore, project_id: str) -> None:
    summary = store.feedback_summary(project_id)
    reviewed = sum(r.get("reviewed", 0) or 0 for r in summary["by_subreddit"])
    with st.expander(f"📊 Outcomes so far ({reviewed} reviewed with decisions)",
                     expanded=False):
        if not reviewed:
            st.caption("No decision feedback yet. Record some below to build signal.")
            return
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Past outcomes by subreddit**")
            st.dataframe(_outcome_table(summary["by_subreddit"]), hide_index=True,
                         use_container_width=True)
        with c2:
            st.markdown("**Past outcomes by topic**")
            st.dataframe(_outcome_table(summary["by_intent"]), hide_index=True,
                         use_container_width=True)


def _outcome_table(rows: list) -> list:
    return [
        {"key": r["key"], "reviewed": r["reviewed"], "👍": r["useful"],
         "👎": r["not_useful"], "🤔": r["maybe"], "💬 replied": r["replied"]}
        for r in rows if (r.get("reviewed") or 0) > 0
    ] or [{"key": "—", "reviewed": 0, "👍": 0, "👎": 0, "🤔": 0, "💬 replied": 0}]


@st.cache_resource
def get_store() -> ReviewStore:
    # One connection for the session. check_same_thread handled by Streamlit's
    # single-threaded script model; we reopen on each rerun via cache_resource.
    return ReviewStore(DEFAULT_DB_PATH)


def main() -> None:
    store = get_store()
    projects = list_projects()
    if not projects:
        st.error("No projects configured under config/projects/.")
        return

    st.title("🔭 Thread Finder — review queue")
    st.caption("Discovery only. Review and participate manually — this tool never posts.")

    # --- sidebar filters ---
    with st.sidebar:
        st.header("Filters")
        project_id = st.selectbox("Project", projects, index=0)
        project = load_project(project_id)

        source_opts = ["all"] + store.sources(project_id)
        source = st.selectbox("Source", source_opts, index=0)

        statuses = st.multiselect("Status", STATUS_OPTIONS, default=["new", "seen"])
        min_score = st.slider("Min score", -5.0, 8.0, 0.0, 0.5)
        search = st.text_input("Search (title / intent)")
        decision = st.selectbox("Decision", ["any"] + DECISIONS)
        action = st.selectbox("Action taken", ["any"] + ACTIONS_TAKEN)
        sort = st.selectbox(
            "Sort by",
            ["score", "freshness", "last_seen", "highest"],
            format_func=lambda s: {"score": "Score", "freshness": "Freshness (first seen)",
                                   "last_seen": "Last seen", "highest": "Highest score"}[s],
        )

        counts = store.counts_by_status(project_id)
        st.divider()
        st.caption("Counts by status")
        st.write({k: counts.get(k, 0) for k in STATUS_OPTIONS})

    _render_outcomes(store, project_id)

    rows = store.list(
        project_id,
        statuses=statuses or None,
        source=source,
        min_score=min_score,
        search=search or None,
        decision=None if decision == "any" else decision,
        action_taken=None if action == "any" else action,
        sort=sort,
    )

    st.subheader(f"{len(rows)} opportunities")
    if not rows:
        st.info("Nothing matches these filters. Run a scan: "
                "`python -m src.cli scan reddit --project %s`" % project_id)
        return

    for row in rows:
        _render_card(store, project, row)


def _render_card(store: ReviewStore, project, row) -> None:
    payload = json.loads(row["payload"]) if row["payload"] else {}
    oid = row["opportunity_id"]
    emoji = STATUS_EMOJI.get(row["status"], "")
    sub = payload.get("source_context", "")

    with st.container(border=True):
        top, side = st.columns([4, 1])
        with top:
            st.markdown(f"#### {emoji} {row['title']}")
            meta = f"**{community_label(row['source'], sub)}**"
            meta += f" · score **{row['last_score']:g}**"
            if payload.get("relevance_score"):
                meta += f" · relevance {payload['relevance_score']}/5"
            meta += f" · topic `{row['detected_intent']}`"
            st.markdown(meta)
            if row["resurfaced_reason"]:
                st.warning(f"♻️ Resurfaced: {row['resurfaced_reason']}")
        with side:
            st.markdown(f"`{row['status']}`")
            if row["url"]:
                st.link_button("Open ↗", row["url"], use_container_width=True)

        st.markdown(f"**Suggestion:** {payload.get('recommended_action', '—')}")
        if payload.get("comment_angle"):
            st.markdown(f"💬 **Reply angle:** {payload['comment_angle']}")
        if payload.get("reason"):
            st.markdown(f"**Why:** {payload['reason']}")
        if payload.get("risk_notes"):
            st.markdown(f"⚠️ **Risk notes:** {payload['risk_notes']}")

        breakdown = payload.get("score_breakdown") or []
        if breakdown:
            with st.expander("Score breakdown"):
                for b in breakdown:
                    sign = "＋" if b["delta"] > 0 else "－"
                    st.write(f"{sign} {abs(b['delta'])}  {b['label']}")

        # --- review actions ---
        notes = st.text_area("Notes", value=row["notes"] or "", key=f"notes_{oid}",
                             height=70)
        b = st.columns(5)
        if b[0].button("✔ Reviewed", key=f"rev_{oid}", use_container_width=True):
            store.set_status(oid, "reviewed")
            st.rerun()
        if b[1].button("🚀 Acted", key=f"act_{oid}", use_container_width=True):
            store.set_status(oid, "acted", outcome=notes or None)
            st.rerun()
        if b[2].button("🗑 Dismiss", key=f"dis_{oid}", use_container_width=True):
            store.set_status(oid, "dismissed")
            st.rerun()
        if b[3].button("💾 Save notes", key=f"sav_{oid}", use_container_width=True):
            store.add_note(oid, notes)
            st.toast("Notes saved")
            st.rerun()
        if b[4].button("↺ Reset", key=f"res_{oid}", use_container_width=True):
            store.reset(oid)
            st.rerun()

        _render_feedback(store, project, row)


def _render_feedback(store: ReviewStore, project, row) -> None:
    """Per-card structured decision feedback. Capture only — no learning."""
    oid = row["opportunity_id"]
    recorded = row["decision"] or row["action_taken"]
    title = "🧭 Decision feedback"
    if recorded:
        title += f"  ·  {DECISION_LABEL.get(row['decision'], row['decision'] or '')}"
        if row["action_taken"]:
            title += f"  ·  {row['action_taken']}"

    with st.expander(title, expanded=False):
        f = st.columns(2)
        decision = f[0].radio(
            "Was this useful?", ["—", *DECISIONS], horizontal=True,
            index=(["—", *DECISIONS].index(row["decision"]) if row["decision"] else 0),
            format_func=lambda d: DECISION_LABEL.get(d, d), key=f"dec_{oid}",
        )
        action = f[1].selectbox(
            "Action taken", ["—", *ACTIONS_TAKEN],
            index=(["—", *ACTIONS_TAKEN].index(row["action_taken"]) if row["action_taken"] else 0),
            key=f"act_taken_{oid}",
        )
        comment_url = st.text_input("Reply URL (if you replied)", value=row["comment_url"] or "",
                                    key=f"cu_{oid}")
        reason_nu = ""
        if decision == "not_useful":
            reason_nu = st.text_input("Why not useful?", value=row["reason_not_useful"] or "",
                                      key=f"rnu_{oid}")
        if st.button("💾 Save feedback", key=f"fb_{oid}"):
            store.set_feedback(
                oid,
                decision=None if decision == "—" else decision,
                action_taken=None if action == "—" else action,
                comment_url=comment_url or None,
                reason_not_useful=reason_nu or None,
            )
            st.toast("Feedback saved")
            st.rerun()


if __name__ == "__main__":
    main()
