"""AI 결과 검토 (C 담당)

AI 모델이 낸 결과(예: 좌심실 분할)를 검토 담당자가 보고 판단(승인·수정 필요·거절)과
코멘트를 남긴다. 판단은 메모로 저장되어 메모 목록·이력·요약 리포트에 함께 나온다.

AI 결과 형식 (ai_result_from_comparison()이 만들어 주는 dict):
    {
        "result_id": "ai_SC-HF-I-01_IM-0001-0001",
        "case_id": "SC-HF-I-01",
        "frame": "IM-0001-0001",          # 영상 이름 또는 번호
        "model": "ai_cine_mobileunetv2",
        "task": "segmentation",
        "metrics": {"dice_lv_cavity": 0.91},   # 전문가 윤곽과의 일치도, 숫자만
    }
"""

from __future__ import annotations

from datetime import datetime

from .review_memo import MemoError
from .review_quick import QuickResult, quick_save

APPROVE, NEEDS_FIX, REJECT = "approve", "needs_fix", "reject"
AI_VERDICTS = {APPROVE: "승인", NEEDS_FIX: "수정 필요", REJECT: "거절"}
TASK_LABELS = {"segmentation": "분할", "detection": "검출", "classification": "분류"}
MAX_METRICS = 10


def ai_result_from_comparison(case_id: str, frame: str, model: str, metrics: dict) -> dict:
    """comparison.compare_masks() 결과에서 부위별 Dice만 뽑아 AI 결과 dict로 만든다.

    예) {"lv_cavity": {"dice": 0.91, ...}, "rv_cavity": {"expert_available": False, ...}}
        → metrics {"dice_lv_cavity": 0.91}   (전문가 윤곽이 없는 부위는 빠짐)
    """
    dice = {f"dice_{name}": float(entry["dice"]) for name, entry in (metrics or {}).items()
            if isinstance(entry, dict) and isinstance(entry.get("dice"), (int, float))}
    return {"result_id": f"ai_{case_id}_{frame}", "case_id": case_id, "frame": frame,
            "model": model, "task": "segmentation", "metrics": dice}


def ai_snapshot(case: dict, ai_result: dict) -> dict:
    """AI 결과에서 메모에 남길 정보만 복사. 형식이 틀리거나 다른 케이스면 MemoError."""
    if not isinstance(ai_result, dict) or not ai_result.get("model"):
        raise MemoError("AI 결과 형식이 올바르지 않습니다. (model 필요)")
    if ai_result.get("case_id") != case.get("case_id"):
        raise MemoError("다른 케이스의 AI 결과는 이 케이스에 연결할 수 없습니다.")
    metrics = ai_result.get("metrics") or {}
    if not isinstance(metrics, dict) or len(metrics) > MAX_METRICS or not all(
        isinstance(k, str) and isinstance(v, (int, float)) and not isinstance(v, bool)
        for k, v in metrics.items()
    ):
        raise MemoError("AI 결과의 지표(metrics)는 이름과 숫자 값이어야 합니다.")
    return {
        "result_id": str(ai_result.get("result_id") or ""),
        "model": str(ai_result["model"]),
        "task": str(ai_result.get("task") or "segmentation"),
        "frame": ai_result.get("frame"),
        "metrics": {k: float(v) for k, v in metrics.items()},
    }


def save_ai_review(
    case: dict,
    user_uid: str,
    user_role: str,
    verdict: str,
    comment: str,
    ai_result: dict,
    *,
    viewing: dict | None = None,
    now: datetime | None = None,
) -> QuickResult:
    """AI 결과 판단을 메모로 저장한다. (배정 상태면 자동으로 검토 시작)

    - 승인은 코멘트 생략 가능, 수정 필요·거절은 이유(코멘트) 필수
    - 실패하면 MemoError/TransitionError를 던지고 아무것도 바꾸지 않는다
    """
    if verdict not in AI_VERDICTS:
        raise MemoError("AI 분할 결과 판정을 선택하세요. (승인 / 수정 필요 / 거절)")
    comment = (comment or "").strip()
    if verdict != APPROVE and not comment:
        raise MemoError(f"'{AI_VERDICTS[verdict]}'에는 이유를 적어야 합니다.")
    snapshot = ai_snapshot(case, ai_result)  # 저장 전에 먼저 검사

    text = comment or "AI 분할 결과 확인, 승인"
    result = quick_save(case, user_uid, user_role, f"[AI {AI_VERDICTS[verdict]}] {text}",
                        viewing=viewing, now=now)
    result.memo["ai"] = {**snapshot, "verdict": verdict}
    return result


def describe_ai(memo: dict) -> str:
    """메모 목록·리포트용 한 줄. 예: 'AI 승인 · MONAI ... (분할) · dice_lv=0.91'"""
    ai = memo.get("ai")
    if not ai:
        return ""
    parts = [f"AI {AI_VERDICTS.get(ai['verdict'], ai['verdict'])}", ai["model"]]
    task = TASK_LABELS.get(ai.get("task"), ai.get("task"))
    if task:
        parts[-1] += f" ({task})"
    if ai.get("metrics"):
        parts.append(", ".join(f"{k}={v:.3g}" for k, v in ai["metrics"].items()))
    return " · ".join(parts)


def ai_summary(memos: list[dict]) -> dict:
    """한 케이스의 AI 검토 요약: 판단별 개수, 지표 평균, 수정 필요·거절 사례."""
    reviews = [m for m in memos if m.get("ai")]
    counts = {label: 0 for label in AI_VERDICTS.values()}
    sums: dict[str, list[float]] = {}
    issues = []
    for m in reviews:
        ai = m["ai"]
        counts[AI_VERDICTS.get(ai["verdict"], ai["verdict"])] += 1
        for k, v in ai.get("metrics", {}).items():
            sums.setdefault(k, []).append(v)
        if ai["verdict"] != APPROVE:
            issues.append({"frame": ai.get("frame"), "verdict": AI_VERDICTS[ai["verdict"]],
                           "text": m["text"], "by": m["by"], "at": m["at"]})
    return {
        "review_count": len(reviews),
        "counts": counts,
        "models": sorted({m["ai"]["model"] for m in reviews}),
        "metric_means": {k: sum(v) / len(v) for k, v in sums.items()},
        "issues": issues,
    }
