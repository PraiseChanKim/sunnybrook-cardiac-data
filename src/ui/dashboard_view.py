"""역할별 대시보드 (관리 담당자는 배정 보드 포함).

app.py:
    from src.ui.dashboard_view import render_dashboard
    render_dashboard(case_ids, user, role)

- 숫자와 목록은 모두 worklist 함수로 만들어 접근 범위(docs/access-policy.md)를 넘지 않는다.
- 배정은 누를 때 서버 역할을 다시 확인하고(check_role), 검토 상태 규칙(apply_action)을 그대로 따른다.
"""

from __future__ import annotations

import streamlit as st

from src.backend import access, users
from src.backend.review_store import Change, ReviewStoreError
from src.backend.worklist import build_worklist, masked_names, reviewer_load, status_counts
from src.review import review_page
from src.review.review_status import STATUS_LABELS, TransitionError, apply_action

# 상태 색: 퍼스널 컬러(하트)의 명도만 바꾼 값과 회색·흰색
STATUS_COLORS = {
    "received": "rgb(138, 135, 130)",
    "assigned": "hsl(358 100% 90%)",
    "in_review": "#ff5a5f",
    "revision": "hsl(358 58% 40%)",
    "completed": "rgb(237, 235, 232)",
}

# 대시보드 목록에서 케이스를 누르면 작업 화면에서 이 케이스를 연다 (app.py가 읽는다)
FOCUS_KEY = "focus_case"

_CSS = """
<style>
.stat-row { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; margin: 8px 0 6px; }
.stat { border: 1px solid rgba(74, 71, 66, 0.7); border-radius: 10px; padding: 12px 14px; }
.stat .l { font-size: 13px; opacity: 0.7; display: flex; align-items: center; gap: 7px; }
.stat .n { font-size: 28px; font-weight: 700; font-variant-numeric: tabular-nums; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; }
.ratio { display: flex; height: 6px; border-radius: 3px; overflow: hidden; gap: 2px; margin: 4px 0 20px; }
.ratio span { display: block; height: 100%; }
</style>
"""


def _status_row(counts: dict[str, int]) -> None:
    total = sum(counts.values())
    cards = "".join(
        f'<div class="stat"><div class="l"><span class="dot" style="background:{STATUS_COLORS[s]}"></span>'
        f"{STATUS_LABELS[s]}</div><div class=\"n\">{n}</div></div>"
        for s, n in counts.items()
    )
    bar = "".join(
        f'<span style="width:{n / total * 100:.1f}%;background:{STATUS_COLORS[s]}"></span>'
        for s, n in counts.items() if n
    ) if total else ""
    st.markdown(f'{_CSS}<div class="stat-row">{cards}</div><div class="ratio">{bar}</div>',
                unsafe_allow_html=True)


def _open_in_workspace(case_id: str) -> None:
    st.session_state[FOCUS_KEY] = case_id
    st.session_state["nav_page"] = "MRI 뷰어"


def _case_list(group: dict, names: dict, key: str, show_assignee: bool = True) -> None:
    """묶음 하나를 목록으로. 케이스를 누르면 작업 화면에서 연다."""
    if not group["cases"]:
        st.caption("없음")
        return
    for state in group["cases"]:
        cid = state["case_id"]
        status = state.get("status") or "received"
        left, right = st.columns([3, 2], vertical_alignment="center")
        left.button(cid, key=f"{key}_{cid}", on_click=_open_in_workspace, args=(cid,),
                    type="tertiary", icon=":material/open_in_new:")
        who = names.get(state.get("assignee"), "-") if show_assignee and state.get("assignee") else ""
        right.caption(f"{STATUS_LABELS.get(status, status)}{' · ' + who if who else ''}")


def _on_assign(case_id: str, actor_uid: str) -> None:
    assignee = st.session_state.get(f"assign_to_{case_id}")

    def change(case):
        r = apply_action(case, "assign", actor_uid, users.ADMIN, assignee=assignee)
        return Change(r.new_status, r.assignee, history=[r.history_entry])

    try:
        review_page.check_role(actor_uid, users.ADMIN)  # 화면과 별개로 서버 역할 재확인
        review_page.get_store().apply(case_id, actor_uid, change)
        st.session_state["dash_msg"] = ("success", f"{case_id}을(를) 배정했습니다.")
    except (TransitionError, review_page.AccessDenied, ReviewStoreError) as e:
        st.session_state["dash_msg"] = ("error", str(e))


def _assign_board(states: list[dict], groups: dict, names: dict, actor_uid: str) -> None:
    st.markdown("#### 배정 보드")
    reviewers = review_page.list_reviewers()
    load = reviewer_load(states, reviewers)
    if reviewers:
        st.caption("검토자별 진행 중인 업무: " + " · ".join(
            f"{names.get(uid, uid[:8])} {n}건" for uid, n in load.items()))
    unassigned = groups.get("unassigned", {"cases": []})["cases"]
    if not unassigned:
        st.caption("배정을 기다리는 케이스가 없습니다.")
        return
    if not reviewers:
        st.warning("검토 담당자 역할을 가진 계정이 없습니다. 사용자 관리에서 먼저 지정하세요.")
        return
    # 업무가 적은 검토자를 먼저 보여 준다
    ordered = sorted(reviewers, key=lambda uid: (load.get(uid, 0), names.get(uid, uid)))
    for state in unassigned:
        cid = state["case_id"]
        c1, c2, c3 = st.columns([2, 4, 1.4], vertical_alignment="bottom")
        c1.markdown(f"**{cid}**")
        c2.selectbox(
            "검토 담당자", ordered, key=f"assign_to_{cid}",
            format_func=lambda uid: f"{names.get(uid, uid[:8])} · 진행 {load.get(uid, 0)}건",
            label_visibility="collapsed",
        )
        c3.button("배정", key=f"assign_{cid}", on_click=_on_assign, args=(cid, actor_uid),
                  width="stretch")


def render_dashboard(case_ids: list[str], user, role: str) -> None:
    store = review_page.get_store()
    try:
        states = store.get_cases(case_ids)
        names = store.get_names()
    except ReviewStoreError as e:
        st.error(str(e))
        return

    msg = st.session_state.pop("dash_msg", None)
    if msg:
        getattr(st, msg[0])(msg[1])

    uid = getattr(user, "uid", None)
    if role == access.GUEST:
        names = masked_names(s.get("assignee") for s in states)

    _status_row(status_counts(states, uid, role))
    groups = {g["key"]: g for g in build_worklist(states, uid, role)}

    if role == users.ADMIN:
        _assign_board(states, groups, names, uid)
        st.divider()
        left, right = st.columns(2, gap="large")
        with left:
            st.markdown("#### 보완 요청")
            _case_list(groups["revision"], names, "dash_rev")
        with right:
            st.markdown("#### 검토 진행 중")
            _case_list(groups["in_progress"], names, "dash_prog")
    elif role == users.REVIEWER:
        left, right = st.columns(2, gap="large")
        with left:
            st.markdown("#### 내 할 일")
            _case_list(groups["todo"], names, "dash_todo", show_assignee=False)
            if groups["waiting"]["cases"]:
                st.markdown("#### 보완 대기")
                _case_list(groups["waiting"], names, "dash_wait", show_assignee=False)
        with right:
            st.markdown("#### 최근 완료")
            _case_list({"cases": (groups["mine_done"]["cases"] + groups["shared"]["cases"])[:8]},
                       names, "dash_done")
    elif role == users.REGISTRAR:
        left, right = st.columns(2, gap="large")
        with left:
            st.markdown("#### 보완 후 재제출 필요")
            _case_list(groups["revision"], names, "dash_rev")
        with right:
            st.markdown("#### 접수·검토 진행 중")
            _case_list(groups["in_progress"], names, "dash_prog")
    else:  # Guest
        st.markdown("#### 검토가 끝난 케이스")
        _case_list(groups.get("done", {"cases": []}), names, "dash_done")
