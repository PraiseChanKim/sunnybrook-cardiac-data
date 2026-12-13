"""케이스 요약 리포트 (review 파트)

평가 기준: "케이스에 검토 메모와 요약 리포트를 남깁니다. 처리 알고리즘·설정값·작성자·시간을
저장하고, 이전 결과와 기록을 다시 조회합니다."

build_report()  : 케이스·메모·이력 → 리포트 dict (화면·DB 저장용)
report_to_markdown() : 리포트 dict → 내려받기용 마크다운 문자열
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from .review_ai import ai_summary, describe_ai
from .review_memo import describe_processing
from .review_status import ACTION_LABELS, STATUS_LABELS

KST = timezone(timedelta(hours=9))
DISCLAIMER = "교육용 모의 케이스의 검토 기록입니다. 실제 진단이나 임상 성능을 나타내지 않습니다."
ALGORITHM_NAMES = {"clahe": "CLAHE", "gaussian_blur": "Gaussian Blur", "canny": "Canny Edge"}


def _kst(iso: str | None) -> str:
    if not iso:
        return "-"
    return datetime.fromisoformat(iso).astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")


def _duration(start_iso: str | None, end_iso: str | None) -> str | None:
    if not start_iso or not end_iso:
        return None
    seconds = int((datetime.fromisoformat(end_iso) - datetime.fromisoformat(start_iso)).total_seconds())
    if seconds < 0:
        return None
    minutes, sec = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}시간 {minutes}분 {sec}초" if hours else f"{minutes}분 {sec}초"


def build_report(
    case: dict,
    memos: list[dict],
    history: list[dict],
    *,
    generated_by: str,
    now: datetime | None = None,
) -> dict:
    """한 케이스의 요약 리포트를 만든다. (입력은 바꾸지 않음)"""
    case_id = case.get("case_id")
    memos = sorted((m for m in memos if m.get("case_id") == case_id), key=lambda m: m["at"])
    history = sorted(
        (h for h in history if h.get("case_id", case_id) == case_id), key=lambda h: h["at"]
    )

    # 검토 시간: 마지막 '검토 시작' ~ 그 뒤 첫 '완료'
    start_at = next((h["at"] for h in reversed(history) if h["action"] == "start"), None)
    done_at = next(
        (h["at"] for h in history if h["action"] == "complete" and start_at and h["at"] >= start_at),
        None,
    )

    used = Counter(
        ALGORITHM_NAMES.get(m["processing"]["algorithm"], m["processing"]["algorithm"])
        for m in memos if m.get("processing")
    )
    images = sorted({str(m["processing"]["frame"]) for m in memos
                     if m.get("processing") and m["processing"].get("frame") is not None})

    return {
        "case_id": case_id,
        "status": STATUS_LABELS.get(case.get("status"), case.get("status")),
        "assignee": case.get("assignee") or "-",
        "generated_by": generated_by,
        "generated_at": (now or datetime.now(timezone.utc)).isoformat(),
        "review_time": _duration(start_at, done_at),
        "memo_count": len(memos),
        "linked_memo_count": sum(1 for m in memos if m.get("processing")),
        "edited_memo_count": sum(1 for m in memos if m.get("edits")),
        "after_completion_count": sum(
            1 for m in memos
            if m.get("after_completion") or any(e.get("after_completion") for e in m.get("edits", []))
        ),
        "algorithms": dict(used),
        "images": images,
        "reasons": [
            {"action": ACTION_LABELS.get(h["action"], h["action"]), "reason": h["reason"],
             "by": h["by"], "at": h["at"]}
            for h in history if h.get("reason")
        ],
        "timeline": [
            {"at": h["at"], "action": ACTION_LABELS.get(h["action"], h["action"]),
             "from": STATUS_LABELS.get(h["from_status"], h["from_status"]),
             "to": STATUS_LABELS.get(h["to_status"], h["to_status"]),
             "by": h["by"], "auto": bool(h.get("auto"))}
            for h in history
        ],
        "memos": [
            {"at": m["at"], "by": m["by"], "text": m["text"],
             "processing": describe_processing(m), "edits": len(m.get("edits", [])),
             "ai": describe_ai(m),
             "after_completion": bool(m.get("after_completion")),
             "edited_after_completion": any(e.get("after_completion") for e in m.get("edits", []))}
            for m in memos
        ],
        "ai": ai_summary(memos),
        "disclaimer": DISCLAIMER,
    }


def report_to_markdown(report: dict) -> str:
    """내려받기·보고서 첨부용 마크다운."""
    lines = [
        f"# 검토 요약 리포트 · {report['case_id']}",
        "",
        f"> {report['disclaimer']}",
        "",
        "| 항목 | 내용 |",
        "|---|---|",
        f"| 현재 상태 | {report['status']} |",
        f"| 담당 검토자 | {report['assignee']} |",
        f"| 검토 소요 시간 | {report['review_time'] or '-'} |",
        f"| 메모 | {report['memo_count']}개 (처리 결과 연결 {report['linked_memo_count']}개, "
        f"수정된 메모 {report['edited_memo_count']}개, "
        f"완료 후 추가·수정 {report['after_completion_count']}개) |",
        "| 사용한 처리 | " + (", ".join(f"{k} {v}회" for k, v in report["algorithms"].items())
                            or "원본만 검토") + " |",
        f"| 검토한 영상 | {', '.join(report['images']) or '-'} |",
        f"| 생성 | {report['generated_by']} · {_kst(report['generated_at'])} |",
        "",
        "## 검토 메모",
    ]
    if not report["memos"]:
        lines.append("- 메모 없음")
    for m in report["memos"]:
        edited = f" (수정 {m['edits']}회)" if m["edits"] else ""
        if m["after_completion"]:
            edited += " [완료 후 추가]"
        if m["edited_after_completion"]:
            edited += " [완료 후 수정]"
        lines.append(f"- **{_kst(m['at'])} · {m['by']}** — {m['text']}{edited}  ")
        lines.append(f"  기준: {m['processing']}")
        if m.get("ai"):
            lines.append(f"  {m['ai']}")
    ai = report.get("ai") or {}
    if ai.get("review_count"):
        lines += ["", "## AI 분할 결과 판정",
                  f"- 모델: {', '.join(ai['models'])}",
                  "- 판단: " + ", ".join(f"{k} {v}건" for k, v in ai["counts"].items()),
                  ]
        if ai["metric_means"]:
            lines.append("- 지표 평균: " + ", ".join(
                f"{k}={v:.3g}" for k, v in ai["metric_means"].items()))
        for i in ai["issues"]:
            lines.append(f"- {i['verdict']} · {i['frame'] or '-'} · {i['by']}: {i['text']}")
    if report["reasons"]:
        lines += ["", "## 보완 요청·재검토 사유"]
        lines += [f"- {_kst(r['at'])} · {r['action']} · {r['by']}: {r['reason']}"
                  for r in report["reasons"]]
    lines += ["", "## 상태 변경 이력"]
    if not report["timeline"]:
        lines.append("- 기록 없음")
    for t in report["timeline"]:
        auto = " (자동)" if t["auto"] else ""
        lines.append(f"- {_kst(t['at'])} · {t['action']}{auto}: {t['from']} → {t['to']} · {t['by']}")
    return "\n".join(lines) + "\n"
