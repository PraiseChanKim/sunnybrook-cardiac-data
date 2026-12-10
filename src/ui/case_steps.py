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
from src.ui.components import case_events, case_ui

STEP_KEY = case_events.STEP_KEY
PICK_KEY = case_events.PICK_KEY
CTX_KEY = case_events.CTX_KEY          # {"case", "slice", "phase", "algorithm"}
CHECKED_KEY = "llm_checked"   # LLM 참고 모음에서 '확인함' 표시한 항목 (이 접속 동안만)
REVISION_OPEN_KEY = case_events.REVISION_OPEN_KEY
UI_CTX_KEY = "case_ui_ctx"    # 컴포넌트 이벤트를 처리할 때 쓰는 값 (역할, 케이스 목록 ...)

STEP3_NAMES = {users.REVIEWER: "검토하기", users.REGISTRAR: "보완", users.ADMIN: "기록", access.GUEST: "연습"}

# 빠른 문구: 진단이 아니라 영상에서 본 것만 (안내문 7쪽: 진단처럼 표현하지 않는다)
QUICK = ["전문가 윤곽 확인", "윤곽 일부 불일치", "영상 노이즈 많음", "ED, ES 위상 확인",
         "AI 윤곽과 전문가 윤곽 차이 있음", "Dice 낮은 단면 다시 볼 것"]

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
/* 2단계 분석 탭: 가운데, 점·구분선 없이 밑줄만, 아래는 여백 */
.st-key-viewer_tabs [data-baseweb="tab-list"] { justify-content: center; gap: 22px; }
.st-key-viewer_tabs [data-baseweb="tab-border"] { display: none; }
.st-key-viewer_tabs [data-baseweb="tab-highlight"] { background: #ff5a5f; }
.st-key-viewer_tabs [data-baseweb="tab-panel"] { padding-top: 26px; }
/* 판정 이유 입력 줄 */
.st-key-revision_box button { background: transparent; border: 0; color: #ff999c; font-weight: 700; }
/* 관리 담당자 기록: 진행 흐름 */
.flow { display: flex; align-items: flex-start; margin: 8px 0 4px; }
.flow .node { display: flex; flex-direction: column; align-items: center; min-width: 76px; text-align: center; }
.flow .node i { width: 12px; height: 12px; border-radius: 50%; background: #ff999c; }
.flow .node.wait i { background: transparent; border: 2px solid rgba(237,235,232,.42); }
.flow .node b { font-size: 13px; margin-top: 6px; } .flow .node.wait b { opacity: .45; font-weight: 500; }
.flow .node small { font-size: 11px; opacity: .45; }
.flow .gap { flex: 1; position: relative; height: 12px; margin: 0 -22px; }
.flow .gap::before { content: ""; position: absolute; left: 22px; right: 22px; top: 5px; height: 2px; background: rgba(255,153,156,.45); }
.flow .gap.slow::before { background: #ff5a5f; }
.flow .gap.wait::before { background: repeating-linear-gradient(90deg, rgba(237,235,232,.42) 0 4px, transparent 4px 8px); }
.flow .gap span { position: absolute; left: 0; right: 0; top: -16px; text-align: center; font-size: 11px; opacity: .62; }
.flow .gap.slow span { color: #ff5a5f; opacity: 1; font-weight: 600; }
.flag { padding: 8px 0 8px 12px; border-left: 2px solid hsl(358 58% 40%); margin-bottom: 8px; font-size: 14px; }
.flag span { opacity: .62; font-size: 13px; margin-left: 10px; }
</style>
"""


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
        items.append({
            "id": m.get("memo_id", ""), "text": m.get("text", ""), "edited": bool(m.get("edits")),
            "by": masked.get(m.get("by"), "검토 담당자") if role == access.GUEST
            else names.get(m.get("by"), (m.get("by") or "")[:8]),
            "at": _when(m.get("at")), "where": where,
            "own": bool(can_edit and uid and m.get("by") == uid),
            "ai": {"label": review_page.AI_VERDICTS.get(ai.get("verdict"), ""),
                   "color": VERDICT_COLORS.get(ai.get("verdict"), "#ff999c")} if ai else None,
        })
    return items


def render_memos(case_id: str, memos: list[dict], *, positions: dict, names: dict[str, str],
                 uid: str | None, role: str, can_edit: bool, title: str = "메모", hide_ai: bool = False,
                 key: str = "ui_memos", narrow: bool = True, plain: bool = True, note: str = "") -> None:
    _mount("memos", {
        "title": title, "note": note, "writable": False, "narrow": narrow, "plain": plain,
        "items": memo_items(memos, positions=positions, names=names, uid=uid, role=role,
                            can_edit=can_edit, hide_ai=hide_ai),
    }, key, case_id=case_id)


# ── 2단계 아래: 보면서 쓰는 메모 ───────────────────────
def render_memo_strip(case_id: str, *, store, user, role: str, positions: dict, names: dict[str, str]) -> None:
    if role == access.GUEST:
        practice = [{**m, "memo_id": f"practice_{i}", "by": "guest"} for i, m in enumerate(
            st.session_state.get(case_events.PRACTICE_PREFIX + case_id, []))]
        _mount("memos", {
            "title": "연습 메모", "note": "(이 접속 동안만)", "writable": True, "quick": QUICK,
            "placeholder": "직접 소견을 적어 보세요 (Enter로 남기기)", "saveLabel": "연습 메모 남기기",
            "items": [{"id": m["memo_id"], "text": m["text"], "edited": False, "by": "연습 메모",
                       "at": _when(m["at"]), "where": None, "own": False, "ai": None, "practice": True}
                      for m in reversed(practice)],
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
    review_page._show_msg()
    _mount("memos", {
        "title": "메모", "note": "" if write else "(읽기 전용)", "writable": write, "quick": QUICK,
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


def _span(minutes: float) -> str:
    m = int(minutes)
    return f"{round(m / 1440)}일" if m >= 1440 else (f"{m // 60}시간" + (f" {m % 60}분" if m % 60 else "") if m >= 60 else f"{m}분")


def _admin_record(case: dict, history: list[dict], memos: list[dict]) -> None:
    """관리 담당자 '기록': 진행 흐름(단계마다 시각, 사이 걸린 시간, 가장 오래 걸린 구간 강조)과 확인할 점."""
    from datetime import datetime

    from src.backend import case_timeline

    steps = sorted((h for h in history if h.get("action") not in ("publish", "unpublish")),
                   key=lambda h: h.get("at") or "")
    rows = list(reversed(case_timeline.timeline(steps, {}, mask=False)))  # 오래된 것부터
    nodes = []
    for h, row in zip(steps, rows):
        try:
            nodes.append((row["action_label"], row["at"][5:], datetime.fromisoformat(h.get("at"))))
        except (TypeError, ValueError):
            continue
    nxt = {"received": "배정", "assigned": "검토 시작", "in_review": "검토 완료", "revision": "재제출"}.get(case.get("status"))
    gaps = [(b[2] - a[2]).total_seconds() / 60 for a, b in zip(nodes, nodes[1:])]
    slow = gaps.index(max(gaps)) if len(gaps) > 1 else -1
    html_parts = []
    for k, (label, when, _) in enumerate(nodes):
        if k:
            html_parts.append(f'<div class="gap {"slow" if k - 1 == slow else ""}"><span>{_span(gaps[k - 1])}</span></div>')
        html_parts.append(f'<div class="node"><i></i><b>{html.escape(label)}</b><small>{when}</small></div>')
    if nxt:
        if nodes:
            html_parts.append('<div class="gap wait"><span>진행 중</span></div>')
        html_parts.append(f'<div class="node wait"><i></i><b>{nxt}</b><small>대기</small></div>')
    st.markdown('<div class="work-title">진행 흐름</div><div class="flow">' + "".join(html_parts) + "</div>",
                unsafe_allow_html=True)
    flags = []
    request = case_timeline.latest_revision_request(history)
    if request:
        flags.append(("재검토 요청이 있었습니다", request.get("reason", "")))
    if case.get("status") in ("in_review", "completed") and not memos:
        flags.append(("검토 메모가 없습니다", ""))
    st.markdown('<div class="work-title">확인할 점</div>', unsafe_allow_html=True)
    if flags:
        st.markdown("".join(f'<div class="flag"><b>{html.escape(t)}</b><span>{html.escape(d)}</span></div>'
                            for t, d in flags), unsafe_allow_html=True)
    else:
        st.caption("눈에 띄는 문제가 없습니다.")


def _llm_digest(case_id: str, uid: str | None, role: str) -> None:
    """LLM 참고 모음: 받은 LLM 설명의 '확인해 볼 것'을 모아 체크 (종합은 LLM이 아니라 앱이 한다)."""
    try:
        from src.ui.llm_tab_view import case_check_points
    except ImportError:
        return
    points = case_check_points(uid, case_id) if uid else []
    st.markdown('<div class="work-title">LLM 참고 모음</div>', unsafe_allow_html=True)
    if not points:
        st.caption("받은 LLM 설명이 없습니다. 2단계의 영상, AI 분할, 성능 검증 탭에서 받을 수 있습니다.")
        return
    checked = st.session_state.setdefault(CHECKED_KEY, {})
    done = 0
    for i, p in enumerate(points):
        key = f"{case_id}|{p['text']}"
        value = st.checkbox(f"{p['text']}  ({p['kind']}, {p['where']})", value=checked.get(key, False),
                            key=f"llm_pt_{i}_{ui_kit.safe_key(case_id)}", disabled=role != users.REVIEWER)
        checked[key] = value
        done += value
    st.caption(f"설명에서 모은 확인해 볼 것 {len(points)}개 중 {done}개 확인 (판정이 아니라 놓친 곳이 없는지 보는 표시)")


def render_review_step(case_id: str, state: dict, *, store, user, role: str, positions: dict,
                       names: dict[str, str], snapshot, snapshot_caption: str, back_label: str,
                       render_side, render_left_extra) -> None:
    """3단계 화면. render_side(): 오른쪽 이력·리포트, render_left_extra(): 왼쪽 공개 토글·보완."""
    left, center, right = st.columns([2.3, 5.2, 3], gap="large")
    with left:
        st.markdown('<div class="work-title">해당 영상</div>', unsafe_allow_html=True)
        if snapshot is not None:
            st.image(snapshot, use_container_width=True)
        st.caption(snapshot_caption)
        st.button(f"← {back_label}", key="snap_back", type="tertiary", on_click=go, args=(2,))
        render_left_extra()
    with right:
        render_side()
    with center:
        st.markdown(f'<div class="step3-title">{STEP3_NAMES.get(role, "검토")}</div>', unsafe_allow_html=True)
        if role == access.GUEST:
            _render_guest_step(case_id, state, store=store, positions=positions)
            return
        try:
            case = store.get_case(case_id)
            memos = store.list_memos(case_id)
        except Exception as error:
            st.error(str(error))
            return
        review_page._load_names(user)
        review_page._show_msg()
        if role == users.ADMIN:
            try:
                _admin_record(case, store.list_history(case_id), memos)
            except Exception as error:  # 기록을 못 읽어도 나머지는 보여 준다
                st.caption(str(error))
        if role in (users.REVIEWER, users.ADMIN):
            _llm_digest(case_id, user.uid, role)
        if role == users.REGISTRAR and case.get("status") != "completed":
            st.caption("검토 중인 케이스의 메모는 검토가 끝나면 볼 수 있습니다. 등록 담당자는 영상 확인과 보완만 합니다.")
        else:
            render_memos(case_id, memos, positions=positions, names=names, uid=user.uid, role=role,
                         can_edit=role == users.REVIEWER, title="메모" if role == users.REVIEWER else "검토 메모 (읽기 전용)",
                         key="ui_memos_review")
        if role == users.REVIEWER:
            last = st.session_state.get("last_ai")
            if last and last.get("case_id") == case_id:
                review_page.render_ai_verdict(case_id, last["frame"], last["model"], last["metrics"], user, role)
            else:
                st.markdown('<div class="work-title">AI 분할 결과 판정</div>', unsafe_allow_html=True)
                st.caption("2단계 AI 분할 탭에서 AI 분석을 실행하면 여기서 그 프레임의 결과를 판정할 수 있습니다.")
            if st.session_state.get(REVISION_OPEN_KEY):
                with st.container(key="revision_box"):
                    st.text_input("재검토 요청 사유", key="review_reason",
                                  placeholder="등록 담당자에게 보낼 사유 (예: 기저부 위상 3~6이 흐립니다)")
                    st.button("재검토 요청 보내기", key="revision_send", type="tertiary",
                              on_click=review_page._on_action, args=(case_id, "request_revision", user.uid, role))
        if role in (users.ADMIN, users.REGISTRAR):
            # 관리: 배정 · 담당자 변경 · 다시 열기 / 등록 담당자: 재제출 (상태에 맞는 것만)
            st.markdown(f'<div class="work-title">{"관리" if role == users.ADMIN else "보완"}</div>',
                        unsafe_allow_html=True)
            review_page._action_buttons(case, user.uid, role, key="step3")


def _render_guest_step(case_id: str, state: dict, *, store, positions: dict) -> None:
    """Guest 3단계 연습: 왼쪽 공식 메모(읽기 전용, 이름은 가림), 오른쪽 내 연습 메모."""
    if not access.can_view_case(state, None, access.GUEST):
        st.info("검토가 끝나고 공개된 케이스만 볼 수 있습니다.")
        return
    try:
        memos = store.list_memos(case_id)
    except Exception as error:
        st.error(str(error))
        memos = []
    memos = [m for m in memos if not m.get("ai")]  # AI 분할 결과 판정은 담당자끼리의 기록 (Guest에게는 숨김)
    left, right = st.columns(2, gap="large")
    with left:
        render_memos(case_id, memos, positions=positions, names={}, uid=None, role=access.GUEST,
                     can_edit=False, title="공식 메모", note="(담당자 이름은 가립니다)", key="ui_memos_official")
    with right:
        practice = [{"memo_id": f"practice_{i}", "text": m["text"], "at": m["at"], "by": "guest"}
                    for i, m in enumerate(st.session_state.get(case_events.PRACTICE_PREFIX + case_id, []))]
        _mount("memos", {
            "title": "내 연습 메모", "note": "", "writable": False, "narrow": True, "plain": True,
            "emptyText": "아직 없습니다. 영상 분석에서 보면서 적어 보세요.",
            "items": [{"id": m["memo_id"], "text": m["text"], "edited": False, "by": "연습 메모",
                       "at": _when(m["at"]), "where": None, "own": False, "ai": None} for m in reversed(practice)],
        }, "ui_memos_practice", case_id=case_id)
