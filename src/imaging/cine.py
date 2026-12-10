"""심장 cine MRI를 단면·위상 단위로 묶고 표시용 프레임을 만드는 모듈.

Streamlit에 의존하지 않는 순수 함수만 둔다. 화면은 src/ui/cine_view.py가 맡는다.

정렬 규칙 (docs/project-guide.md: "정렬은 파일명 대신 ImagePositionPatient /
ImageOrientationPatient 사용")
- 단면: ImageOrientationPatient의 두 방향 벡터를 외적해 법선 n을 구하고,
  ImagePositionPatient p와의 내적 n·p(법선 방향 위치, mm)가 같은 파일끼리 묶는다.
- 단면 순서: 심장 기저부(위) → 심첨부(아래)가 단면 1이 되게 한다. (_apex_sign 참고)
- 위상: TriggerTime은 단면마다 조금씩 달라서 케이스 전체로 묶으면 안 된다.
  단면 안에서 TriggerTime 순으로 정렬해 위상 번호 1..N을 매긴다.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

import numpy as np
import pydicom

from src.imaging.contour import calculate_contour_areas, draw_contours, load_contours
from src.imaging.dicom_loader import load_dicom

# 같은 단면으로 볼 법선 방향 위치 차이 (mm). 단면 간격은 보통 6~10mm이다.
SLICE_TOLERANCE_MM = 0.5

# 환자 좌표계(LPS: x=환자 왼쪽, y=뒤쪽, z=머리쪽)에서 좌심실 기저부→심첨부 방향의 근사.
# 심장 장축은 기저부에서 왼쪽·앞쪽·아래쪽으로 기울어 심첨부에 닿는다.
# 따라서 L(+x), 앞(-y), 아래(-z) 방향을 합친 벡터를 쓴다.
APEX_DIRECTION_LPS = np.array([1.0, -1.0, -1.0]) / np.sqrt(3.0)

# 법선과 심첨부 방향의 내적 절댓값이 이보다 작으면 방향 판단이 애매하다고 본다.
AMBIGUOUS_COS = 0.2


class CineFrame(NamedTuple):
    """한 단면 안의 프레임 하나. (위상 번호, 파일 경로, TriggerTime) 튜플처럼 쓸 수 있다."""

    phase: int
    path: Path
    trigger_time: float


# ==========================================
# 1. 헤더 읽기
# ==========================================

def list_case_dicoms(dicom_root, case_id) -> list[Path]:
    """<dicom_root>/<case_id>/DICOM/*.dcm 파일 목록 (순서는 의미 없음)."""

    return sorted((Path(dicom_root) / case_id / "DICOM").glob("*.dcm"))


def read_cine_header(path) -> dict:
    """정렬에 필요한 헤더만 빠르게 읽는다. (픽셀은 읽지 않음)"""

    ds = pydicom.dcmread(str(path), stop_before_pixels=True)

    return {
        "path": Path(path),
        "orientation": [float(v) for v in ds.ImageOrientationPatient],
        "position": [float(v) for v in ds.ImagePositionPatient],
        "trigger_time": float(ds.get("TriggerTime", 0.0) or 0.0),
        "instance_number": int(ds.get("InstanceNumber", 0) or 0),
    }


# ==========================================
# 2. 단면별 묶기와 위상 정렬
# ==========================================

def _normal(orientation) -> np.ndarray:
    """ImageOrientationPatient(행 방향 3개 + 열 방향 3개)의 단위 법선 벡터."""

    o = np.asarray(orientation, dtype=float)
    n = np.cross(o[:3], o[3:])
    norm = np.linalg.norm(n)

    if norm == 0:
        raise ValueError("ImageOrientationPatient가 올바르지 않습니다.")

    return n / norm


def _apex_sign(normal) -> float:
    """법선 위치 n·p에 곱할 부호. 곱한 값이 클수록 심첨부 쪽이다.

    근거:
    - 단축(short-axis) cine의 법선은 심장 장축과 거의 평행하다.
      법선이 심첨부 방향(APEX_DIRECTION_LPS)을 향하면 n·p가 클수록 심첨부,
      반대 방향을 향하면 n·p가 작을수록 심첨부이다.
    - 법선 부호는 촬영 장비가 행/열 방향을 어떻게 잡느냐에 따라 바뀌므로
      n·p의 크고 작음만으로는 위아래를 알 수 없다. 그래서 해부학적 방향과 비교한다.
    - Sunnybrook SC-HF-I-01: n ≈ (-0.67, 0.67, 0.32)로 오른쪽·뒤·위(기저부 쪽)를
      향한다. 그래서 n·p가 가장 큰 단면(파일 IM-0001-0001~0020)이 기저부 = 단면 1이 되고,
      전문가 윤곽이 있는 단면이 아래로 갈수록 작아지는 것과도 맞는다.
    - 법선이 장축과 크게 어긋나(|cos| < AMBIGUOUS_COS) 판단이 애매하면
      머리쪽(+z, LPS)이 더 위라는 단순 규칙으로 대신한다. 그래도 애매하면(z 성분도 0)
      n·p 오름차순을 그대로 쓴다.
    """

    cos = float(np.dot(normal, APEX_DIRECTION_LPS))

    if abs(cos) >= AMBIGUOUS_COS:
        return 1.0 if cos > 0 else -1.0

    # 애매한 경우: 아래쪽(-z)이 심첨부 쪽이라고 본다.
    if abs(normal[2]) > 1e-6:
        return 1.0 if normal[2] < 0 else -1.0

    return 1.0


def group_cine_headers(headers) -> dict[int, list[CineFrame]]:
    """read_cine_header 결과 목록을 단면 번호 → 위상 순 프레임 목록으로 묶는다.

    Returns:
        {1: [CineFrame(1, path, 18.75), CineFrame(2, path, 56.2), ...], 2: [...], ...}
        단면 1이 기저부, 마지막 단면이 심첨부 쪽이다.
    """

    headers = list(headers)

    if not headers:
        return {}

    # 방향이 다른 시리즈(예: 장축 영상)가 섞여 있으면 가장 많은 방향만 쓴다.
    orientation_groups: dict[tuple, list[dict]] = {}

    for header in headers:
        key = tuple(np.round(_normal(header["orientation"]), 2))
        orientation_groups.setdefault(key, []).append(header)

    main = max(orientation_groups.values(), key=len)
    normal = _normal(main[0]["orientation"])
    sign = _apex_sign(normal)

    # 기저부→심첨부 방향의 깊이(mm)
    for header in main:
        header["_depth"] = sign * float(np.dot(normal, header["position"]))

    main.sort(key=lambda h: h["_depth"])

    # 깊이가 가까운 파일끼리 같은 단면으로 묶는다.
    slices: list[list[dict]] = []

    for header in main:
        if slices and header["_depth"] - slices[-1][0]["_depth"] <= SLICE_TOLERANCE_MM:
            slices[-1].append(header)
        else:
            slices.append([header])

    result: dict[int, list[CineFrame]] = {}

    for slice_no, members in enumerate(slices, start=1):
        # 단면 안에서 TriggerTime 순, 같으면 InstanceNumber 순
        members.sort(key=lambda h: (h["trigger_time"], h["instance_number"]))
        result[slice_no] = [
            CineFrame(phase, h["path"], h["trigger_time"])
            for phase, h in enumerate(members, start=1)
        ]

    return result


def group_cine_files(dicom_files) -> dict[int, list[CineFrame]]:
    """DICOM 파일 경로 목록을 단면 번호 → [CineFrame(위상, 경로, TriggerTime)]으로 묶는다."""

    return group_cine_headers(read_cine_header(path) for path in dicom_files)


def group_case_cine(dicom_root, case_id) -> dict[int, list[CineFrame]]:
    """케이스 폴더 전체를 단면·위상으로 묶는다."""

    return group_cine_files(list_case_dicoms(dicom_root, case_id))


def find_frame_position(series, path) -> tuple[int, int] | None:
    """파일이 몇 번 단면·몇 번 위상인지 찾는다. 없으면 None.

    경로가 달라도 파일 이름(IM-0001-0059 등)이 같으면 같은 파일로 본다.
    """

    target = Path(path)

    for slice_no, frames in series.items():
        for frame in frames:
            if frame.path == target or frame.path.name == target.name:
                return slice_no, frame.phase

    return None


def series_shape(series) -> tuple[int, int]:
    """(단면 수, 최대 위상 수)"""

    if not series:
        return 0, 0

    return len(series), max(len(frames) for frames in series.values())


def frame_interval_ms(frames) -> float | None:
    """단면 안 TriggerTime 간격의 중앙값 (ms). 실제 속도(1x) 재생에 쓴다."""

    times = [frame.trigger_time for frame in frames]

    if len(times) < 2:
        return None

    diffs = np.diff(sorted(times))
    diffs = diffs[diffs > 0]

    return float(np.median(diffs)) if diffs.size else None


# ==========================================
# 3. 표시용 프레임과 윤곽선
# ==========================================

def frame_contours(contour_root, case_id, path) -> dict:
    """프레임 파일의 전문가 윤곽 (내벽/외벽 중 있는 것만). 없으면 빈 dict."""

    if contour_root is None or case_id is None:
        return {}

    return load_contours(contour_root, case_id, Path(path).stem)


def load_slice_frames(
    frames,
    *,
    contour_root=None,
    case_id=None,
    overlay=False,
) -> tuple[list[np.ndarray], list[bool]]:
    """한 단면의 프레임을 위상 순으로 읽어 표시용 배열로 만든다.

    Returns:
        (images, has_contour)
        images: overlay=False면 2D uint8, overlay=True면 윤곽이 있는 위상만 RGB uint8
                (나머지는 2D uint8)
        has_contour: 위상마다 전문가 윤곽(내벽 또는 외벽)이 있는지. overlay와 무관하게 채운다.
    """

    images = []
    has_contour = []

    for frame in frames:
        image, _ = load_dicom(frame.path)
        contours = frame_contours(contour_root, case_id, frame.path)

        if overlay and contours:
            image = draw_contours(image, contours)

        images.append(image)
        has_contour.append(bool(contours))

    return images, has_contour


def lv_cavity_areas(frames, contour_root, case_id) -> list[dict]:
    """윤곽이 있는 위상의 좌심실 내강(내벽 윤곽 내부) 면적.

    Returns:
        [{"phase": 3, "area_px": 812, "area_mm2": 1517.4 | None}, ...]
        area_mm2는 PixelSpacing이 있을 때만 계산한다.
    """

    results = []

    for frame in frames:
        contours = frame_contours(contour_root, case_id, frame.path)

        if "inner" not in contours:
            continue

        ds = pydicom.dcmread(str(frame.path), stop_before_pixels=True)
        area_px = calculate_contour_areas(
            (int(ds.Rows), int(ds.Columns)), {"inner": contours["inner"]}
        )["inner"]

        spacing = ds.get("PixelSpacing")
        area_mm2 = (
            None
            if spacing is None
            else round(area_px * float(spacing[0]) * float(spacing[1]), 1)
        )

        results.append(
            {"phase": frame.phase, "area_px": area_px, "area_mm2": area_mm2}
        )

    return results
