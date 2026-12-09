"""Cardiac cine segmentation class naming for the PACS research viewer.

The reference application identifies three anatomical structures (LV cavity,
LV myocardium, RV cavity). The numeric-index assignments below match the
observed red-center / green-ring / blue-adjacent overlay on the Sunnybrook
samples; upstream index-to-anatomy mapping still requires final confirmation.
DO NOT claim clinical validation from these names.
"""

CLASS_NAMES = {
    0: "배경 (Background)",
    1: "좌심실 내강 (LV Cavity)",
    2: "좌심실 심근 (LV Myocardium)",
    3: "우심실 내강 (RV Cavity)",
}

CLASS_COLORS_RGB = {
    1: (255, 90, 90),
    2: (65, 225, 135),
    3: (80, 165, 255),
}

# Keep the expert region names identical to ai_evaluation.py keys.
EXPERT_REGION_DEFAULTS = {
    "좌심실 내강 (LV cavity)": 1,
    "심근 (LV myocardium)": 2,
}


def class_option(class_id: int) -> str:
    """Readable option while preserving raw integer class in Streamlit."""
    idx = int(class_id)
    return f"Class {idx} · {CLASS_NAMES.get(idx, '알 수 없는 영역')}"


def class_display_name(class_id: int) -> str:
    idx = int(class_id)
    return f"{CLASS_NAMES.get(idx, '알 수 없는 영역')} (Class {idx})"


def class_for_expert_region(region: str) -> int:
    """A fixed a-priori class hypothesis, never inferred via best Dice."""
    try:
        return EXPERT_REGION_DEFAULTS[region]
    except KeyError as exc:
        raise ValueError(f"지원되지 않는 전문가 영역: {region}") from exc
