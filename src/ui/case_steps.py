"""케이스 화면의 3단계: 1 케이스 고르기 → 2 영상 분석 → 3 검토하기.

시안: personal/han/design/ia-redesign.html
- 단계 표시(맨 위)와 이동 줄(맨 아래, "← 이전 · n / 3 · 다음 →")
- 2·3단계 머리글: 가운데 큰 케이스 ID, 같은 줄 ‹ ›로 케이스만 바꾸기, 한 줄 부제목
- 2단계 아래: 보면서 바로 쓰는 메모 칸 (그때의 프레임·처리 설정이 함께 저장된다)
- 3단계: 역할별 이름이 다르다 (검토 담당자 검토하기, 등록 담당자 보완, 관리 담당자 기록, Guest 연습)

단계와 고른 케이스는 세션에 둔다. 2단계 위젯(단면·위상·영상처리)은 3단계에서 그려지지 않으면
값이 지워지므로, 지금 보는 시점을 CTX_KEY에 따로 기억해 두고 돌아올 때 되살린다.
"""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

import streamlit as st

from src.backend import access, users
from src.backend.worklist import masked_names
from src.review import review_page
from src.review.review_memo import describe_processing
from src.ui import help_content, ui_kit
from src.ui.review_data import DICE_NAMES
from src.ui.components import case_events, case_ui

STEP_KEY = case_events.STEP_KEY
PICK_KEY = case_events.PICK_KEY
CTX_KEY = case_events.CTX_KEY          # {"case", "slice", "phase", "algorithm"}
CHECKED_KEY = case_events.CHECKED_KEY
REVISION_OPEN_KEY = case_events.REVISION_OPEN_KEY
UI_CTX_KEY = "case_ui_ctx"    # 컴포넌트 이벤트를 처리할 때 쓰는 값 (역할, 케이스 목록 ...)

STEP3_NAMES = {users.REVIEWER: "검토하기", users.REGISTRAR: "보완", users.ADMIN: "기록", access.GUEST: "연습"}

# 빠른 문구: 진단이 아니라 영상에서 본 것만 (안내문 7쪽: 진단처럼 표현하지 않는다). 시안처럼 열린 탭마다 다르다
TAB_KEYS = ("img", "lv", "ai", "val")   # 영상, 좌심실 기능, AI 분할, 성능 검증
QUICK_BY_TAB = {
    "img": ["전문가 윤곽 확인", "윤곽 일부 불일치", "영상 노이즈 많음", "ED, ES 위상 확인"],
    "lv": ["ED, ES 위상 확인", "단면별 면적 확인", "기저부 단면 면적 다시 볼 것"],
    "ai": ["AI 윤곽과 전문가 윤곽 차이 있음", "기저부 윤곽 차이", "심첨부 윤곽 차이"],
    "val": ["Dice 낮은 단면 다시 볼 것", "기저부 단면 Dice 낮음"],
}
QUICK = QUICK_BY_TAB["img"]

ALGO_LABELS = case_events.ALGO_LABELS
KST = timezone(timedelta(hours=9))
VERDICT_COLORS = {"approve": "#ff999c", "needs_fix": "#ff5a5f", "reject": "hsl(358 58% 40%)"}

_CSS = """
<style>
/* 단계 표시와 머리글은 시안처럼 바로 아래 칸과 붙는다 (Streamlit 칸 사이 16px 상쇄) */
.st-key-ui_steps { margin-top: -16px; }
.st-key-ui_steps, .st-key-ui_head { margin-bottom: -16px; }
/* 컴포넌트가 그리는 곳은 시안 그대로. 여기 CSS는 Streamlit 쪽 칸(제목, 탭, 기록 흐름)에만 쓴다 */
.work-title { font-size: 12px; color: rgba(237,235,232,.42); letter-spacing: .04em; margin: 18px 0 10px; }
.step3-title { font-size: 20px; font-weight: 700; letter-spacing: -0.01em; margin: 4px 0 14px; }
.notice-line { font-size: 13px; color: rgba(237,235,232,.62); padding: 12px 14px; border-left: 2px solid rgba(74,71,66,.75); margin: 6px 0 14px; line-height: 1.6; }
/* 2단계 두 칸 (시안 .stage2: 남는 폭 + 320px, 칸 사이 40px) */
.st-key-stage2 { margin-top: 5px; gap: 40px !important; align-items: flex-start; justify-content: flex-start !important; }
.st-key-stage2 > div:nth-child(1) { flex: 1 1 0 !important; width: auto !important; min-width: 0; }
.st-key-stage2 > div:nth-child(2) { flex: 0 0 320px !important; width: 320px !important; margin-top: 71px; }  /* 탭 줄 높이 + 아래 여백만큼 내려 영상과 같은 줄에서 시작 */
/* 2단계 분석 탭 (시안 .seg): 가운데, 글자 14px, 안쪽 여백 5px 14px, 켜진 탭만 굵게와 짧은 밑줄 */
.st-key-viewer_tabs [role="tablist"] { justify-content: center; gap: 6px; border: 0; box-shadow: none; transform: translateX(180px); }
.st-key-viewer_tabs [role="tablist"]::after, .st-key-viewer_tabs [role="tablist"]::before { display: none; }
.st-key-viewer_tabs [role="tab"] { padding: 5px 14px; font-size: 14px; font-weight: 400; color: rgba(237,235,232,.62); background: none; position: relative; height: auto; }
.st-key-viewer_tabs [role="tab"] p { font-size: 14px; font-weight: 400; color: inherit; margin: 0; }
.st-key-viewer_tabs [role="tab"]:hover { color: rgb(237,235,232); }
.st-key-viewer_tabs [role="tab"][aria-selected="true"] { color: rgb(237,235,232); }
.st-key-viewer_tabs [role="tab"][aria-selected="true"] p { font-weight: 600; }
.st-key-viewer_tabs [role="tab"] .react-aria-SelectionIndicator { display: none; }
.st-key-viewer_tabs [role="tab"][aria-selected="true"]::after { content: ""; position: absolute; left: 14px; right: 14px; bottom: -6px; height: 2px; border-radius: 2px; background: #ff5a5f; }
.st-key-viewer_tabs [role="tabpanel"] { padding-top: 39px; }
.st-key-stage2_tool > div:first-child .work-title { margin-top: 0; }
/* 2단계 오른쪽 위젯 이름표: 시안처럼 13px, 연한 글자 */
.st-key-stage2_tool [data-testid="stWidgetLabel"] p { font-size: 13px; color: rgba(237,235,232,.62); font-weight: 400; }
.st-key-stage2_tool [data-testid="stCaptionContainer"] { font-size: 12px; }
/* 판정 이유 입력 줄 */
.st-key-revision_box button { background: transparent; border: 0; color: #ff999c; font-weight: 700; }
</style>
"""

# 3단계 세 칸 (시안 .rv3: 230px, 가운데, 340px, 칸 사이 44px). 칸 안은 컴포넌트가 그린다
_CSS3 = """
<style>
.st-key-rv3 { gap: 44px !important; align-items: flex-start; }
/* 시안 .rv3는 본문 좌우 여백 40px 바깥까지 쓴다 (1320px) */
.st-key-rv3 { justify-content: flex-start !important; margin: 0 -40px; width: calc(100% + 80px) !important; max-width: none !important; }
.st-key-rv3 > div { min-width: 0; }
.st-key-rv3 > div:nth-child(1) { flex: 0 0 230px !important; width: 230px !important; }
.st-key-rv3 > div:nth-child(2) { flex: 1 1 0 !important; width: auto !important; }
/* 보완 영상 올리는 칸은 시안의 점선 칸처럼 */
.st-key-rv3 [data-testid="stExpander"] { border: 1px dashed rgba(255,255,255,.2); border-radius: 10px; background: transparent; margin-top: 8px; }
.st-key-rv3 [data-testid="stFileUploaderDropzone"] { background: transparent; }
.st-key-rv3 > div:nth-child(3) { flex: 0 0 340px !important; width: 340px !important; }
</style>
"""


def show_msg() -> None:
    """저장·삭제 같은 결과는 시안처럼 작은 알림(toast)으로 잠깐 보여 준다."""
    msg = st.session_state.pop("review_msg", None)
    if msg:
        st.toast(msg[1], icon=None if msg[0] == "success" else ":material/error:")


# ── 상태 ────────────────────────────────────────────
def current_step() -> int:
    return int(st.session_state.get(STEP_KEY, 1))


def go(step: int) -> None:
    case_events.go(st.session_state, step)


def open_case(case_id: str, step: int = 2) -> None:
    """케이스를 고르고 그 단계로 (첫 화면 카드에서 들어올 때)."""
    case_events.open_case(st.session_state, case_id, step)


def step_names(role: str) -> list[str]:
    # 단계 표시의 3단계 이름 (시안 STEP3). 3단계 화면 제목은 STEP3_NAMES
    third = {users.REVIEWER: "검토"}.get(role) or STEP3_NAMES.get(role, "검토")
    return ["둘러보기" if role == access.GUEST else "케이스 고르기", "영상 분석", third]


def configure(*, uid: str | None, role: str, case_ids: list[str], positions: dict | None = None,
              case_id: str | None = None) -> None:
    """이 화면의 컴포넌트가 보낸 이벤트를 처리할 때 쓰는 값. 매번 화면을 그리기 전에 한 번 넣는다."""
    st.session_state[UI_CTX_KEY] = {
        "uid": uid, "role": role, "case_ids": list(case_ids), "positions": dict(positions or {}),
        "case_id": case_id,
    }


def _mount(kind: str, data: dict, key: str, **extra) -> None:
    ctx = {**st.session_state.get(UI_CTX_KEY, {}), **extra}
    case_ui.mount(kind, data, key=key, ctx=ctx)


def _status(status: str | None) -> dict:
    status = status or "received"
    return {"label": ui_kit.STATUS_NAMES.get(status, status),
            "color": ui_kit.STATUS_COLORS.get(status, ui_kit.STATUS_COLORS["received"])}


# ── 단계 표시 · 이동 줄 ─────────────────────────────
def render_steps(step: int, role: str, has_case: bool) -> None:
    st.markdown(_CSS, unsafe_allow_html=True)
    _mount("steps", {"names": step_names(role), "step": step, "hasCase": has_case}, "ui_steps",
           case_id=st.session_state.get(PICK_KEY) if has_case else None)


def render_pager(step: int, role: str, *, decide=None, case_id: str | None = None,
                 next_case: str | None = None) -> None:
    """맨 아래: ← 이전 단계, n / 3, 다음 단계 →. 1단계에서는 그리지 않는다.

    decide: 3단계에서 '다음' 자리에 그릴 판정 버튼 정보 (검토 담당자). decide_buttons가 만든다.
    """
    if step == 1:
        return
    _mount("pager", {"names": step_names(role), "step": step, "decide": decide}, "ui_pager",
           case_id=case_id or st.session_state.get(PICK_KEY), next_case=next_case)


# ── 1단계: 케이스 고르기 ─────────────────────────────
@st.cache_data(show_spinner=False, max_entries=64)
def _series_text(train_dir: str, case_id: str) -> str:
    from src.ui.cine_view import load_case_series

    series = load_case_series(train_dir, case_id)
    if not series:
        return "—"
    return f"단면 {len(series)} × 위상 {len(next(iter(series.values())))}"


def _ef_text(train_dir: str, contour_dir: str, case_id: str) -> str:
    from src.ui import viewer_tools

    try:
        lv = viewer_tools.case_lv(train_dir, case_id, contour_dir)
    except Exception:  # EF를 못 구해도 표는 보여 준다
        return "—"
    return "—" if "error" in lv else f'{lv["ef_pct"]:.1f}%'


def render_pick(states: list[dict], *, names: dict[str, str], train_dir, contour_dir=None,
                role: str = "") -> None:
    rows = []
    for s in states:
        cid = s["case_id"]
        rows.append({
            "id": cid, "group": help_content.case_group(cid) or "—",
            "images": _series_text(str(train_dir), cid),
            "status": _status(s.get("status")),
            "who": ("검토 담당자" if role == access.GUEST and s.get("assignee")
                    else names.get(s.get("assignee"), "—") if s.get("assignee") else "—"),
            "ef": _ef_text(str(train_dir), str(contour_dir), cid) if contour_dir else "—",
        })
    _mount("pick", {"title": "케이스", "rows": rows, "current": st.session_state.get(PICK_KEY)}, "ui_pick")


# ── 머리글 ──────────────────────────────────────────
def todo_text(state: dict, uid: str | None, role: str) -> str:
    status, mine = state.get("status") or "received", state.get("assignee") == uid
    if role == users.REVIEWER and mine:
        return {"assigned": "영상을 보고 메모를 남기면 검토가 시작됩니다",
                "in_review": "메모를 남기고 검토를 완료하세요",
                "revision": "등록 담당자의 보완을 기다리는 중"}.get(status, "")
    if role == users.REGISTRAR:
        return {"revision": "사유를 보고 영상을 보충한 뒤 재제출하세요",
                "received": "영상이 제대로 들어갔는지 확인하세요"}.get(status, "")
    if role == users.ADMIN:
        return {"received": "배정 화면에서 검토 담당자를 정하세요",
                "revision": "등록 담당자의 보완을 기다리는 중"}.get(status, "")
    if role == access.GUEST:
        return "영상과 공식 메모를 보고 연습 메모를 남겨 보세요"
    return ""


def render_header(case_id: str, state: dict, order: list[str], *, slice_count: int, phase_count: int,
                  role: str, uid: str | None, names: dict[str, str]) -> None:
    idx = order.index(case_id) if case_id in order else -1
    assignee = state.get("assignee")
    who = ("검토 담당자" if role == access.GUEST else names.get(assignee, assignee[:8])) if assignee else "미배정"
    group = help_content.case_group(case_id) or ""
    _mount("head", {
        "caseId": case_id,
        "prevId": order[idx - 1] if idx > 0 else None,
        "nextId": order[idx + 1] if 0 <= idx < len(order) - 1 else None,
        "pos": f"{idx + 1} / {len(order)}" if idx >= 0 else "",
        "meta": f"{group}  cine MRI  단면 {slice_count} × 위상 {phase_count}, 담당 {who}",
        "status": _status(state.get("status")),
        "todo": todo_text(state, uid, role),
    }, "ui_head")


# ── 메모 목록 (2·3단계 공통) ─────────────────────────
def frame_index(series: dict) -> dict[str, tuple[int, int]]:
    """DICOM 파일 이름(stem) → (단면, 위상)."""
    return {frame.path.stem: (slice_no, frame.phase) for slice_no, frames in series.items() for frame in frames}


def _when(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone(KST).strftime("%m-%d %H:%M")
    except (TypeError, ValueError):
        return ""


def memo_items(memos: list[dict], *, positions: dict, names: dict[str, str], uid: str | None,
               role: str, can_edit: bool, hide_ai: bool = False) -> list[dict]:
    """메모를 화면에 보낼 모양으로: 새 것부터, 'commented by 누구 at 언제', 시점, 내 메모만 수정·삭제."""
    shown = sorted((m for m in memos if not (hide_ai and m.get("ai"))), key=lambda m: m.get("at", ""), reverse=True)
    masked = masked_names(m.get("by") for m in shown) if role == access.GUEST else {}
    items = []
    for m in shown:
        p = m.get("processing") or {}
        pos = positions.get(str(p.get("frame"))) if p.get("frame") else None
        where = None
        if pos:
            where = f"단면 {pos[0]}, 위상 {pos[1]}"
            if p.get("algorithm") not in (None, "original"):
                where += f", {describe_processing(m).split(' · ')[0]}"
        ai = m.get("ai")
        text = m.get("text", "")
        if ai and text.startswith("[AI "):  # 저장된 글의 "[AI 승인] " 머리말은 판정 표시로 따로 보인다
            text = text.split("] ", 1)[-1]
        items.append({
            "id": m.get("memo_id", ""), "text": text, "edited": bool(m.get("edits")),
            "by": masked.get(m.get("by"), "검토 담당자") if role == access.GUEST
            else names.get(m.get("by"), (m.get("by") or "")[:8]),
            "at": _when(m.get("at")), "where": where,
            "own": bool(can_edit and uid and m.get("by") == uid),
            "ai": {"label": review_page.AI_VERDICTS.get(ai.get("verdict"), ""),
                   "color": VERDICT_COLORS.get(ai.get("verdict"), "#ff999c"),
                   "dice": ", ".join(f"{DICE_NAMES.get(k, k)} Dice {v:.2f}" for k, v in (ai.get("metrics") or {}).items())}
            if ai else None,
        })
    return items


def practice_items(case_id: str) -> list[dict]:
    """Guest 연습 메모 (새 것부터). 내 메모라 고치고 지울 수 있다."""
    stored = st.session_state.get(case_events.PRACTICE_PREFIX + case_id, [])
    return [{"id": case_events.practice_id(i, m), "text": m["text"], "edited": bool(m.get("edited")),
             "by": "연습 메모", "at": _when(m["at"]), "where": None, "own": True, "ai": None, "practice": True}
            for i, m in reversed(list(enumerate(stored)))]


def render_memos(case_id: str, memos: list[dict], *, positions: dict, names: dict[str, str],
                 uid: str | None, role: str, can_edit: bool, title: str = "메모", hide_ai: bool = False,
                 key: str = "ui_memos", narrow: bool = True, plain: bool = True, note: str = "") -> None:
    _mount("memos", {
        "title": title, "note": note, "writable": False, "narrow": narrow, "plain": plain,
        "items": memo_items(memos, positions=positions, names=names, uid=uid, role=role,
                            can_edit=can_edit, hide_ai=hide_ai),
    }, key, case_id=case_id)


# ── 2단계 아래: 보면서 쓰는 메모 ───────────────────────
def render_memo_strip(case_id: str, *, store, user, role: str, positions: dict, names: dict[str, str],
                      tab: str = "img") -> None:
    if role == access.GUEST:
        _mount("memos", {
            "title": "연습 메모", "note": "(이 접속 동안만)", "writable": True, "quick": QUICK_BY_TAB.get(tab, QUICK),
            "placeholder": "직접 소견을 적어 보세요 (Enter로 남기기)", "saveLabel": "연습 메모 남기기",
            "items": practice_items(case_id),
        }, "ui_strip", case_id=case_id)
        return
    try:
        case = store.get_case(case_id)
        memos = store.list_memos(case_id)
    except Exception as error:  # 저장소 오류가 있어도 영상 보기는 계속한다
        st.caption(str(error))
        return
    if role == users.REGISTRAR and case.get("status") != "completed":
        return  # 등록 담당자는 검토 완료 케이스의 메모만 본다
    write = role == users.REVIEWER and review_page._can_write(case, user.uid, role)
    show_msg()
    _mount("memos", {
        "title": "메모", "note": "" if write else "(읽기 전용)", "writable": write, "quick": QUICK_BY_TAB.get(tab, QUICK),
        "placeholder": "보면서 소견을 적고 Enter", "saveLabel": "저장하기",
        "items": memo_items(memos, positions=positions, names=names, uid=user.uid, role=role,
                            can_edit=role == users.REVIEWER),
    }, "ui_strip", case_id=case_id)


# ── 3단계: 검토하기 · 보완 · 기록 · 연습 ───────────────
def decide_buttons(case_id: str, case: dict, memos: list[dict], user, role: str):
    """검토 담당자의 판정 버튼 정보(아래 이동 줄의 '다음' 자리). 그릴 것이 없으면 None."""
    if role != users.REVIEWER or case.get("assignee") != user.uid or case.get("status") not in ("assigned", "in_review"):
        return None
    return {"canComplete": bool(memos) and case.get("status") == "in_review",
            "canRevision": case.get("status") == "in_review",
            "hint": "" if memos else "메모를 하나 이상 남긴 뒤 검토를 끝냅니다."}


def _data_url(image) -> str | None:
    """영상 한 장(numpy)을 화면에 바로 쓸 수 있는 JPEG 주소로."""
    import base64
    import io

    import numpy as np
    from PIL import Image

    try:
        arr = np.asarray(image, dtype=np.float32)
        if arr.size and arr.max() <= 1.0:
            arr = arr * 255
        buf = io.BytesIO()
        Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("L").save(buf, "JPEG", quality=88)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return None


def _ai_view(case_id: str, role: str, user) -> tuple[dict | None, dict | None]:
    """2단계에서 마지막으로 돌린 AI 분할 결과 (판정 칸에 쓴다). 없으면 (None, None)."""
    last = st.session_state.get("last_ai")
    if role != users.REVIEWER or not last or last.get("case_id") != case_id:
        return None, None
    from src.review.review_ai import ai_result_from_comparison

    ai = ai_result_from_comparison(case_id, last["frame"], last["model"], last["metrics"])
    st.session_state[case_events.AI_RESULT_KEY] = ai  # 판정 저장 이벤트가 이 값을 쓴다
    ctx = st.session_state.get(CTX_KEY) or {}
    where = f"단면 {ctx['slice']}, 위상 {ctx['phase']}" if ctx.get("case") == case_id and ctx.get("slice") else "마지막으로 본 프레임"
    return ai, {"where": where}


def render_review_step(case_id: str, state: dict, *, store, user, role: str, positions: dict,
                       names: dict[str, str], snapshot, snapshot_caption: str, back_label: str,
                       case_states: dict, ef: str, train_dir) -> None:
    """3단계 화면 (시안 .rv3): 왼쪽 해당 영상과 Guest 공개, 가운데 역할별 검토 내용, 오른쪽 이력과 리포트."""
    from src.ui import review_data, viewer_tools

    try:
        case = store.get_case(case_id)
        memos = store.list_memos(case_id)
        history = store.list_history(case_id)
    except Exception as error:
        st.error(str(error))
        return
    if role != access.GUEST:
        review_page._load_names(user)
    names = {} if role == access.GUEST else st.session_state.get("review_names", names)
    uid = user.uid

    # 가운데에 보낼 메모 (Guest는 AI 판정 메모를 못 본다)
    hide_ai = role == access.GUEST
    can_edit = role == users.REVIEWER and case.get("assignee") == uid and case.get("status") in ("assigned", "in_review")
    items = memo_items(memos, positions=positions, names=names, uid=uid, role=role, can_edit=can_edit, hide_ai=hide_ai)
    llm_points = []
    if role in (users.REVIEWER, users.ADMIN):
        try:
            from src.ui.llm_tab_view import case_check_points
            llm_points = case_check_points(uid, case_id) if uid else []
        except ImportError:
            llm_points = []
    ai, view = _ai_view(case_id, role, user)
    writable = can_edit and review_page._can_write(case, uid, role)
    practice = practice_items(case_id)
    if role == access.GUEST and not access.can_view_case(state, None, access.GUEST):
        st.info("검토가 끝나고 공개된 케이스만 볼 수 있습니다.")
        return
    center = review_data.center_data(
        case=case, memos_items=items, role=role, uid=uid, history=history, names=names, llm_points=llm_points,
        checked=st.session_state.get(case_events.CHECKED_KEY, {}), case_id=case_id, memos=memos,
        verdict=review_data.verdict_block(ai, view, writable) if role == users.REVIEWER else None,
        revision_open=bool(st.session_state.get(REVISION_OPEN_KEY)),
        practice_items=practice, official_items=items)

    side = {"hist": review_data.history_rows(history, names, role)}
    if role != access.GUEST:
        hidden = role == users.REGISTRAR and case.get("status") != "completed"
        side["report"] = ({"hidden": True} if hidden else review_data.report_data(
            case, memos, history, ef=ef, generated_by=review_page._name(uid)))
    if role == users.ADMIN:
        try:
            reviewers = [(r, review_page._name(r)) for r in review_page.list_reviewers()]
        except Exception:
            reviewers = []
        side["admin"] = review_data.admin_data(
            case, reviewers=reviewers, loads=review_data.reviewer_loads(case_states), names=names)

    st.markdown(_CSS3, unsafe_allow_html=True)
    with st.container(key="rv3", horizontal=True):
        left, mid, right = st.container(key="rv3_l"), st.container(key="rv3_m"), st.container(key="rv3_r")
    with left:
        _mount("rv_left", review_data.left_data(_data_url(snapshot) if snapshot is not None else None,
                                                 snapshot_caption, case, uid=uid, role=role, back_label=back_label),
               "ui_rv_left", case_id=case_id)
    with mid:
        show_msg()
        blocks = center["blocks"]
        cut = next((i for i, b in enumerate(blocks) if b["t"] == "slot"), None)
        first = blocks if cut is None else blocks[:cut]
        _mount("rv_center", {**center, "blocks": first, "narrow": True}, "ui_rv_center", case_id=case_id)
        if cut is not None or role == users.ADMIN:
            # 보완 영상 올리는 칸 (파일 올리기는 Streamlit 위젯): 시안의 점선 칸 자리
            viewer_tools.render_case_requests(case_id, case, store=store, user=user, role=role, names=names,
                                              train_dir=train_dir, show_request=False)
        if cut is not None and blocks[cut + 1:]:
            _mount("rv_center", {"title": "", "blocks": blocks[cut + 1:], "narrow": True}, "ui_rv_center_b",
                   case_id=case_id)
    with right:
        _mount("rv_side", {**side, "narrow": True}, "ui_rv_side", case_id=case_id)
