"""케이스 배정 관리 (관리 담당자 첫 화면).

시안: personal/han/design/ia-redesign.html 의 '배정'
- 위: 검토 담당자별 업무량 막대 (검토 중 · 재검토 요청 · 검토 완료). 누르면 배정 대상으로 고르고,
  그 사람이 맡은 케이스만 강조하고 다른 사람 케이스는 흐리게 한다. 다시 누르면 선택 해제.
- 탭: 검토 전 · 검토 중 · 재검토 요청 · 검토 완료
- 표에서 여러 건을 골라 맨 아래 한 줄로 배정 / 담당자 변경 / 다시 열기
- 상태 변경은 검토 규칙(apply_action)과 서버 역할 재확인(check_role)을 그대로 따른다.
"""

from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from src.backend import users
from src.backend.review_store import Change, ReviewStoreError
from src.review import review_page
from src.review.review_status import TransitionError, apply_action
from src.ui import help_content, ui_kit
from src.ui.ui_kit import Column

TARGET_KEY = "assign_target"
TAB_KEY = "assign_tab"
SCOPE = "asg"
_MSG_KEY = "assign_msg"

TABS = (
    # 값, 이름, 포함 상태, 점 색, 동작, 담당자 고르기 필요?
    ("todo", "검토 전", ("received",), "wait", "assign", True),
    ("doing", "검토 중", ("assigned", "in_review"), "doing", "reassign", True),
    ("revision", "재검토 요청", ("revision",), "rev", None, False),
    ("done", "검토 완료", ("completed",), "done", "reopen", False),
)
VERBS = {"assign": "배정하기", "reassign": "변경하기", "reopen": "다시 열기"}


def _status(state: dict) -> str:
    return state.get("status") or "received"


@st.cache_data(ttl=60, show_spinner=False)
def image_count(train_dir: str, case_id: str) -> int:
    folder = Path(train_dir) / case_id / "DICOM"
    return sum(1 for p in folder.glob("*.dcm")) if folder.is_dir() else 0


def reviewer_counts(states: list[dict], uid: str) -> tuple[int, int, int]:
    """(검토 중(배정 포함), 재검토 요청, 검토 완료) 건수."""
    mine = [_status(s) for s in states if s.get("assignee") == uid]
    return (sum(s in ("assigned", "in_review") for s in mine),
            sum(s == "revision" for s in mine),
            sum(s == "completed" for s in mine))


def _toggle_target(uid: str) -> None:
    st.session_state[TARGET_KEY] = None if st.session_state.get(TARGET_KEY) == uid else uid


def _apply(action: str, case_ids: list[str], actor_uid: str) -> None:
    target = st.session_state.get(TARGET_KEY)
    reason = st.session_state.get("assign_reason", "")
    try:
        review_page.check_role(actor_uid, users.ADMIN)  # 화면과 별개로 서버 역할 재확인
    except review_page.AccessDenied as error:
        st.session_state[_MSG_KEY] = ("error", str(error))
        return
    done, failed = [], []
    for cid in case_ids:
        def change(case, cid=cid):
            r = apply_action(case, action, actor_uid, users.ADMIN, assignee=target, reason=reason)
            return Change(r.new_status, r.assignee, history=[r.history_entry])
        try:
            review_page.get_store().apply(cid, actor_uid, change)
            done.append(cid)
        except (TransitionError, ReviewStoreError) as error:
            failed.append(f"{cid}: {error}")
    if done:
        st.session_state[_MSG_KEY] = ("success", f"{len(done)}건 {VERBS[action].replace('하기', '')} 완료")
    if failed:
        st.session_state[_MSG_KEY] = ("error", " / ".join(failed))
    ui_kit._clear_picks(SCOPE)
    st.session_state.pop("assign_reason", None)


def _reviewer_row(reviewers: list[str], states: list[dict], names: dict) -> str | None:
    target = st.session_state.get(TARGET_KEY)
    if target not in reviewers:
        target = st.session_state[TARGET_KEY] = None
    counts = {uid: reviewer_counts(states, uid) for uid in reviewers}
    scale = max([sum(c) for c in counts.values()] + [1])
    colors = ("#d0393e", "hsl(358 58% 40%)", "#ff999c")
    titles = ("검토 중", "재검토 요청", "검토 완료")

    rules = [
        '.st-key-asg_team [data-testid="stColumn"] { min-width: 0; }',
        '[class*="st-key-rv_"], [class*="st-key-rv_"] [data-testid="stButton"] { width: 100% !important; }',
        '[class*="st-key-rv_"] button { width: 100%; justify-content: center; font-weight: 700; }',
        '[class*="st-key-rvbox_"] { transition: opacity 240ms ease; }',
        '.rv-bar { display: flex; gap: 2px; height: 6px; border-radius: 3px; overflow: hidden; background: rgba(255,255,255,.07); }',
        '.rv-bar i { display: block; height: 100%; }',
        '.rv-num { position: relative; height: 15px; margin-top: 3px; font-size: 11px; opacity: .42; }',
        '.rv-num span { position: absolute; transform: translateX(-50%); }',
    ]
    if target:
        rules.append(f'[class*="st-key-rvbox_"]:not(.st-key-rvbox_{ui_kit.safe_key(target)}) {{ opacity: .35; }}')
        rules.append(f'.st-key-rv_{ui_kit.safe_key(target)} button p {{ color: #ff999c; }}')
    ui_kit.css("\n".join(rules))

    n = len(reviewers)
    side = max(1, 6 - n)  # 가운데로 모으기 위한 양옆 빈 칸
    with st.container(key="asg_team"):
        cols = st.columns([side] + [2] * n + [side])
        for col, uid in zip(cols[1:-1], reviewers):
            segs, nums, at = [], [], 0.0
            for count, color, title in zip(counts[uid], colors, titles):
                if not count:
                    continue
                w = count / scale * 100
                segs.append(f'<i style="width:{w:.2f}%;background:{color}" title="{title} {count}건"></i>')
                nums.append(f'<span style="left:{at + w / 2:.2f}%" title="{title}">{count}</span>')
                at += w
            with col.container(key=f"rvbox_{ui_kit.safe_key(uid)}"):
                st.button(names.get(uid, uid[:8]), key=f"rv_{ui_kit.safe_key(uid)}", type="tertiary",
                          on_click=_toggle_target, args=(uid,))
                st.markdown(f'<div class="rv-bar">{"".join(segs)}</div><div class="rv-num">{"".join(nums)}</div>',
                            unsafe_allow_html=True)
    return target


def render_assign(case_ids: list[str], user, *, train_dir) -> None:
    store = review_page.get_store()
    try:
        states = store.get_cases(case_ids)
        names = store.get_names()
        reviewers = review_page.list_reviewers()
    except ReviewStoreError as error:
        st.error(str(error))
        return

    ui_kit.hero("케이스 배정 관리")
    msg = st.session_state.pop(_MSG_KEY, None)
    if msg:
        st.toast(msg[1], icon=":material/check_circle:" if msg[0] == "success" else ":material/error:")

    if not reviewers:
        ui_kit.empty("검토 담당자 역할을 가진 계정이 없습니다. 사용자 관리에서 먼저 지정하세요.")
        target = None
    else:
        reviewers = sorted(reviewers, key=lambda uid: (sum(reviewer_counts(states, uid)[:2]), names.get(uid, uid)))
        target = _reviewer_row(reviewers, states, names)

    groups = {t[0]: [s for s in states if _status(s) in t[2]] for t in TABS}
    st.write("")
    tab = ui_kit.tabs(TAB_KEY, [(t[0], t[1], len(groups[t[0]]), t[3]) for t in TABS])
    spec = next(t for t in TABS if t[0] == tab)
    rows = [{"id": s["case_id"], **s} for s in groups[tab]]

    dim = {r["id"] for r in rows if target and r.get("assignee") and r["assignee"] != target}
    mine = {r["id"] for r in rows if target and r.get("assignee") == target}
    columns = [
        Column("케이스", 2.0, lambda r: html.escape(r["id"]), "id"),
        Column("환자 그룹", 2.2, lambda r: help_content.case_group(r["id"]) or "—", "sub"),
        Column("영상", 1.4, lambda r: f'{image_count(str(train_dir), r["id"])}장', "sub"),
        Column("상태", 1.5, lambda r: ui_kit.status_html(_status(r))),
        Column("담당", 1.6, lambda r: html.escape(names.get(r.get("assignee"), "—") if r.get("assignee") else "—"),
               "sub"),
    ]
    action = spec[4]
    picked = ui_kit.table(
        SCOPE, tab, rows, columns, can_pick=bool(action),
        min_rows=max(len(g) for g in groups.values()) or 1,
        dim_ids=dim, mine_ids=mine,
    )
    if not rows:
        ui_kit.empty("이 상태의 케이스가 없습니다.")

    # 맨 아래 한 줄: [검토 담당자] 에게 [배정하기]
    if action in ("assign", "reassign"):
        def lead(where):
            name = names.get(target, target) if target else "검토 담당자를 위에서 고르세요"
            where.markdown(f'<div class="kit-lead" style="text-align:right;font-weight:600;font-size:15px;'
                           f'{"" if target else "opacity:.45;font-weight:400"}">{html.escape(name)}</div>',
                           unsafe_allow_html=True)
        ui_kit.action_line("asg_act", lead, "에게", VERBS[action],
                           disabled=not (picked and target), on_click=_apply,
                           args=(action, picked, user.uid))
    elif action == "reopen":
        def lead(where):
            where.text_input("다시 여는 사유", key="assign_reason", placeholder="다시 여는 사유",
                             label_visibility="collapsed")
        ui_kit.action_line("asg_act", lead, "", VERBS[action],
                           disabled=not (picked and st.session_state.get("assign_reason", "").strip()),
                           on_click=_apply, args=(action, picked, user.uid))
    else:
        ui_kit.action_line("asg_act", None, "", "보기만 가능", disabled=True)
