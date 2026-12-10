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

import streamlit as st

from src.backend import access, users
from src.review import review_page
from src.review.review_memo import describe_processing
from src.ui import help_content, ui_kit
from src.ui.layout import NAV_KEY

STEP_KEY = "case_step"
PICK_KEY = "case_pick"
CTX_KEY = "view_ctx"          # {"case", "slice", "phase", "algorithm"}
EDIT_OPEN_KEY = "memo_edit_open"
CHECKED_KEY = "llm_checked"   # LLM 참고 모음에서 '확인함' 표시한 항목 (이 접속 동안만)
REVISION_OPEN_KEY = "revision_open"

STEP3_NAMES = {users.REVIEWER: "검토하기", users.REGISTRAR: "보완", users.ADMIN: "기록", access.GUEST: "연습"}

# 빠른 문구: 진단이 아니라 영상에서 본 것만 (안내문 7쪽: 진단처럼 표현하지 않는다)
QUICK = ["전문가 윤곽 확인", "윤곽 일부 불일치", "영상 노이즈 많음", "ED, ES 위상 확인",
         "AI 윤곽과 전문가 윤곽 차이 있음", "Dice 낮은 단면 다시 볼 것"]

ALGO_LABELS = {"clahe": "CLAHE", "gaussian_blur": "Gaussian Blur", "canny": "Canny Edge", "original": "Original"}

_CSS = """
<style>
/* 단계 표시 */
.st-key-case_steps { justify-content: center; margin: 6px 0 2px; }
.st-key-case_steps button { border: 0; background: transparent; padding: 2px 4px; min-height: 0; }
.st-key-case_steps button p { font-size: 14px; opacity: .45; }
.st-key-case_steps [class*="st-key-step_on_"] button p { opacity: 1; font-weight: 700; }
.st-key-case_steps [class*="st-key-step_done_"] button p { opacity: .75; color: #ff999c; }
/* 1단계 표: 시안처럼 가운데에 조금 좁게 */
.st-key-pick_head, [class*="st-key-pick_rows_"] { max-width: 1040px; margin-left: auto; margin-right: auto; }
/* 1단계 찾기 칸: 밑줄만 */
.st-key-pick_query { max-width: 360px; margin: 0 auto; }
.st-key-pick_query input { text-align: center; background: transparent; }
.step-line { width: 56px; height: 1px; background: rgba(74,71,66,.75); margin-top: 12px; }
/* 머리글 */
.case-title { text-align: center; font-size: 32px; font-weight: 700; letter-spacing: -0.01em; line-height: 1.2; }
.case-pos { text-align: center; font-size: 12px; opacity: .45; margin-top: 2px; }
.case-line { text-align: center; font-size: 14px; opacity: .85; margin: 6px 0 18px; }
.case-line .sep { display: inline-block; width: 1px; height: 12px; background: rgba(74,71,66,.9); margin: 0 12px; vertical-align: -1px; }
.case-line .meta { opacity: .7; white-space: pre; }
.st-key-case_nav { justify-content: center; align-items: center; }
.st-key-case_nav button { border: 0; background: transparent; color: #ff999c; font-size: 20px; }
/* 아래 이동 줄 */
.st-key-case_pager { justify-content: center; align-items: center; margin-top: 28px; }
.st-key-case_pager button { border: 0; background: transparent; }
.st-key-case_pager button p { color: #ff999c; font-weight: 600; font-size: 15px; }
.st-key-case_pager .st-key-pager_minor button p { color: rgba(237,235,232,.62); }
.pager-pos { opacity: .6; font-size: 15px; padding: 0 10px; font-variant-numeric: tabular-nums; }
/* 메모 줄 */
.memo-row { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: baseline; padding: 10px 0 2px; font-size: 14px; }
.memo-row .txt { flex-basis: 100%; }
.memo-row .by { font-size: 12px; opacity: .5; }
.memo-row .by b { opacity: 1; }
.memo-row .ai { font-size: 12px; font-weight: 700; color: #ff5a5f; margin-right: 6px; }
.work-title { font-size: 12px; opacity: .5; letter-spacing: .04em; margin: 18px 0 6px; }
.step3-title { font-size: 20px; font-weight: 700; margin: 4px 0 6px; }
/* 2단계 분석 탭: 가운데, 점·구분선 없이 밑줄만, 아래는 여백 */
.st-key-viewer_tabs [data-baseweb="tab-list"] { justify-content: center; gap: 22px; }
.st-key-viewer_tabs [data-baseweb="tab-border"] { display: none; }
.st-key-viewer_tabs [data-baseweb="tab-highlight"] { background: #ff5a5f; }
.st-key-viewer_tabs [data-baseweb="tab-panel"] { padding-top: 26px; }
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
    st.session_state[STEP_KEY] = step


def open_case(case_id: str, step: int = 2) -> None:
    """버튼 콜백: 케이스를 고르고 그 단계로."""
    if st.session_state.get(PICK_KEY) != case_id:
        st.session_state.pop(CTX_KEY, None)
    st.session_state[PICK_KEY] = case_id
    st.session_state[STEP_KEY] = step


def _to_explore() -> None:
    st.session_state[NAV_KEY] = "둘러보기"
    st.session_state[STEP_KEY] = 1


def step_names(role: str) -> list[str]:
    return ["둘러보기" if role == access.GUEST else "케이스 고르기", "영상 분석", STEP3_NAMES.get(role, "검토")]


# ── 단계 표시 · 이동 줄 ─────────────────────────────
def render_steps(step: int, role: str, has_case: bool) -> None:
    st.markdown(_CSS, unsafe_allow_html=True)
    names = step_names(role)
    with st.container(key="case_steps", horizontal=True, horizontal_alignment="center", gap="small"):
        for i, name in enumerate(names, start=1):
            if i > 1:
                st.markdown('<div class="step-line"></div>', unsafe_allow_html=True)
            state = "on" if i == step else ("done" if i < step else "todo")
            mark = "✓" if i < step else str(i)
            with st.container(key=f"step_{state}_{i}", width="content"):
                if role == access.GUEST and i == 1:
                    st.button(f"{mark}  {name}", key=f"step_btn_{i}", on_click=_to_explore)
                else:
                    st.button(f"{mark}  {name}", key=f"step_btn_{i}", on_click=go, args=(i,),
                              disabled=i > 1 and not has_case)


def render_pager(step: int, role: str, *, decide=None) -> None:
    """맨 아래: ← 이전 단계 · n / 3 · 다음 단계 →. 1단계에서는 그리지 않는다.

    decide: 3단계에서 '다음' 자리에 그릴 판정 버튼 함수 (검토 담당자)
    """
    if step == 1:
        return
    names = step_names(role)
    with st.container(key="case_pager", horizontal=True, horizontal_alignment="center",
                      vertical_alignment="center", gap="small"):
        if role == access.GUEST and step == 2:
            st.button(f"← {names[0]}", key="pager_prev", on_click=_to_explore)
        else:
            st.button(f"← {names[step - 2]}", key="pager_prev", on_click=go, args=(step - 1,))
        st.markdown(f'<span class="pager-pos">{step} / 3</span>', unsafe_allow_html=True)
        if step < 3:
            st.button(f"{names[step]} →", key="pager_next", on_click=go, args=(step + 1,))
        elif decide is not None:
            decide()


# ── 1단계: 케이스 고르기 ─────────────────────────────
def render_pick(states: list[dict], *, names: dict[str, str], train_dir) -> None:
    from src.ui.assign_view import image_count

    ui_kit.hero("케이스")
    keyword = st.text_input("케이스 찾기", placeholder="케이스 ID 또는 환자 그룹으로 찾기",
                            label_visibility="collapsed", key="pick_query")
    word = (keyword or "").strip().lower()
    rows = [s for s in states
            if not word or word in s["case_id"].lower() or word in (help_content.case_group(s["case_id"]) or "")]
    if not rows:
        ui_kit.empty("찾는 케이스가 없습니다." if word else "볼 수 있는 케이스가 없습니다.")
        return
    columns = [
        ui_kit.Column("케이스", 2.0, lambda r: html.escape(r["case_id"]), "id"),
        ui_kit.Column("환자 그룹", 2.2, lambda r: help_content.case_group(r["case_id"]) or "—", "sub"),
        ui_kit.Column("영상", 1.4, lambda r: f'{image_count(str(train_dir), r["case_id"])}장', "sub"),
        ui_kit.Column("상태", 1.6, lambda r: ui_kit.status_html(r.get("status"))),
        ui_kit.Column("담당", 1.6, lambda r: html.escape(names.get(r.get("assignee"), "—") if r.get("assignee") else "—"), "sub"),
    ]
    ui_kit.table("pick", "all", [{**r, "id": r["case_id"]} for r in rows], columns,
                 selectable=False, on_open=open_case)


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
        return {"received": "검토 담당자를 정하세요", "revision": "등록 담당자의 보완을 기다리는 중"}.get(status, "")
    if role == access.GUEST:
        return "영상과 공식 메모를 보고 연습 메모를 남겨 보세요"
    return ""


def render_header(case_id: str, state: dict, order: list[str], *, slice_count: int, phase_count: int,
                  role: str, uid: str | None, names: dict[str, str]) -> None:
    idx = order.index(case_id) if case_id in order else -1
    with st.container(key="case_nav", horizontal=True, horizontal_alignment="center",
                      vertical_alignment="center", gap="medium"):
        st.button("‹", key="case_prev", disabled=idx <= 0,
                  on_click=open_case, args=(order[idx - 1] if idx > 0 else case_id, current_step()))
        st.markdown(f'<div class="case-title">{html.escape(case_id)}</div>', unsafe_allow_html=True)
        st.button("›", key="case_next", disabled=idx < 0 or idx >= len(order) - 1,
                  on_click=open_case, args=(order[idx + 1] if 0 <= idx < len(order) - 1 else case_id, current_step()))
    assignee = state.get("assignee")
    who = ("검토 담당자" if role == access.GUEST else names.get(assignee, assignee[:8])) if assignee else "미배정"
    group = help_content.case_group(case_id) or ""
    meta = f"{group}  cine MRI  단면 {slice_count} × 위상 {phase_count}, 담당 {who}"
    todo = todo_text(state, uid, role)
    st.markdown(
        (f'<div class="case-pos">{idx + 1} / {len(order)}</div>' if idx >= 0 else "")
        + f'<div class="case-line"><span class="meta">{html.escape(meta)}</span><span class="sep"></span>'
        + ui_kit.status_html(state.get("status"))
        + (f'&nbsp;&nbsp;{html.escape(todo)}' if todo else "") + "</div>",
        unsafe_allow_html=True,
    )


# ── 메모 목록 (2·3단계 공통) ─────────────────────────
def frame_index(series: dict) -> dict[str, tuple[int, int]]:
    """DICOM 파일 이름(stem) → (단면, 위상)."""
    return {frame.path.stem: (slice_no, frame.phase) for slice_no, frames in series.items() for frame in frames}


def _jump(case_id: str, slice_no: int, phase: int, algorithm: str) -> None:
    """메모를 쓸 때의 시점으로 2단계를 연다 (단면·위상·영상처리)."""
    st.session_state[CTX_KEY] = {"case": case_id, "slice": slice_no, "phase": phase, "algorithm": algorithm}
    st.session_state[f"slice_{case_id}"] = slice_no
    st.session_state[f"phase_{case_id}_{slice_no}"] = phase
    st.session_state["view_algorithm"] = algorithm
    st.session_state[STEP_KEY] = 2


def _toggle_edit(memo_id: str) -> None:
    st.session_state[EDIT_OPEN_KEY] = None if st.session_state.get(EDIT_OPEN_KEY) == memo_id else memo_id


def _save_edit(case_id: str, memo_id: str, uid: str, role: str) -> None:
    review_page._on_edit(case_id, memo_id, uid, role)
    st.session_state[EDIT_OPEN_KEY] = None


def render_memos(case_id: str, memos: list[dict], *, positions: dict, names: dict[str, str],
                 uid: str | None, role: str, can_edit: bool, title: str = "", hide_ai: bool = False) -> None:
    """메모 목록: 본문, 'commented by 누구 at 언제', 시점 링크(누르면 2단계 그 시점), 내 메모 수정."""
    shown = [m for m in reversed(memos) if not (hide_ai and m.get("ai"))]
    st.markdown(f'<div class="work-title">{html.escape(title or "메모")} {len(shown)}개</div>', unsafe_allow_html=True)
    if not shown:
        st.caption("아직 메모가 없습니다.")
        return
    for m in shown:
        mid = m.get("memo_id", "")
        by = "검토 담당자" if role == access.GUEST else names.get(m.get("by"), (m.get("by") or "")[:8])
        ai = m.get("ai")
        verdict = f'<span class="ai">AI 분할 {review_page.AI_VERDICTS.get(ai["verdict"], "")}</span>' if ai else ""
        with st.container(key=f"memo_{ui_kit.safe_key(mid)}", border=False):
            st.markdown(
                f'<div class="memo-row"><span class="txt">{verdict}{html.escape(m.get("text", ""))}</span>'
                f'<span class="by">commented by <b>{html.escape(by)}</b> at {review_page._hhmm(m.get("at", ""))}</span></div>',
                unsafe_allow_html=True,
            )
            p = m.get("processing") or {}
            pos = positions.get(str(p.get("frame"))) if p.get("frame") else None
            cols = st.columns([4, 1, 1]) if can_edit and m.get("by") == uid else [st.container()]
            if pos:
                algo = ALGO_LABELS.get(p.get("algorithm"), "Original")
                label = f"단면 {pos[0]}, 위상 {pos[1]}" + ("" if algo == "Original" else f", {describe_processing(m).split(' · ')[0]}")
                cols[0].button(f"{label} ↗", key=f"jump_{mid}", type="tertiary",
                               on_click=_jump, args=(case_id, pos[0], pos[1], algo))
            if len(cols) > 1:
                cols[1].button("수정", key=f"edit_{mid}", type="tertiary", on_click=_toggle_edit, args=(mid,))
            if st.session_state.get(EDIT_OPEN_KEY) == mid:
                st.text_input("고친 메모", value=m.get("text", ""), key=f"review_edit_{mid}", label_visibility="collapsed")
                st.button("수정 저장", key=f"edit_save_{mid}", type="tertiary",
                          on_click=_save_edit, args=(case_id, mid, uid, role))


# ── 2단계 아래: 보면서 쓰는 메모 ───────────────────────
def render_memo_strip(case_id: str, *, store, user, role: str, positions: dict, names: dict[str, str]) -> None:
    if role == access.GUEST:
        return
    try:
        case = store.get_case(case_id)
        memos = store.list_memos(case_id)
    except Exception as error:  # 저장소 오류가 있어도 영상 보기는 계속한다
        st.caption(str(error))
        return
    if role == users.REGISTRAR and case.get("status") != "completed":
        return  # 등록 담당자는 검토 완료 케이스의 메모만 본다
    st.markdown('<div class="work-title" style="margin-top:34px">메모</div>', unsafe_allow_html=True)
    if role == users.REVIEWER and review_page._can_write(case, user.uid, role):
        review_page._show_msg()
        with st.container(horizontal=True, gap="small"):
            for phrase in QUICK:
                st.button(f"+ {phrase}", key=f"quick_{phrase}", type="tertiary",
                          on_click=review_page._on_phrase, args=(phrase,))
        with st.container(horizontal=True, vertical_alignment="bottom"):
            st.text_input("메모", key="review_new_memo", placeholder="보면서 소견을 적고 저장하기",
                          label_visibility="collapsed")
            st.button("저장하기", key="strip_save", type="tertiary",
                      on_click=review_page._on_save, args=(case_id, user.uid, role))
    render_memos(case_id, memos, positions=positions, names=names, uid=user.uid, role=role,
                 can_edit=role == users.REVIEWER, hide_ai=False)


# ── 3단계: 검토하기 · 보완 · 기록 · 연습 ───────────────
def _toggle_revision() -> None:
    st.session_state[REVISION_OPEN_KEY] = not st.session_state.get(REVISION_OPEN_KEY, False)


def decide_buttons(case_id: str, case: dict, memos: list[dict], user, role: str):
    """검토 담당자의 판정 버튼(아래 이동 줄의 '다음' 자리). 그릴 것이 없으면 None."""
    if role != users.REVIEWER or case.get("assignee") != user.uid or case.get("status") not in ("assigned", "in_review"):
        return None

    def draw():
        st.button("검토 완료", key="decide_complete", disabled=not memos or case.get("status") != "in_review",
                  help="메모를 하나 이상 남긴 뒤 검토를 끝냅니다." if not memos else None,
                  on_click=review_page._on_action, args=(case_id, "complete", user.uid, role))
        with st.container(key="pager_minor", width="content"):
            st.button("재검토 요청…", key="decide_revision", on_click=_toggle_revision,
                      disabled=case.get("status") != "in_review")
    return draw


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
            from src.ui.guest_view import render_guest_panel
            render_guest_panel(case_id, state)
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
                         can_edit=role == users.REVIEWER, title="메모" if role == users.REVIEWER else "검토 메모 (읽기 전용)")
        if role == users.REVIEWER:
            last = st.session_state.get("last_ai")
            if last and last.get("case_id") == case_id:
                review_page.render_ai_verdict(case_id, last["frame"], last["model"], last["metrics"], user, role)
            else:
                st.markdown('<div class="work-title">AI 분할 결과 판정</div>', unsafe_allow_html=True)
                st.caption("2단계 AI 분할 탭에서 AI 분석을 실행하면 여기서 그 프레임의 결과를 판정할 수 있습니다.")
            if st.session_state.get(REVISION_OPEN_KEY):
                st.text_input("재검토 요청 사유", key="review_reason",
                              placeholder="등록 담당자에게 보낼 사유 (예: 기저부 위상 3~6이 흐립니다)")
                st.button("재검토 요청 보내기", key="revision_send", type="tertiary",
                          on_click=review_page._on_action, args=(case_id, "request_revision", user.uid, role))
        if role in (users.ADMIN, users.REGISTRAR):
            # 관리: 배정 · 담당자 변경 · 다시 열기 / 등록 담당자: 재제출 (상태에 맞는 것만)
            st.markdown(f'<div class="work-title">{"관리" if role == users.ADMIN else "보완"}</div>',
                        unsafe_allow_html=True)
            review_page._action_buttons(case, user.uid, role, key="step3")
