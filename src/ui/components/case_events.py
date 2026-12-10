"""케이스 화면 컴포넌트가 보낸 이벤트를 처리한다.

화면(JS)은 눌린 것을 {id, type, payload}로 알려 주기만 하고, 상태 변경, 권한 확인, 저장은 모두 여기
(Python)에서 한다. 같은 id는 두 번 처리하지 않는다 (컴포넌트 값은 rerun 후에도 남아 있을 수 있다).

state는 st.session_state 또는 같은 방식으로 쓰는 dict다 (테스트에서 직접 넘긴다).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from src.backend import access, users
from src.backend.review_store import Change, ReviewStoreError
from src.review import review_page
from src.review.review_memo import MemoError, check_delete_memo, describe_processing, edit_memo
from src.review.review_ai import save_ai_review
from src.review.review_quick import quick_save
from src.review.review_status import TransitionError, apply_action

STEP_KEY = "case_step"
PICK_KEY = "case_pick"
CTX_KEY = "view_ctx"          # {"case", "slice", "phase", "algorithm"}
REVISION_OPEN_KEY = "revision_open"
SEEN_KEY = "case_ui_seen"
CHECKED_KEY = "llm_checked"   # LLM 참고 모음에서 '확인함'으로 표시한 항목 (이 접속 동안만)
AI_RESULT_KEY = "review_ai_result"
PRACTICE_PREFIX = "practice_memos_"
NAV_KEY = "nav_page"
EXPLORE_PAGE = "둘러보기"

# 2단계 탭 연결 (2단계 탭 화면과 주고받는 값)
TAB_KEYS = ("img", "lv", "ai", "val")                   # 영상, 좌심실 기능, AI 분할, 성능 검증
TAB_LABELS = {"img": "영상", "lv": "좌심실 기능", "ai": "AI 분할", "val": "성능 검증"}
OPEN_TAB_KEY = "case_open_tab"      # 이동 이벤트가 열어 달라고 요청한 2단계 탭 ("img", "lv", "ai", "val"). 탭 화면이 읽고 지운다
FLASH_KEY = "case_flash"            # 2단계 오른쪽 위에 한 번 보일 안내 글 (예: "메모 시점으로 이동: 단면 6, 위상 8, 원본"). 읽고 지운다
VIEWER_TABS_KEY = "viewer_tabs"     # 2단계 st.tabs의 key. 값은 탭 이름(TAB_LABELS)
TOAST_KEY = "case_toast"            # 알림 하나: {"id", "text", "kind"}

ALGO_LABELS = {"clahe": "CLAHE", "gaussian_blur": "Gaussian Blur", "canny": "Canny Edge", "original": "Original"}


def _get(state, key, default=None):
    return state[key] if key in state else default


def say(state, kind: str, text: str) -> None:
    state["review_msg"] = (kind, text)


def pop_toast(state) -> dict | None:
    """화면 아래 가운데에 잠깐 보일 알림 하나를 꺼낸다 (같은 알림을 두 번 보이지 않게 지운다)."""
    msg = state.pop("review_msg", None) if hasattr(state, "pop") else None
    if not msg:
        return None
    return {"id": uuid.uuid4().hex[:8], "kind": msg[0], "text": msg[1]}


def already_seen(state, event_id) -> bool:
    """같은 이벤트 id를 두 번 처리하지 않는다 (최근 100개를 기억)."""
    seen = list(_get(state, SEEN_KEY, []))
    if not event_id or event_id in seen:
        return True
    state[SEEN_KEY] = (seen + [event_id])[-100:]
    return False


# ── 단계·케이스 이동 ─────────────────────────────────
def go(state, step: int) -> None:
    state[STEP_KEY] = step


def open_case(state, case_id: str, step: int = 2) -> None:
    if _get(state, PICK_KEY) != case_id:
        state[CTX_KEY] = None
    state[PICK_KEY] = case_id
    state[STEP_KEY] = step


def set_open_tab(state, tab: str | None) -> None:
    """2단계에서 열 탭을 요청한다 (영상, 좌심실 기능, AI 분할, 성능 검증). 탭 화면은 OPEN_TAB_KEY를 읽는다."""
    if tab in TAB_KEYS:
        state[OPEN_TAB_KEY] = tab
        state[VIEWER_TABS_KEY] = TAB_LABELS[tab]  # st.tabs(key="viewer_tabs")는 이 값으로 탭을 바꾼다


def jump_to(state, case_id: str, slice_no: int | None, phase: int | None, algorithm: str | None, *,
            tab: str | None = None, flash: str | None = None, params: dict | None = None) -> None:
    """메모를 쓸 때의 시점(단면, 위상, 영상처리, 탭)으로 2단계를 연다.

    algorithm이 None이면 영상처리는 지금 설정을 그대로 둔다. slice_no, phase가 None이면 단면과 위상도 그대로 둔다.
    """
    before = _get(state, CTX_KEY) or {}
    if before.get("case") != case_id:
        before = {}
    ctx = {"case": case_id, "slice": slice_no or before.get("slice"), "phase": phase or before.get("phase"),
           "algorithm": algorithm or before.get("algorithm") or "Original"}
    if params:
        ctx["params"] = dict(params)
    elif before.get("params") and not algorithm:
        ctx["params"] = before["params"]
    state[CTX_KEY] = ctx
    if slice_no is not None:
        state[f"slice_{case_id}"] = slice_no
        if phase is not None:
            state[f"phase_{case_id}_{slice_no}"] = phase
    if algorithm:
        state["view_algorithm"] = algorithm
    set_open_tab(state, tab or "img")
    if flash:
        state[FLASH_KEY] = flash
    state[STEP_KEY] = 2


# ── 메모 ────────────────────────────────────────────
def save_memo(state, case_id: str, uid: str, role: str, text: str, tab: str | None = None) -> None:
    """tab: 메모를 쓸 때 열려 있던 2단계 탭. 메모를 누르면 그 탭이 같이 열린다."""
    if not (text or "").strip():
        say(state, "error", "메모를 먼저 적어 주세요")
        return
    try:
        review_page.check_role(uid, users.REVIEWER)
        viewing = review_page._viewing_record(case_id, state)

        def change(case):
            r = quick_save(case, uid, role, text, viewing=viewing)
            if tab in TAB_KEYS:
                r.memo["tab"] = tab
            return Change(r.case["status"], r.case["assignee"], memos=[r.memo], history=r.history)

        review_page.get_store().apply(case_id, uid, change)
        say(state, "success", "메모를 저장했습니다")
    except (MemoError, TransitionError, review_page.AccessDenied, ReviewStoreError) as error:
        say(state, "error", str(error))


def edit_memo_text(state, case_id: str, memo_id: str, uid: str, role: str, text: str) -> None:
    try:
        review_page.check_role(uid, users.REVIEWER)
        review_page.get_store().update_memo(
            case_id, memo_id, lambda case, memo: edit_memo(case, memo, uid, role, text))
        say(state, "success", "메모를 고쳤습니다")
    except (MemoError, review_page.AccessDenied, ReviewStoreError) as error:
        say(state, "error", str(error))


def delete_memo(state, case_id: str, memo_id: str, uid: str, role: str) -> None:
    try:
        review_page.check_role(uid, users.REVIEWER)
        review_page.get_store().delete_memo(
            case_id, memo_id, lambda case, memo: check_delete_memo(case, memo, uid, role), uid, role)
        say(state, "success", "메모를 지웠습니다")
    except (MemoError, review_page.AccessDenied, ReviewStoreError) as error:
        say(state, "error", str(error))


def add_practice(state, case_id: str, text: str) -> None:
    """Guest 연습 메모: 이 접속(세션) 동안만 남고 저장소에는 쓰지 않는다."""
    text = (text or "").strip()
    if text:
        memos = list(_get(state, PRACTICE_PREFIX + case_id, []))
        memos.append({"id": uuid.uuid4().hex[:8], "text": text[:2000], "at": datetime.now(timezone.utc).isoformat()})
        state[PRACTICE_PREFIX + case_id] = memos


def practice_id(index: int, memo: dict) -> str:
    return str(memo.get("id") or f"practice_{index}")


def edit_practice(state, case_id: str, memo_id: str, text: str) -> None:
    """Guest 연습 메모 고치기 (이 접속 안에서만. 저장소에는 아무것도 쓰지 않는다)."""
    text = (text or "").strip()
    memos = list(_get(state, PRACTICE_PREFIX + case_id, []))
    for i, memo in enumerate(memos):
        if practice_id(i, memo) == memo_id and text:
            memos[i] = {**memo, "text": text[:2000], "edited": True}
    state[PRACTICE_PREFIX + case_id] = memos


def delete_practice(state, case_id: str, memo_id: str) -> None:
    memos = list(_get(state, PRACTICE_PREFIX + case_id, []))
    state[PRACTICE_PREFIX + case_id] = [m for i, m in enumerate(memos) if practice_id(i, m) != memo_id]


def _jump_memo(state, case_id: str, memo_id: str, positions: dict) -> None:
    for memo in review_page.get_store().list_memos(case_id):
        if memo.get("memo_id") != memo_id:
            continue
        p = memo.get("processing") or {}
        pos = positions.get(str(p.get("frame"))) if p.get("frame") else None
        if pos:
            algorithm = ALGO_LABELS.get(p.get("algorithm"), "Original")
            proc = "원본" if algorithm == "Original" else describe_processing(memo).split(" · ")[0]
            jump_to(state, case_id, pos[0], pos[1], algorithm, tab=memo.get("tab") or "img",
                    flash=f"메모 시점으로 이동: 단면 {pos[0]}, 위상 {pos[1]}, {proc}", params=p.get("params"))
        return


# ── 판정 ────────────────────────────────────────────
def decide(state, case_id: str, action: str, uid: str, role: str, next_case: str | None = None) -> None:
    if action == "revision_toggle":
        state[REVISION_OPEN_KEY] = not _get(state, REVISION_OPEN_KEY, False)
        return
    if action != "complete":
        return

    def change(case):
        r = apply_action(case, "complete", uid, role)
        return Change(r.new_status, r.assignee, history=[r.history_entry])

    try:
        review_page.check_role(uid, users.REVIEWER)
        if not review_page.get_store().list_memos(case_id):
            say(state, "error", "메모를 하나 이상 남겨야 검토를 완료할 수 있습니다")
            return
        review_page.get_store().apply(case_id, uid, change)
        # 시안처럼 다음 케이스의 영상 분석으로, 남은 케이스가 없으면 1단계로
        if next_case:
            say(state, "success", f"{case_id} 검토 완료, 다음 케이스 {next_case}")
            open_case(state, next_case, 2)
        else:
            say(state, "success", f"{case_id} 검토 완료, 남은 케이스가 없습니다")
            state[STEP_KEY] = 1
    except (TransitionError, review_page.AccessDenied, ReviewStoreError) as error:
        say(state, "error", str(error))


# ── 3단계: 검토 화면의 동작 ───────────────────────────
def set_llm_checked(state, key: str, on: bool) -> None:
    checked = dict(_get(state, CHECKED_KEY, {}))
    checked[key] = bool(on)
    state[CHECKED_KEY] = checked


def set_public(state, case_id: str, uid: str, role: str, on: bool) -> None:
    try:
        review_page.get_store().set_public(case_id, uid, role, bool(on))
        say(state, "success", f"{case_id} Guest 공개" if on else f"{case_id} 공개 해제")
    except (users.PermissionDenied, ReviewStoreError, ValueError) as error:
        say(state, "error", str(error))


def _name(names: dict | None, uid) -> str:
    return (names or {}).get(uid) or (str(uid)[:8] if uid else "")


def run_action(state, case_id: str, action: str, uid: str, role: str, *, assignee=None, reason="",
               names: dict | None = None) -> bool:
    """상태를 바꾸는 동작 하나 (배정, 담당자 변경, 다시 열기, 재검토 요청, 재제출). 권한은 여기서 확인한다."""
    reason = (reason or "").strip()
    if action == "request_revision" and not reason:
        say(state, "error", "사유를 적어 주세요")
        return False
    if action == "reopen" and not reason:
        say(state, "error", "다시 여는 사유를 적어 주세요")
        return False

    def change(case):
        r = apply_action(case, action, uid, role, assignee=assignee, reason=reason)
        return Change(r.new_status, r.assignee, history=[r.history_entry])

    try:
        review_page.check_role(uid, *review_page.ACTION_ROLES[action])
        store = review_page.get_store()
        store.apply(case_id, uid, change)
        # 알림 문구는 시안과 같다 (ia-redesign.html의 toast)
        if action == "assign":
            text = f"{case_id} 배정 완료, 담당 {_name(names, assignee)}"
        elif action == "reassign":
            text = f"{case_id} 담당 변경, {_name(names, assignee)}"
        elif action == "reopen":
            text = f"{case_id} 다시 열기 완료, {_name(names, store.get_case(case_id).get('assignee'))} 검토 중"
        elif action == "request_revision":
            text = "재검토 요청을 보냈습니다"
        elif action == "resubmit":
            text = f"{case_id} 재제출, 검토 담당자에게 돌아갑니다"
        else:
            text = f"{review_page.ACTION_LABELS[action]} 완료"
        say(state, "success", text)
        return True
    except (TransitionError, review_page.AccessDenied, ReviewStoreError) as error:
        say(state, "error", str(error))
        return False


def save_ai_verdict(state, case_id: str, uid: str, role: str, verdict: str, comment: str) -> None:
    ai = _get(state, AI_RESULT_KEY)
    labels = review_page.AI_VERDICTS
    if verdict not in labels:
        say(state, "error", "승인, 수정 필요, 거절 중에서 골라 주세요")
        return
    if verdict != "approve" and not (comment or "").strip():
        say(state, "error", f"'{labels[verdict]}'에는 이유를 적어 주세요")
        return
    try:
        review_page.check_role(uid, users.REVIEWER)
        if not ai or ai.get("case_id") != case_id:
            raise MemoError("이 케이스의 AI 결과가 없습니다. AI 분석을 먼저 실행하세요.")
        viewing = review_page._viewing_record(case_id, state)

        def change(case):
            r = save_ai_review(case, uid, role, verdict, comment, ai, viewing=viewing)
            r.memo["tab"] = "ai"  # 이 메모를 누르면 AI 분할 탭이 열린다
            return Change(r.case["status"], r.case["assignee"], memos=[r.memo], history=r.history)

        review_page.get_store().apply(case_id, uid, change)
        say(state, "success", f"AI 분할 결과 {review_page.AI_VERDICTS.get(verdict, verdict)} 저장")
    except (MemoError, TransitionError, review_page.AccessDenied, ReviewStoreError) as error:
        say(state, "error", str(error))


# ── 이벤트 하나 처리 ─────────────────────────────────
def handle(event: dict | None, ctx: dict, state) -> bool:
    """ctx: role, uid, case_id(없을 수 있음), case_ids(고를 수 있는 케이스), positions, next_case.

    처리했으면 True. 모르는 이벤트, 이미 처리한 id, 허용되지 않은 케이스는 무시한다.
    """
    if not isinstance(event, dict) or already_seen(state, event.get("id")):
        return False
    kind, payload = event.get("type"), event.get("payload") or {}
    role, uid, case_id = ctx.get("role"), ctx.get("uid"), ctx.get("case_id")

    if kind == "nav":  # 상단 메뉴 (허용된 메뉴만)
        if payload.get("page") not in ctx.get("pages", ()):
            return False
        state[NAV_KEY] = payload["page"]
        return True
    if kind == "guest_logout":  # Guest의 '로그아웃 →'를 한 번 더 눌렀을 때만 온다
        if role != access.GUEST:
            return False
        if hasattr(state, "clear"):  # 이전 사용자의 선택값이 남지 않게 모두 지운다 (auth_view._sign_out과 같다)
            state.clear()
        else:  # 테스트용 세션 값은 clear가 없고, 위젯 값을 지우면 다음 실행이 깨지므로 이 화면이 만든 값만 지운다
            mine = (PICK_KEY, STEP_KEY, CTX_KEY, REVISION_OPEN_KEY, CHECKED_KEY, "guest_mode")
            for key in [k for k in state.keys() if k in mine or str(k).startswith(PRACTICE_PREFIX)]:
                del state[key]
        return True
    if kind == "step":
        step = payload.get("step")
        if step not in (1, 2, 3) or (step > 1 and not (case_id or _get(state, PICK_KEY))):
            return False
        if role == access.GUEST and step == 1:
            state[NAV_KEY] = EXPLORE_PAGE
        go(state, step)
        return True
    if kind in ("open_case", "case_nav"):
        target = payload.get("case_id")
        if target not in ctx.get("case_ids", ()):
            return False
        open_case(state, target, 2 if kind == "open_case" else int(_get(state, STEP_KEY, 2)))
        return True
    if not case_id:
        return False
    if kind == "memo_save":
        text = payload.get("text", "")
        if role == access.GUEST:
            if text.strip():
                add_practice(state, case_id, text)
            else:
                say(state, "error", "메모를 먼저 적어 주세요")
        else:
            save_memo(state, case_id, uid, role, text, ctx.get("tab"))
        return True
    if kind in ("memo_edit", "memo_delete") and role == access.GUEST:  # Guest는 자기 연습 메모만
        if kind == "memo_edit":
            edit_practice(state, case_id, str(payload.get("memo_id")), payload.get("text", ""))
        else:
            delete_practice(state, case_id, str(payload.get("memo_id")))
        return True
    if kind == "memo_edit":
        edit_memo_text(state, case_id, str(payload.get("memo_id")), uid, role, payload.get("text", ""))
        return True
    if kind == "memo_delete":
        delete_memo(state, case_id, str(payload.get("memo_id")), uid, role)
        return True
    if kind == "memo_jump":
        _jump_memo(state, case_id, str(payload.get("memo_id")), ctx.get("positions", {}))
        return True
    if kind == "llm_check":
        if role == users.REVIEWER:
            set_llm_checked(state, str(payload.get("key")), bool(payload.get("on")))
        return True
    if kind == "public":
        set_public(state, case_id, uid, role, bool(payload.get("on")))
        return True
    if kind == "frame_jump":  # 'LLM 참고 모음'의 보기 ↗, '확인할 점'의 보기 →: 화면이 만든 목록의 번호로만 받는다
        jumps = ctx.get("jumps") or []
        index = payload.get("i")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(jumps):
            return False
        t = jumps[index]
        jump_to(state, case_id, t.get("slice"), t.get("phase"), t.get("algorithm"),
                tab=t.get("tab"), flash=t.get("flash"), params=t.get("params"))
        return True
    if kind == "topup":  # 보완 영상 추가 (등록, 관리 담당자). 파일은 Streamlit 올리기 칸이 들고 있다
        from src.ui import viewer_tools
        viewer_tools._on_topup(uid, ctx.get("case_state") or {"case_id": case_id}, str(ctx.get("train_dir")),
                               f"topup_files_{case_id}")
        message = state.pop(viewer_tools.UPLOAD_MSG_KEY, None) if hasattr(state, "pop") else None
        if message:
            say(state, message[0], message[1].rstrip("."))
        return True
    if kind == "ai_verdict":
        save_ai_verdict(state, case_id, uid, role, str(payload.get("verdict")), payload.get("reason", ""))
        return True
    if kind == "revision_send":
        if run_action(state, case_id, "request_revision", uid, role, reason=payload.get("reason", ""),
                      names=ctx.get("names")):
            state[REVISION_OPEN_KEY] = False
        return True
    if kind == "admin":
        action = payload.get("action")
        if action not in ("assign", "reassign", "reopen"):
            return False
        run_action(state, case_id, action, uid, role, assignee=payload.get("to"), reason=payload.get("reason", ""),
                   names=ctx.get("names"))
        return True
    if kind == "resubmit":
        run_action(state, case_id, "resubmit", uid, role, names=ctx.get("names"))
        return True
    if kind == "decide":
        decide(state, case_id, str(payload.get("action")), uid, role, ctx.get("next_case"))
        return True
    return False
