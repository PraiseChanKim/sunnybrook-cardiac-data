"""페이지 화면(배정, 내 업무, 접수, 둘러보기, 사용자)이 같이 쓰는 표 값 만들기.

시안: personal/han/design/ia-redesign.html. 화면 모양은 components/pages_ui.*가 그리고,
여기서는 표에 넣을 글자와 값만 계산한다 (케이스 목록은 호출하는 쪽이 access로 이미 거른 것).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

from src.ui import help_content
from src.ui.cine_view import load_case_series

KST = timezone(timedelta(hours=9))

STATUS_NAMES = {
    "received": "검토 전",
    "assigned": "배정",
    "in_review": "검토 중",
    "revision": "재검토 요청",
    "completed": "검토 완료",
}


def status_of(state: dict) -> str:
    return state.get("status") or "received"


def status_cell(status: str) -> dict:
    return {"st": status, "t": STATUS_NAMES.get(status, status)}


def group_label(case_id: str) -> str:
    """환자 그룹 이름. 시안은 '심부전(허혈성)'처럼 괄호 앞에 띄우지 않는다."""
    label = help_content.case_group(case_id)
    return label.replace(" (", "(") if label else "—"


def group_key(case_id: str) -> str | None:
    label = help_content.case_group(case_id)
    return next((k for k, v in help_content.CASE_GROUPS.items() if v == label), None)


def series_shape(train_dir: str, case_id: str) -> tuple[int, int]:
    """(단면 수, 위상 수). 읽을 수 없으면 (0, 0)."""
    series = load_case_series(str(train_dir), case_id)
    if not series:
        return 0, 0
    return len(series), max(len(frames) for frames in series.values())


def series_text(train_dir: str, case_id: str) -> str:
    slices, phases = series_shape(train_dir, case_id)
    return f"단면 {slices} × 위상 {phases}" if slices else "—"


@st.cache_data(ttl=60, show_spinner=False)
def image_info(train_dir: str, case_id: str) -> tuple[int, float | None]:
    """(DICOM 장수, 가장 먼저 저장된 파일의 시각). 접수일은 이 시각으로 어림한다."""
    folder = Path(train_dir) / case_id / "DICOM"
    if not folder.is_dir():
        return 0, None
    times = [p.stat().st_mtime for p in folder.glob("*.dcm")]
    return len(times), (min(times) if times else None)


def day_text(timestamp: float | None) -> str:
    return datetime.fromtimestamp(timestamp, KST).strftime("%m-%d") if timestamp else "—"


def when_text(iso: str | None) -> str:
    """ISO 시각을 한국 시간 'MM-DD HH:MM'으로. 없으면 '—'."""
    if not iso:
        return "—"
    try:
        moment = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return "—"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(KST).strftime("%m-%d %H:%M")


def name_of(names: dict, uid: str | None) -> str:
    return names.get(uid) or (uid[:8] if uid else "—") if uid else "—"
