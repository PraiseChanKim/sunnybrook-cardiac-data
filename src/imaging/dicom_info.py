"""화면에 보여 줄 DICOM 촬영 정보를 안전하게 골라내는 모듈.

개인정보 보호 규칙
- 허용 목록(_FIELDS)에 있는 촬영 기술 정보만 돌려준다.
- 환자 이름·ID·생년월일·기관명·검사 날짜 같은 식별 정보는 목록에 없으므로 절대 나오지 않는다.
- 헤더만 읽는다. (stop_before_pixels, 픽셀은 읽지 않음)
"""

from __future__ import annotations

import pydicom
from pydicom.errors import InvalidDicomError


# ==========================================
# 1. 헤더 읽기와 값 다듬기
# ==========================================

def _read_header(path):
    """헤더만 읽는다. 읽을 수 없으면 한국어 안내와 함께 ValueError."""

    try:
        return pydicom.dcmread(str(path), stop_before_pixels=True)
    except (InvalidDicomError, OSError) as error:
        raise ValueError("DICOM 파일을 읽을 수 없습니다.") from error


def _number(value) -> str:
    """숫자를 짧게 표시한다. 1.500000 → 1.5, 10.0 → 10"""

    return f"{float(value):g}"


def _pair(ds, first, second, sep, unit="") -> str | None:
    """두 태그를 한 줄로 묶는다. 둘 다 있어야 표시한다."""

    a, b = ds.get(first), ds.get(second)

    if a is None or b is None or a == "" or b == "":
        return None

    return f"{_number(a)}{sep}{_number(b)}{unit}"


def _spacing_text(ds) -> str | None:
    spacing = ds.get("PixelSpacing")

    if spacing is None or len(spacing) != 2:
        return None

    return f"{_number(spacing[0])} × {_number(spacing[1])} mm"


def _size_text(ds) -> str | None:
    rows, columns = ds.get("Rows"), ds.get("Columns")

    if rows is None or columns is None:
        return None

    return f"{int(rows)} × {int(columns)}"


def _with_unit(keyword, unit=""):
    """태그 하나를 숫자 + 단위로 표시하는 함수를 만든다."""

    def read(ds):
        value = ds.get(keyword)
        return None if value is None or value == "" else f"{_number(value)}{unit}"

    return read


def _text(keyword):
    """태그 하나를 글자 그대로 표시하는 함수를 만든다."""

    def read(ds):
        value = ds.get(keyword)
        text = "" if value is None else str(value).strip()
        return text or None

    return read


# 허용 목록: (한국어 이름, 값을 만드는 함수). 여기 없는 태그는 화면에 나오지 않는다.
_FIELDS = [
    ("검사 종류 (Modality)", _text("Modality")),
    ("장비 제조사", _text("Manufacturer")),
    ("자기장 세기", _with_unit("MagneticFieldStrength", " T")),
    ("시리즈 설명", _text("SeriesDescription")),
    ("영상 크기 (행 × 열)", _size_text),
    ("픽셀 간격", _spacing_text),
    ("단면 두께", _with_unit("SliceThickness", " mm")),
    ("단면 위치 (SliceLocation)", _with_unit("SliceLocation", " mm")),
    ("심장 주기 시점 (TriggerTime)", _with_unit("TriggerTime", " ms")),
    ("반복 시간 / 에코 시간 (TR / TE)",
     lambda ds: _pair(ds, "RepetitionTime", "EchoTime", " / ", " ms")),
    ("숙임각 (Flip Angle)", _with_unit("FlipAngle", "°")),
    ("영상 번호 (InstanceNumber)", _text("InstanceNumber")),
]


# ==========================================
# 2. 공개 함수
# ==========================================

def dicom_details(path) -> list[tuple[str, str]]:
    """화면에 보여 줄 촬영 정보 [(한국어 이름, 값), ...]. 없는 태그는 건너뛴다."""

    ds = _read_header(path)
    rows = []

    for label, read in _FIELDS:
        try:
            value = read(ds)
        except (TypeError, ValueError):
            # 형식이 잘못된 값은 보여주지 않는다.
            continue

        if value:
            rows.append((label, value))

    return rows


def pixel_spacing_mm(path) -> tuple[float, float] | None:
    """PixelSpacing (행 간격, 열 간격) mm. 없거나 잘못되면 None."""

    spacing = _read_header(path).get("PixelSpacing")

    try:
        row, column = (float(v) for v in spacing)
    except (TypeError, ValueError):
        return None

    if row <= 0 or column <= 0:
        return None

    return row, column


def area_px_to_mm2(area_px, spacing) -> float | None:
    """픽셀 수 면적을 mm²로 바꾼다. 간격 정보가 없으면 None. (소수 첫째 자리)"""

    if area_px is None or spacing is None:
        return None

    return round(float(area_px) * float(spacing[0]) * float(spacing[1]), 1)
