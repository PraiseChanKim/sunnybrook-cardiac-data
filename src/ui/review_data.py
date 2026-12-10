"""3단계(검토 · 보완 · 기록 · 연습) 화면에 보낼 데이터를 만든다 (시안 ia-redesign.html의 renderWork, renderSide).

여기서는 읽기만 한다. 눌린 것의 처리(저장, 권한 확인)는 src/ui/components/case_events.py가 한다.
화면(JS)은 이 데이터를 그대로 그리기만 한다.
"""

from __future__ import annotations

from datetime import datetime

from src.backend import access, case_timeline, users
from src.review.review_ai import AI_VERDICTS
from src.review.review_report import build_report, report_to_markdown

LOW_DICE = 0.80  # 확인할 점으로 알리는 AI Dice 기준 (시안과 같은 값)
DICE_NAMES = {"dice_lv_cavity": "좌심실 내강", "dice_lv_myocardium": "좌심실 심근"}


def _short_time(text: str) -> str:
    """'2026-12-10 16:10' -> '12-10 16:10'"""
    return text[5:] if len(text) > 5 else text


def _span(minutes: float) -> str:
    m = int(minutes)
    if m >= 1440:
        return f"{round(m / 1440)}일"
    if m >= 60:
        return f"{m // 60}시간" + (f" {m % 60}분" if m % 60 else "")
    return f"{m}분"


def _text(text: str) -> list:
    return ["text", text]


# ── 왼쪽: 해당 영상 · Guest 공개 ──────────────────────
def public_data(case: dict, *, uid: str | None, role: str) -> dict | None:
    """Guest 공개 칸 (Guest에게는 없다). can이면 켜고 끌 수 있다."""
    if role == access.GUEST:
        return None
    on = case.get("public") is True
    can = access.can_set_public(case, uid, role)
    if not can:
        return {"can": False, "on": on, "note": "담당 검토자가 정합니다."}
    if case.get("status") == "completed":
        note = ("로그인 없이 둘러보는 사람도 이 케이스를 봅니다." if on
                else "검토는 끝났지만 Guest에게는 보이지 않습니다.")
    else:
        note = "검토 완료 뒤에 공개됩니다. 미리 정해 둘 수 있습니다."
    return {"can": True, "on": on, "note": note, "note2": "담당자 이름은 가려서 보여 줍니다."}


def left_data(snapshot_url: str | None, caption: str, case: dict, *, uid, role, back_label: str) -> dict:
    cap, _, proc = caption.partition("\n")
    return {"img": snapshot_url, "cap": cap, "proc": proc, "back": f"← {back_label}",
            "pub": public_data(case, uid=uid, role=role)}


# ── 가운데 ──────────────────────────────────────────
def llm_block(points: list[dict], checked: dict, case_id: str, read_only: bool) -> dict:
    """LLM 참고 모음. points의 "go"는 '보기 ↗'를 눌렀을 때 갈 곳의 번호 (없으면 버튼을 그리지 않는다)."""
    if not points:
        return {"t": "synth", "empty": True}
    items, raw, seen = [], [], set()
    for p in points:
        key = f"{case_id}|{p['text']}"
        items.append({"key": key, "text": p["text"], "src": f"{p['kind']}, {p['where']}",
                      "checked": bool(checked.get(key)), "go": p.get("go")})
        if p.get("summary") and (p["kind"], p["where"], p["summary"]) not in seen:
            seen.add((p["kind"], p["where"], p["summary"]))
            raw.append({"kind": p["kind"], "where": p["where"], "summary": p["summary"]})
    done = sum(1 for i in items if i["checked"])
    return {"t": "synth", "items": items, "raw": raw, "readOnly": read_only,
            "count": f"설명 {len(raw)}개, 확인해 볼 것 {len(items)}개 중 {done}개 확인"}


def verdict_block(ai: dict | None, view: dict | None, writable: bool) -> dict:
    """AI 분할 결과 판정 칸. ai는 ai_result_from_comparison 결과(없으면 아직 AI 분석을 안 한 것)."""
    if not writable:
        return {"t": "verdict", "locked": True}
    if not ai:
        return {"t": "verdict", "empty": True}
    short = {"dice_lv_cavity": "좌심실 내강", "dice_lv_myocardium": "심근"}
    dice = ", ".join(f"{short.get(k, k)} {v:.2f}" for k, v in (ai.get("metrics") or {}).items())
    where = (view or {}).get("where") or ""
    return {"t": "verdict", "ctx": f"{where}의 AI 분할" + (f" (Dice {dice})" if dice else ""),
            "options": [[k, v] for k, v in AI_VERDICTS.items()]}


def flow_blocks(case: dict, history: list[dict], memos: list[dict], low_dice: dict | None = None) -> list[dict]:
    """관리 담당자 '기록': 진행 흐름(단계마다 시각, 사이 걸린 시간, 가장 오래 걸린 구간)과 확인할 점.

    low_dice: 케이스에서 AI Dice가 가장 낮은 프레임 {"text": "단면 3 ED, 0.74", "dice": 0.74, "go": 이동 번호}.
    기준(LOW_DICE)보다 낮을 때만 첫 줄로 보인다.
    """
    steps = sorted((h for h in history if h.get("action") not in ("publish", "unpublish", "memo_delete")),
                   key=lambda h: h.get("at") or "")
    rows = list(reversed(case_timeline.timeline(steps, {}, mask=False)))
    nodes = []
    for h, row in zip(steps, rows):
        try:
            nodes.append((row["action_label"], _short_time(row["at"]), datetime.fromisoformat(h.get("at"))))
        except (TypeError, ValueError):
            continue
    nxt = {"received": "배정", "assigned": "검토 시작", "in_review": "검토 완료",
           "revision": "재제출"}.get(case.get("status"))
    gaps = [(b[2] - a[2]).total_seconds() / 60 for a, b in zip(nodes, nodes[1:])]
    slow = gaps.index(max(gaps)) if len(gaps) > 1 else -1
    parts = []
    for k, (label, when, _) in enumerate(nodes):
        if k:
            parts.append({"gap": _span(gaps[k - 1]), "cls": "slow" if k - 1 == slow else ""})
        parts.append({"node": label, "when": when, "done": True})
    if nxt:
        if nodes:
            parts.append({"gap": "진행 중", "cls": "wait"})
        parts.append({"node": nxt, "when": "대기", "done": False})
    flags = []
    if low_dice and low_dice["dice"] < LOW_DICE:
        flags.append({"title": f"AI Dice가 기준({LOW_DICE:.2f})보다 낮은 단면이 있습니다", "text": low_dice["text"],
                      "go": low_dice.get("go")})
    request = case_timeline.latest_revision_request(history)
    if request:
        flags.append({"title": "재검토 요청이 있었습니다", "text": request.get("reason", "")})
    if case.get("status") in ("in_review", "completed") and not memos:
        flags.append({"title": "검토 메모가 없습니다", "text": ""})
    return [{"t": "wt", "text": "진행 흐름"}, {"t": "flow", "parts": parts},
            {"t": "wt", "text": "확인할 점", "gap": 30}, {"t": "flags", "items": flags}]


def center_data(*, case: dict, memos_items: list[dict], role: str, uid: str | None, history: list[dict],
                names: dict[str, str], llm_points: list[dict], checked: dict, case_id: str,
                memos: list[dict], verdict: dict | None, revision_open: bool,
                practice_items: list[dict] | None = None, official_items: list[dict] | None = None,
                low_dice: dict | None = None) -> dict:
    """가운데 칸: {"title", "blocks": [...]}. 시안 renderWork와 같은 순서와 문구."""
    status, assignee = case.get("status"), case.get("assignee")
    who = lambda u: names.get(u, (u or "")[:8]) if u else "미배정"  # noqa: E731
    request = case_timeline.latest_revision_request(history) if role != access.GUEST else None
    req_at = _short_time(case_timeline.format_kst(request["at"])) if request else ""
    blocks: list[dict] = []
    title = ""

    if role == users.REVIEWER:
        mine = assignee == uid
        if mine and status in ("assigned", "in_review"):
            title = "검토하기"
            if not memos_items:
                blocks.append({"t": "notice", "parts": [_text("아직 메모가 없습니다. "), ["link", "← 영상 분석"],
                                                        _text("에서 보면서 남겨 주세요.")]})
            blocks += [llm_block(llm_points, checked, case_id, False),
                       {"t": "wt", "text": f"메모 {len(memos_items)}개", "gap": 28},
                       {"t": "memos", "items": memos_items}, verdict or {"t": "verdict", "locked": True},
                       {"t": "reason", "open": revision_open}]
        elif mine and status == "revision":
            title = "검토: 보완 기다리는 중"
            if request:
                blocks.append({"t": "notice", "cls": "rev", "small": f"내가 남긴 재검토 요청, {req_at}",
                               "parts": [_text(request.get("reason", ""))]})
            blocks += [{"t": "notice", "parts": [_text("등록 담당자가 영상을 보충해 재제출하면 다시 메모를 쓸 수 있습니다.")]},
                       {"t": "memos", "items": memos_items}]
        else:
            title = "검토: 읽기 전용"
            blocks += [{"t": "notice", "parts": [_text(f"{who(assignee)} 담당, 검토 완료된 케이스라 읽기만 할 수 있습니다.")]},
                       {"t": "memos", "items": memos_items}]
    elif role == users.ADMIN:
        blocks += flow_blocks(case, history, memos, low_dice)
        blocks += [{**llm_block(llm_points, checked, case_id, True), "gap": 30},
                   {"t": "wt", "text": f"검토 메모 {len(memos_items)}개 (읽기 전용)", "gap": 30},
                   {"t": "memos", "items": memos_items}]
    elif role == users.REGISTRAR:
        hidden = status != "completed"
        if status == "revision":
            title = "보완: 사유를 보고 영상을 보충하세요"
            if request:
                blocks.append({"t": "notice", "cls": "rev",
                               "small": f"재검토 요청, {who(request.get('by'))}, {req_at}",
                               "parts": [_text(request.get("reason", ""))]})
            blocks += [{"t": "slot"},  # 이 자리에 보완 영상 올리는 칸 (Streamlit)이 들어간다
                       {"t": "acts", "buttons": [{"id": "topup", "label": "영상 추가하기", "minor": True},
                                                 {"id": "resubmit", "label": "재제출하기"}]},
                       {"t": "notice", "parts": [_text("검토 중인 케이스의 메모는 검토가 끝나면 볼 수 있습니다.")]}]
        elif hidden:
            title = "보완: 배정을 기다리는 케이스" if status == "received" else f"보완: {who(assignee)} 검토 중"
            if status == "received":
                blocks += [{"t": "slot"}, {"t": "acts", "buttons": [{"id": "topup", "label": "영상 추가하기", "minor": True}]}]
            blocks.append({"t": "notice", "parts": [_text(
                "검토 중인 케이스의 메모는 검토가 끝나면 볼 수 있습니다. 등록 담당자는 영상 확인과 보완만 합니다.")]})
        else:
            title = f"보완: {who(assignee)} 검토 완료"
            blocks.append({"t": "memos", "items": memos_items})
    else:  # Guest
        blocks.append({"t": "cmp2", "left": {"title": "공식 메모 (담당자 이름은 가립니다)", "items": official_items or []},
                       "right": {"title": "내 연습 메모", "items": practice_items or [],
                                 "empty": "아직 없습니다. ", "link": "← 영상 분석", "after": "에서 보면서 적어 보세요."}})
    return {"title": title, "blocks": blocks}


# ── 오른쪽: 이력 · 리포트 (관리 담당자는 관리 · 리포트) ─────
def history_rows(history: list[dict], names: dict[str, str], role: str) -> list[dict]:
    out = []
    for row in case_timeline.timeline(history, names, mask=role == access.GUEST):
        same = row["from_label"] == row["to_label"] and row["action_label"] in ("Guest 공개", "공개 해제", "메모 삭제")
        text = (f"상태 그대로, {row['who']}" if same else f"{row['from_label']} → {row['to_label']}, {row['who']}")
        if row.get("assignee") and row["action_label"] in ("담당자 배정", "담당자 변경"):
            text += f" → {row['assignee']}"
        out.append({"t": _short_time(row["at"]), "label": row["action_label"], "text": text,
                    "reason": row["reason"] if role != access.GUEST else ""})
    return out


def report_data(case: dict, memos: list[dict], history: list[dict], *, ef: str, generated_by: str) -> dict:
    rep = build_report(case, memos, history, generated_by=generated_by)
    votes = [m["ai"] for m in memos if m.get("ai")]
    vsum = None
    if votes:
        count = lambda k: sum(1 for v in votes if v.get("verdict") == k)  # noqa: E731
        lv = [v["metrics"]["dice_lv_cavity"] for v in votes if "dice_lv_cavity" in (v.get("metrics") or {})]
        vsum = (f"승인 {count('approve')}, 수정 필요 {count('needs_fix')}, 거절 {count('reject')}"
                + (f"|판정한 프레임의 좌심실 내강 Dice 평균 {sum(lv) / len(lv):.2f}" if lv else ""))
    return {"nums": [[str(rep["memo_count"]), "메모"], [ef, "EF"], [rep["review_time"] or "-", "검토 소요"]],
            "vsum": vsum, "md": report_to_markdown(rep), "file": f"report_{case.get('case_id')}.md",
            "disclaimer": rep["disclaimer"]}


def admin_data(case: dict, *, reviewers: list[tuple[str, str]], loads: dict[str, str], names: dict[str, str]) -> dict:
    """관리 칸: 상태에 맞는 것만 (배정 / 담당자 변경 / 다시 열기 / 없음)."""
    status, assignee = case.get("status"), case.get("assignee")
    now = {"who": names.get(assignee, (assignee or "")[:8]) if assignee else "",
           "load": loads.get(assignee, "")}
    others = [[u, n] for u, n in reviewers if u != assignee]
    topup = status in ("received", "revision")  # 보완 영상은 접수, 재검토 요청 상태에서만 더할 수 있다 (storage.ADDABLE_STATUSES)
    if status == "received":
        return {"mode": "assign", "options": others, "loads": loads, "topup": topup}
    if status in ("assigned", "in_review"):
        return {"mode": "change", "now": now, "options": others, "loads": loads, "topup": topup}
    if status == "completed":
        return {"mode": "reopen", "now": now, "label": "검토", "topup": topup}
    return {"mode": "wait", "now": now, "label": "검토", "note": "등록 담당자의 보완을 기다리는 중", "topup": topup}


def reviewer_loads(case_states: dict[str, dict]) -> dict[str, str]:
    counts: dict[str, list[int]] = {}
    for s in case_states.values():
        a = s.get("assignee")
        if not a:
            continue
        c = counts.setdefault(a, [0, 0])
        if s.get("status") in ("assigned", "in_review"):
            c[0] += 1
        elif s.get("status") == "completed":
            c[1] += 1
    return {u: f"검토 중 {c[0]}, 완료 {c[1]}" for u, c in counts.items()}

