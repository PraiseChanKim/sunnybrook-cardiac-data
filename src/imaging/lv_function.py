"""전문가 윤곽으로 좌심실 기능(부피·박출률)을 추정하는 교육용 모듈.

Streamlit에 의존하지 않는 순수 함수만 둔다. 모든 역할이 결과를 볼 수 있다.

배경
- Sunnybrook 전문가 윤곽은 보통 단면마다 확장기 끝(ED)과 수축기 끝(ES) 두 위상에만 있다.
- 내벽 윤곽(icontour) 안쪽이 좌심실 내강이다. 면적은 cine.lv_cavity_areas로 구한다.

계산 방법 (원판 합산법, Simpson's method of discs)
1. 케이스 ED/ES 위상: 윤곽이 있는 위상 두 개를 골라, 두 위상 모두 윤곽이 있는
   단면들의 내강 면적 합이 큰 쪽을 ED, 작은 쪽을 ES로 본다.
   (여러 쌍이 가능하면 공통 단면이 많은 쌍, 그다음 면적 차이가 큰 쌍)
2. 부피 = Σ(단면 내강 면적 mm²) × 단면 간격 mm ÷ 1000 → mL
   - EDV는 ED에 윤곽이 있는 모든 단면, ESV는 ES에 윤곽이 있는 모든 단면을 더한다.
   - ES에 윤곽이 없는 단면(기저부가 내려가 판막 위가 된 단면, 심첨부 내강이 거의
     사라진 단면)은 ES 내강이 0이라고 보는 것과 같다. 두 위상 공통 단면만 쓰면
     정상인의 EDV가 작게 잡혀 박출률이 낮게 나온다. (실제 데이터로 확인)
3. 단면 간격: 단면 위치(ImagePositionPatient를 법선에 투영한 값) 차이의 중앙값.
   구할 수 없으면 SpacingBetweenSlices, 그다음 SliceThickness를 쓴다.
"""

from __future__ import annotations

from itertools import combinations

import numpy as np
import pydicom

from src.imaging import cine

NOTE = (
    "교육용 추정치입니다. 전문가 내벽 윤곽이 있는 단면만 원판 합산법(Simpson)으로 "
    "더했기 때문에 기저부·심첨부 처리, 유두근 포함 여부, 단면 간격에 따라 "
    "임상 보고 값과 다를 수 있습니다. 진단에 쓰지 마세요."
)


# ==========================================
# 1. 단면 하나: 면적 변화율
# ==========================================

def _area_key(areas) -> tuple[str, str]:
    """모든 위상에 mm² 면적이 있으면 mm², 아니면 픽셀 수를 쓴다."""

    if all(a.get("area_mm2") is not None for a in areas):
        return "area_mm2", "mm²"

    return "area_px", "px"


def slice_ed_es(areas: list[dict]) -> dict | None:
    """한 단면의 ED(면적 최대)·ES(면적 최소) 위상과 면적 변화율(FAC, %).

    areas: cine.lv_cavity_areas 결과 [{"phase", "area_px", "area_mm2"}, ...]
    윤곽 있는 위상이 2개 미만이면 None.
    """

    if len(areas) < 2:
        return None

    key, unit = _area_key(areas)
    ordered = sorted(areas, key=lambda a: (a[key], a["phase"]))
    es, ed = ordered[0], ordered[-1]

    if ed[key] <= 0:
        return None

    fac = (ed[key] - es[key]) / ed[key] * 100

    return {
        "ed_phase": ed["phase"],
        "es_phase": es["phase"],
        "ed_area": ed[key],
        "es_area": es[key],
        "unit": unit,
        "fac": round(fac, 1),
    }


# ==========================================
# 2. 단면 간격
# ==========================================

def _slice_depths(series) -> list[float]:
    """단면 순서대로 법선 방향 위치(mm)."""

    depths = []

    for slice_no in sorted(series):
        header = cine.read_cine_header(series[slice_no][0].path)
        normal = cine._normal(header["orientation"])
        depths.append(float(np.dot(normal, header["position"])))

    return depths


def _header_spacing(path) -> float | None:
    """헤더의 SpacingBetweenSlices, 없으면 SliceThickness."""

    ds = pydicom.dcmread(str(path), stop_before_pixels=True)

    for keyword in ("SpacingBetweenSlices", "SliceThickness"):
        try:
            value = float(ds.get(keyword))
        except (TypeError, ValueError):
            continue

        if value > 0:
            return value

    return None


def slice_spacing_mm(series) -> float | None:
    """단면 간격(mm). 위치 차이의 중앙값 → SpacingBetweenSlices → SliceThickness."""

    if not series:
        return None

    try:
        diffs = np.abs(np.diff(_slice_depths(series)))
    except (AttributeError, KeyError, TypeError, ValueError):
        # 위치·방향 태그가 없거나 잘못되면 헤더 값으로 대신한다.
        diffs = np.array([])

    diffs = diffs[diffs > cine.SLICE_TOLERANCE_MM]

    if diffs.size:
        return round(float(np.median(diffs)), 2)

    first = series[min(series)][0].path
    return _header_spacing(first)


# ==========================================
# 3. 케이스 ED/ES 위상과 부피
# ==========================================

def choose_case_ed_es(areas_by_slice: dict[int, dict[int, float]]) -> dict | None:
    """케이스 ED/ES 위상을 고른다.

    areas_by_slice: {단면 번호: {위상: 내강 면적 mm²}}
    Returns: {"ed_phase", "es_phase", "paired_slices": [...]} 또는 None
    """

    phases = sorted({p for areas in areas_by_slice.values() for p in areas})
    best = None

    for a, b in combinations(phases, 2):
        common = sorted(
            s for s, areas in areas_by_slice.items() if a in areas and b in areas
        )

        if not common:
            continue

        total_a = sum(areas_by_slice[s][a] for s in common)
        total_b = sum(areas_by_slice[s][b] for s in common)
        ed, es = (a, b) if total_a >= total_b else (b, a)
        score = (len(common), abs(total_a - total_b))

        # 점수가 같으면 먼저 나온(위상 번호가 작은) 쌍을 유지해 결과를 고정한다.
        if best is None or score > best[0]:
            best = (score, ed, es, common)

    if best is None:
        return None

    _, ed, es, common = best
    return {"ed_phase": ed, "es_phase": es, "paired_slices": common}


def lv_volumes(areas_by_slice: dict[int, dict[int, float]], spacing_mm) -> dict:
    """단면별 내강 면적(mm²)과 단면 간격으로 EDV·ESV·SV·EF를 계산한다.

    계산할 수 없으면 {"error": 한국어 안내}.
    """

    if not any(areas_by_slice.values()):
        return {"error": "전문가 내벽 윤곽이 없어 좌심실 부피를 계산할 수 없습니다."}

    chosen = choose_case_ed_es(areas_by_slice)

    if chosen is None:
        return {
            "error": "확장기 끝(ED)과 수축기 끝(ES) 두 위상에 모두 윤곽이 있는 "
            "단면이 없어 계산할 수 없습니다."
        }

    if spacing_mm is None or spacing_mm <= 0:
        return {"error": "단면 간격 정보가 없어 좌심실 부피를 계산할 수 없습니다."}

    ed, es = chosen["ed_phase"], chosen["es_phase"]
    per_slice = []

    for slice_no in sorted(areas_by_slice):
        areas = areas_by_slice[slice_no]

        if ed in areas or es in areas:
            per_slice.append({
                "slice": slice_no,
                "ed_area_mm2": areas.get(ed),
                "es_area_mm2": areas.get(es),
            })

    ed_total = sum(row["ed_area_mm2"] or 0 for row in per_slice)
    es_total = sum(row["es_area_mm2"] or 0 for row in per_slice)
    edv = ed_total * spacing_mm / 1000
    esv = es_total * spacing_mm / 1000

    if edv <= 0:
        return {"error": "확장기 끝 부피가 0이라 박출률을 계산할 수 없습니다."}

    return {
        "ed_phase": ed,
        "es_phase": es,
        "edv_ml": round(edv, 1),
        "esv_ml": round(esv, 1),
        "sv_ml": round(edv - esv, 1),
        "ef_pct": round((edv - esv) / edv * 100, 1),
        "spacing_mm": spacing_mm,
        "slices_used": [row["slice"] for row in per_slice],
        "paired_slices": chosen["paired_slices"],
        "per_slice": per_slice,
        "note": NOTE,
    }


def case_lv_function(series, contour_root, case_id) -> dict:
    """케이스 전체의 좌심실 기능 추정치.

    series: cine.group_case_cine 결과 {단면 번호: [CineFrame, ...]}
    Returns: lv_volumes 결과 또는 {"error": 한국어 안내}
    """

    if not series:
        return {"error": "영상이 없어 좌심실 부피를 계산할 수 없습니다."}

    areas_by_slice = {}

    for slice_no, frames in series.items():
        areas = cine.lv_cavity_areas(frames, contour_root, case_id)

        if not areas:
            continue

        if any(a["area_mm2"] is None for a in areas):
            return {
                "error": "픽셀 간격(PixelSpacing) 정보가 없어 좌심실 부피를 "
                "계산할 수 없습니다."
            }

        areas_by_slice[slice_no] = {a["phase"]: a["area_mm2"] for a in areas}

    if not areas_by_slice:
        return {"error": "전문가 내벽 윤곽이 없어 좌심실 부피를 계산할 수 없습니다."}

    return lv_volumes(areas_by_slice, slice_spacing_mm(series))
