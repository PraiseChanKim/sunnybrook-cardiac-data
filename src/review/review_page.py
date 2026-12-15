"""검토 기능 화면 (C 담당)

app.py에서 이렇게 연결합니다.

    from src.review.review_page import render_review_page, render_review_panel

    # MRI 뷰어: Analysis Tools 아래
    render_review_panel(selected_case.name, selected_file.stem, algorithm, params, user, role)

    # 검토 관리 메뉴
    render_review_page(cases, user, role)

- user, role: src.ui.auth_view.require_login()이 돌려준 로그인 사용자와 역할
- 상태·메모·이력은 Firestore에 저장합니다. (src/backend/review_store.py)
- 화면에서 버튼을 숨기는 것과 별개로, 기록을 바꾸기 직전에 users.require_role()로
  서버에 저장된 역할을 다시 확인합니다.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone

import streamlit as st

from src.backend.access import require_view, visible_cases
from src.backend.review_store import Change, ReviewStore, ReviewStoreError
from src.backend.users import PermissionDenied

from .review_memo import (
    MemoError, can_write_memo, describe_processing, edit_memo,
)
from .review_ai import (
    AI_VERDICTS, NEEDS_FIX, REJECT, ai_result_from_comparison, describe_ai, save_ai_review,
)
from .review_quick import QUICK_PHRASES, quick_save
from .review_report import build_report, report_to_markdown
from .review_status import (
    ACTION_LABELS, ADMIN, ASSIGNED, COMPLETED, RECEIVED, REGISTRAR, REVIEWER, REVISION,
    STATUS_LABELS, TransitionError, allowed_actions, apply_action, split_work_list,
)

KST = timezone(timedelta(hours=9))

# app.py 알고리즘 이름 → 처리 기록용 이름
ALGORITHM_KEYS = {"CLAHE": "clahe", "Gaussian Blur": "gaussian_blur", "Canny Edge": "canny"}

# 동작별로 서버에서 다시 확인할 역할
ACTION_ROLES = {
    "assign": (ADMIN, REGISTRAR), "reopen": (ADMIN,), "reassign": (ADMIN, REGISTRAR),
    "start": (REVIEWER,), "complete": (REVIEWER,), "request_revision": (REVIEWER,),
    "resubmit": (REGISTRAR,),
}


class AccessDenied(Exception):
    pass


# ── 권한 재확인 (데이터 접근 경로) ─────────────────────
def check_role(uid: str, *allowed: str) -> None:
    """서버(Firestore)에 저장된 역할을 다시 읽어 확인한다. 실패하면 AccessDenied.

    테스트에서는 이 함수를 바꿔 끼워 Firebase 없이 확인한다.
    """
    from src.backend import users  # Firebase 설정이 없는 환경에서도 이 모듈을 불러올 수 있게

    try:
        users.require_role(uid, *allowed)
    except users.PermissionDenied as e:
        raise AccessDenied(str(e)) from e
    except Exception as e:  # 역할을 확인하지 못하면 허용하지 않는다
        raise AccessDenied("권한 정보를 확인할 수 없어 저장하지 않았습니다.") from e


def list_reviewers() -> list[str]:
    """역할이 reviewer인 사용자 UID 목록 (배정 선택지). 읽지 못하면 빈 목록."""
    cached = st.session_state.get("review_reviewers")
    if cached and time.monotonic() - cached[1] < 60:
        return cached[0]
    try:
        from google.cloud.firestore_v1.base_query import FieldFilter

        from src.backend.firebase_client import get_db
        from src.backend.users import USERS_COLLECTION

        docs = (get_db().collection(USERS_COLLECTION)
                .where(filter=FieldFilter("role", "==", REVIEWER)).stream())
        uids = sorted(d.id for d in docs)
    except Exception:
        uids = []
    st.session_state["review_reviewers"] = (uids, time.monotonic())
    return uids


# ── 저장소 (Firestore) ────────────────────────────────
@st.cache_resource
def get_store():
    """테스트와 로컬 실행에서는 이 함수를 MemoryReviewStore를 돌려주도록 바꿔 끼운다."""
    return ReviewStore()


def _name(uid: str | None) -> str:
    if not uid:
        return "-"
    return st.session_state.get("review_names", {}).get(uid) or uid[:8]


def _hhmm(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(KST).strftime("%m-%d %H:%M:%S")


def _msg(kind: str, text: str) -> None:
    st.session_state["review_msg"] = (kind, text)


def _show_msg() -> None:
    m = st.session_state.pop("review_msg", None)
    if m:
        getattr(st, m[0])(m[1])


# ── MRI 뷰어 연결 ─────────────────────────────────────
def remember_viewing(case_id: str, image_name: str, algorithm: str, params: dict) -> None:
    """MRI 뷰어에서 지금 보고 있는 영상과 처리 설정을 기억해 둔다 (사용자별)."""
    st.session_state["review_viewing"] = {
        "case_id": case_id, "frame": image_name,
        "algorithm": algorithm, "params": dict(params),
    }


def _viewing_record(case_id: str, state=None) -> dict | None:
    # [han 수정 2026-12-10] state를 넘기면 그 세션 값을 쓴다 (케이스 화면 이벤트 처리와 테스트용)
    state = st.session_state if state is None else state
    v = state["review_viewing"] if "review_viewing" in state else None
    if not v or v["case_id"] != case_id:
        return None
    # [han 수정 2026-12-10] 원본으로 보고 쓴 메모도 어느 프레임인지 남긴다 (메모 → 그 시점으로 이동)
    return {
        "record_id": f"proc_{uuid.uuid4().hex[:8]}", "case_id": case_id, "frame": v["frame"],
        "algorithm": ALGORITHM_KEYS.get(v["algorithm"], "original"),
        "params": v["params"] if v["algorithm"] in ALGORITHM_KEYS else {},
    }


def _viewing_preview(case_id: str) -> str:
    v = st.session_state.get("review_viewing")
    if not v or v["case_id"] != case_id:
        return "없음 (이 케이스를 MRI 뷰어에서 열면 연결돼요)"
    if v["algorithm"] not in ALGORITHM_KEYS:
        return f"원본 영상 · {v['frame']}"
    return f"{v['algorithm']} {v['params']} · {v['frame']}"


# ── 버튼 콜백 ────────────────────────────────────────
def _on_action(case_id, action, uid, role):
    assignee = (
        st.session_state.get("review_assign_to") if action in ("assign", "reassign") else None
    )
    reason = st.session_state.get("review_reason", "")

    def change(case):
        r = apply_action(case, action, uid, role, assignee=assignee, reason=reason)
        return Change(r.new_status, r.assignee, history=[r.history_entry])

    try:
        check_role(uid, *ACTION_ROLES[action])
        get_store().apply(case_id, uid, change)
        _msg("success", f"{ACTION_LABELS[action]} 완료")
    except (TransitionError, AccessDenied, ReviewStoreError) as e:
        _msg("error", str(e))


def _on_phrase(phrase):
    st.session_state["review_new_memo"] = (
        st.session_state.get("review_new_memo", "") + " " + phrase).strip()


def _on_save(case_id, uid, role, complete=False):
    text = st.session_state.get("review_new_memo", "")
    try:
        check_role(uid, REVIEWER)
        viewing = _viewing_record(case_id)

        def change(case):
            r = quick_save(case, uid, role, text, viewing=viewing, complete=complete)
            return Change(r.case["status"], r.case["assignee"], memos=[r.memo],
                          history=r.history)

        get_store().apply(case_id, uid, change)
        st.session_state["review_new_memo"] = ""
        _msg("success", "메모를 저장했습니다." + (" 검토를 완료했습니다." if complete else ""))
    except (MemoError, TransitionError, AccessDenied, ReviewStoreError) as e:
        _msg("error", str(e))


def _on_ai_verdict(case_id, uid, role):
    ai = st.session_state.get("review_ai_result")
    verdict = st.session_state.get("review_ai_verdict")
    comment = st.session_state.get("review_ai_comment", "")
    try:
        check_role(uid, REVIEWER)
        if not ai or ai.get("case_id") != case_id:
            raise MemoError("이 케이스의 AI 결과가 없습니다. AI 분석을 먼저 실행하세요.")
        viewing = _viewing_record(case_id)

        def change(case):
            r = save_ai_review(case, uid, role, verdict, comment, ai, viewing=viewing)
            return Change(r.case["status"], r.case["assignee"], memos=[r.memo],
                          history=r.history)

        get_store().apply(case_id, uid, change)
        st.session_state["review_ai_comment"] = ""
        _msg("success", f"AI 결과를 '{AI_VERDICTS[verdict]}'(으)로 기록했습니다.")
    except (MemoError, TransitionError, AccessDenied, ReviewStoreError) as e:
        _msg("error", str(e))


def _on_edit(case_id, memo_id, uid, role):
    new_text = st.session_state.get(f"review_edit_{memo_id}", "")
    try:
        check_role(uid, REVIEWER)
        get_store().update_memo(
            case_id, memo_id,
            lambda case, memo: edit_memo(case, memo, uid, role, new_text))
        _msg("success", "메모를 수정했습니다.")
    except (MemoError, AccessDenied, ReviewStoreError) as e:
        _msg("error", str(e))


# ── 공통 조각 ─────────────────────────────────────────
def _can_write(case: dict, uid: str, role: str) -> bool:
    # 배정된 담당 검토자는 첫 메모 저장 때 자동으로 '검토 시작'
    return can_write_memo(case, uid, role) or (
        case["status"] == ASSIGNED and role == REVIEWER and case["assignee"] == uid)


def _why_locked(case: dict, uid: str, role: str) -> str:
    status = case["status"]
    if role != REVIEWER:
        return "메모는 검토 담당자만 쓸 수 있습니다."
    if case["assignee"] is None or status == RECEIVED:
        return "아직 배정되지 않은 케이스입니다. 관리 담당자가 배정하면 메모를 쓸 수 있어요."
    if case["assignee"] != uid:
        return f"이 케이스의 담당 검토자는 {_name(case['assignee'])}입니다."
    if status == REVISION:
        return "보완 요청 중인 케이스입니다. 등록 담당자가 재제출하면 다시 쓸 수 있어요."
    return "지금은 메모를 쓸 수 없습니다."


def _memo_badges(m: dict) -> str:
    tags = []
    if m.get("after_completion"):
        tags.append("완료 후 추가")
    if any(e.get("after_completion") for e in m.get("edits", [])):
        tags.append("완료 후 수정")
    return "".join(f" · [{t}]" for t in tags)


def _action_buttons(case: dict, uid: str, role: str, key: str) -> None:
    actions = allowed_actions(case, uid, role)
    if role == REVIEWER:  # 검토자의 시작·완료는 메모 저장 버튼에 합침
        actions = [a for a in actions if a not in ("start", "complete")]
    if "assign" in actions or "reassign" in actions:
        # 담당자 변경이면 지금 담당자는 고를 수 없게 뺀다.
        reviewers = [r for r in list_reviewers() if r != case.get("assignee")]
        label = "배정할 검토 담당자" if "assign" in actions else "새로 맡길 검토 담당자"
        if reviewers:
            st.selectbox(label, reviewers, format_func=_name, key="review_assign_to")
        else:
            st.text_input("배정할 검토 담당자 UID", key="review_assign_to")
    if any(a in actions for a in ("request_revision", "reopen")):
        st.text_input("사유 (보완 요청·재검토에 필요)", key="review_reason")
    for action in actions:
        st.button(ACTION_LABELS[action], key=f"{key}_act_{action}", on_click=_on_action,
                  args=(case["case_id"], action, uid, role), width="stretch")


def _memo_editor(case: dict, uid: str, role: str, key: str) -> None:
    if not _can_write(case, uid, role):
        st.info(_why_locked(case, uid, role))
        return
    if case["status"] == COMPLETED:
        st.caption("검토 완료된 케이스예요. 지금 쓰는 메모는 '완료 후 추가'로 기록돼요.")
    st.caption(f"연결될 처리 결과: {_viewing_preview(case['case_id'])}")
    for i in range(0, len(QUICK_PHRASES), 2):
        cols = st.columns(2)
        for col, ph in zip(cols, QUICK_PHRASES[i:i + 2]):
            col.button(ph, key=f"{key}_ph_{ph}", on_click=_on_phrase, args=(ph,),
                       width="stretch")
    st.text_area("메모", key="review_new_memo", height=90)
    c1, c2 = st.columns(2)
    c1.button("저장", key=f"{key}_save", type="primary", on_click=_on_save,
              args=(case["case_id"], uid, role), width="stretch",
              help="메모만 저장합니다. 계속 메모를 쓸 수 있어요.")
    if case["status"] != COMPLETED:
        c2.button("저장하고 검토 완료", key=f"{key}_save_done", on_click=_on_save,
                  args=(case["case_id"], uid, role, True), width="stretch",
                  help="메모를 저장하고 검토 상태를 '완료'로 바꿉니다. 이후에도 메모는 더 쓸 수 있어요.")


def _load_names(user) -> None:
    """내 이름을 한 번 저장하고, 화면 표시용 이름 목록을 읽는다."""
    store = get_store()
    if st.session_state.get("review_name_saved") != user.uid:
        store.remember_name(user.uid, getattr(user, "email", "") or user.uid)
        st.session_state["review_name_saved"] = user.uid
    st.session_state["review_names"] = store.get_names()


# ── AI 분할 결과 판정 (LLM 코멘트 아래) ─────────────────────
def render_ai_verdict(case_id: str, frame: str, model: str, metrics: dict, user, role: str) -> None:
    """AI 분할 결과를 사람이 승인·수정 필요·거절로 판정하고 이유를 남기는 칸.

    metrics: comparison.compare_masks() 결과 (부위별 Dice를 함께 저장한다)
    판정은 검토 메모로 저장되어 메모 목록·이력·요약 리포트에 함께 나온다.
    """
    if role != REVIEWER:
        return
    ai = ai_result_from_comparison(case_id, frame, model, metrics)
    st.session_state["review_ai_result"] = ai
    st.markdown("**AI 분할 결과 판정**")
    try:
        case = get_store().get_case(case_id)
    except ReviewStoreError as e:
        st.caption(str(e))
        return
    if not _can_write(case, user.uid, role):
        st.caption(_why_locked(case, user.uid, role))
        return
    if ai["metrics"]:
        st.caption("함께 저장될 일치도: " + ", ".join(
            f"{k}={v:.3g}" for k, v in ai["metrics"].items()))
    _show_msg()
    st.radio("판정", list(AI_VERDICTS), format_func=AI_VERDICTS.get, horizontal=True,
             index=None, key="review_ai_verdict")
    needs_reason = st.session_state.get("review_ai_verdict") in (NEEDS_FIX, REJECT)
    st.text_area("판정 이유" + (" (필수)" if needs_reason else " (선택)"),
                 key="review_ai_comment", height=70,
                 placeholder="예) 심근 아래쪽 경계가 전문가 윤곽보다 안쪽으로 들어옴")
    st.button("AI 분할 결과 판정 저장", key="ai_verdict_save", type="primary",
              on_click=_on_ai_verdict, args=(case_id, user.uid, role), width="stretch")


# ── MRI 뷰어 옆 검토 패널 ─────────────────────────────
def render_review_panel(case_id: str, image_name: str, algorithm: str, params: dict,
                        user, role: str) -> None:
    """영상을 보면서 바로 상태를 바꾸고 메모를 남기는 작은 패널."""
    remember_viewing(case_id, image_name, algorithm, params)
    st.subheader("검토 패널")
    try:
        _load_names(user)
        case = get_store().get_case(case_id)
        memos = get_store().list_memos(case_id)
    except ReviewStoreError as e:  # 저장소 오류가 있어도 영상 보기는 계속한다
        st.error(str(e))
        return

    st.caption(f"{case_id} · 상태 **{STATUS_LABELS[case['status']]}** · "
               f"담당 {_name(case['assignee'])}")
    _show_msg()
    _action_buttons(case, user.uid, role, key="panel")
    if role == REVIEWER:
        _memo_editor(case, user.uid, role, key="panel")

    if memos:
        st.caption(f"이 케이스의 메모 {len(memos)}개 (최근 3개)")
        for m in list(reversed(memos))[:3]:
            with st.container(border=True):
                st.write(m["text"])
                st.caption(f"{_name(m['by'])} · {_hhmm(m['at'])} · "
                           f"{describe_processing(m)}{_memo_badges(m)}")
                if m.get("ai"):
                    st.caption(describe_ai(m))
    st.caption("전체 메모·이력·요약 리포트는 옆의 '이력'·'리포트' 탭에서 볼 수 있어요.")


# ── 검토 관리 페이지 ──────────────────────────────────
def render_review_page(cases, user, role: str) -> None:
    """cases: app.py의 케이스 폴더 목록(Path) 또는 케이스 ID 문자열 목록."""
    try:
        _render_review_page(cases, user, role)
    except ReviewStoreError as e:
        st.error(str(e))


def _render_review_page(cases, user, role: str) -> None:
    _load_names(user)
    store = get_store()
    case_ids = [getattr(c, "name", str(c)) for c in cases]
    if not case_ids:
        st.error("케이스가 없습니다. data 폴더를 확인하세요.")
        return

    st.caption("교육용 모의 검토입니다. 검토 기록은 Firestore에 저장됩니다.")
    _show_msg()
    list_col, detail_col = st.columns([2, 5], gap="large")

    with list_col:
        st.subheader("업무 목록")
        # 역할별로 볼 수 있는 케이스만 남긴다 (docs/access-policy.md)
        # 검토 담당자는 배정된 케이스와 완료된 케이스만 본다.
        all_cases = visible_cases(store.get_cases(case_ids), user.uid, role)
        case_ids = [c["case_id"] for c in all_cases]
        if role == REVIEWER:
            work = split_work_list(all_cases, user.uid)
            st.caption(f"처리할 업무 {len(work['todo'])}건 · 완료 {len(work['done'])}건")
            only_mine = st.toggle("내 업무만 보기", value=True, key="review_only_mine")
            if only_mine:
                mine = {c["case_id"] for c in work["todo"] + work["done"]}
                case_ids = [c for c in case_ids if c in mine]
        if not case_ids:
            st.info("배정된 업무가 없습니다.")
            return
        v = st.session_state.get("review_viewing")
        default = case_ids.index(v["case_id"]) if v and v["case_id"] in case_ids else 0
        case_id = st.selectbox("케이스 선택", case_ids, index=default, key="review_case")
        st.dataframe(
            [{"케이스": c["case_id"], "상태": STATUS_LABELS[c["status"]],
              "담당": _name(c["assignee"]), "내 업무": "★" if c["assignee"] == user.uid else ""}
             for c in all_cases if c["case_id"] in case_ids],
            hide_index=True, height=420,
        )

    case = store.get_case(case_id)
    try:  # 메모·이력을 읽기 직전에 한 번 더 확인한다.
        require_view(case, user.uid, role)
    except PermissionDenied as e:
        st.error(str(e))
        return
    memos = store.list_memos(case_id)
    history = store.list_history(case_id)
    with detail_col:
        st.subheader(f"케이스 {case_id}")
        st.write(f"상태: **{STATUS_LABELS[case['status']]}** · "
                 f"담당 검토자: {_name(case['assignee'])}")
        _action_buttons(case, user.uid, role, key="page")

        tab_memo, tab_history, tab_report = st.tabs(["검토 메모", "이력", "요약 리포트"])
        with tab_memo:
            if role == REVIEWER:
                _memo_editor(case, user.uid, role, key="page")
            for m in reversed(memos):
                with st.container(border=True):
                    st.write(m["text"])
                    st.caption(f"{_name(m['by'])} · {_hhmm(m['at'])} · {describe_processing(m)}"
                               + (f" · 수정 {len(m['edits'])}회" if m["edits"] else "")
                               + _memo_badges(m))
                    if m.get("ai"):
                        st.caption(describe_ai(m))
                    if m["by"] == user.uid and can_write_memo(case, user.uid, role):
                        with st.expander("수정하기"):
                            st.text_area("새 내용", value=m["text"],
                                         key=f"review_edit_{m['memo_id']}")
                            st.button("수정 저장", key=f"review_save_{m['memo_id']}",
                                      on_click=_on_edit,
                                      args=(case_id, m["memo_id"], user.uid, role))
                    for e in m["edits"]:
                        tag = " (완료 후 수정)" if e.get("after_completion") else ""
                        st.caption(f"↳ {_hhmm(e['at'])}{tag} 이전 내용: {e['old_text']}")

        with tab_history:
            rows = history
            if not rows:
                st.caption("아직 상태 변경 기록이 없습니다.")
            for h in reversed(rows):
                auto = " (자동)" if h.get("auto") else ""
                reason = f" · 사유: {h['reason']}" if h["reason"] else ""
                st.write(f"- `{_hhmm(h['at'])}` {STATUS_LABELS[h['from_status']]} → "
                         f"{STATUS_LABELS[h['to_status']]}{auto} · {_name(h['by'])}{reason}")

        with tab_report:
            rep = build_report(case, memos, history,
                               generated_by=_name(user.uid))
            st.caption(rep["disclaimer"])
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("현재 상태", rep["status"])
            m2.metric("메모", f"{rep['memo_count']}개")
            m3.metric("처리 결과 연결", f"{rep['linked_memo_count']}개")
            m4.metric("검토 소요 시간", rep["review_time"] or "-")
            if rep["algorithms"]:
                st.write("사용한 처리: "
                         + ", ".join(f"**{k}** {n}회" for k, n in rep["algorithms"].items()))
            ai = rep["ai"]
            if ai["review_count"]:
                st.write("AI 분할 결과 판정: " + ", ".join(
                    f"**{k}** {v}건" for k, v in ai["counts"].items()))
                if ai["metric_means"]:
                    st.caption("AI 일치도 평균: " + ", ".join(
                        f"{k}={v:.3g}" for k, v in ai["metric_means"].items()))
            md = report_to_markdown(rep)
            with st.expander("리포트 전체 보기"):
                st.markdown(md)
            st.download_button("리포트 내려받기 (.md)", md,
                               file_name=f"report_{case_id}.md", mime="text/markdown",
                               key=f"review_dl_{case_id}")
