import numpy as np
import pydicom
import pytest
from pydicom.dataset import FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

from src.imaging import cine, lv_function

# SC-HF-I-01의 실제 방향. n·p가 클수록 기저부(단면 1)이다.
ORIENTATION = [-0.105, 0.346, -0.932, -0.733, -0.660, -0.163]
SIZE = 32


# ==========================================
# 1. 단면 하나 (FAC)
# ==========================================

def test_slice_ed_es_uses_largest_and_smallest_area():
    areas = [
        {"phase": 1, "area_px": 400, "area_mm2": 800.0},
        {"phase": 8, "area_px": 100, "area_mm2": 200.0},
        {"phase": 20, "area_px": 300, "area_mm2": 600.0},
    ]
    result = lv_function.slice_ed_es(areas)

    assert result == {
        "ed_phase": 1, "es_phase": 8, "ed_area": 800.0, "es_area": 200.0,
        "unit": "mm²", "fac": 75.0,
    }


def test_slice_ed_es_falls_back_to_pixels_and_needs_two_phases():
    areas = [
        {"phase": 2, "area_px": 90, "area_mm2": None},
        {"phase": 9, "area_px": 30, "area_mm2": None},
    ]
    result = lv_function.slice_ed_es(areas)

    assert result["unit"] == "px" and result["fac"] == pytest.approx(66.7)
    assert lv_function.slice_ed_es(areas[:1]) is None
    assert lv_function.slice_ed_es([]) is None


# ==========================================
# 2. ED/ES 선택과 부피 (면적만으로)
# ==========================================

def test_choose_case_ed_es_prefers_most_common_pair():
    areas_by_slice = {
        1: {20: 900.0},  # ED에만 윤곽
        2: {8: 300.0, 20: 1000.0},
        3: {8: 200.0, 20: 800.0},
        4: {5: 50.0, 8: 150.0},  # 한 단면에만 있는 위상 5
    }
    chosen = lv_function.choose_case_ed_es(areas_by_slice)

    assert chosen == {"ed_phase": 20, "es_phase": 8, "paired_slices": [2, 3]}
    assert lv_function.choose_case_ed_es({1: {20: 1.0}, 2: {8: 1.0}}) is None


def test_lv_volumes_simpson():
    areas_by_slice = {
        1: {20: 1000.0},  # 기저부: ES에는 윤곽 없음 → ES 내강 0으로 본다
        2: {8: 500.0, 20: 2000.0},
        3: {8: 300.0, 20: 1500.0},
        4: {},
    }
    result = lv_function.lv_volumes(areas_by_slice, 10.0)

    # EDV = (1000+2000+1500) × 10 / 1000, ESV = (500+300) × 10 / 1000
    assert result["ed_phase"] == 20 and result["es_phase"] == 8
    assert result["edv_ml"] == 45.0
    assert result["esv_ml"] == 8.0
    assert result["sv_ml"] == 37.0
    assert result["ef_pct"] == pytest.approx(82.2)
    assert result["slices_used"] == [1, 2, 3]
    assert result["paired_slices"] == [2, 3]
    assert result["per_slice"][0] == {"slice": 1, "ed_area_mm2": 1000.0, "es_area_mm2": None}
    assert "교육용" in result["note"]


def test_lv_volumes_errors():
    assert "윤곽이 없어" in lv_function.lv_volumes({}, 10.0)["error"]
    assert "윤곽이 없어" in lv_function.lv_volumes({1: {}}, 10.0)["error"]
    assert "두 위상" in lv_function.lv_volumes({1: {20: 5.0}}, 10.0)["error"]
    pair = {1: {8: 1.0, 20: 2.0}}
    assert "단면 간격" in lv_function.lv_volumes(pair, None)["error"]
    assert "단면 간격" in lv_function.lv_volumes(pair, 0)["error"]


def test_lv_volumes_is_deterministic():
    areas_by_slice = {1: {3: 100.0, 7: 100.0, 9: 100.0}, 2: {3: 50.0, 7: 50.0, 9: 50.0}}
    first = lv_function.lv_volumes(areas_by_slice, 8.0)

    assert first == lv_function.lv_volumes(dict(reversed(areas_by_slice.items())), 8.0)
    assert (first["ed_phase"], first["es_phase"]) == (3, 7)


# ==========================================
# 3. 가짜 DICOM + 윤곽 파일로 케이스 전체
# ==========================================

def write_dicom(path, depth, trigger, spacing=(1.0, 1.0), **tags):
    ds = pydicom.Dataset()
    ds.file_meta = FileMetaDataset()
    ds.file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    ds.file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.4"
    ds.file_meta.MediaStorageSOPInstanceUID = generate_uid()
    ds.SOPInstanceUID = ds.file_meta.MediaStorageSOPInstanceUID
    ds.Modality = "MR"
    ds.ImageOrientationPatient = ORIENTATION
    ds.ImagePositionPatient = list(cine._normal(ORIENTATION) * depth)
    ds.TriggerTime = trigger
    ds.InstanceNumber = 1
    if spacing is not None:
        ds.PixelSpacing = list(spacing)
    for key, value in tags.items():
        setattr(ds, key, value)
    ds.Rows = ds.Columns = SIZE
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsAllocated = ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    ds.PixelData = np.zeros((SIZE, SIZE), np.uint16).tobytes()
    ds.save_as(path, enforce_file_format=True)


def write_square(contour_dir, stem, side):
    """한 변 side 칸짜리 정사각형 내벽 윤곽. 채운 면적은 (side + 1)² 픽셀."""

    corners = [[2.0, 2.0], [2.0 + side, 2.0], [2.0 + side, 2.0 + side], [2.0, 2.0 + side]]
    np.savetxt(contour_dir / f"{stem}-icontour-manual.txt", corners)


def make_case(tmp_path, contours, depths=(-10.0, -20.0, -30.0), phases=3, **tags):
    """contours: {(단면 인덱스, 위상 인덱스): 정사각형 한 변}. 단면 0이 기저부."""

    dicom_dir = tmp_path / "dicom" / "CASE" / "DICOM"
    contour_dir = tmp_path / "contours" / "CASE" / "contours-manual" / "IRCCI-expert"
    dicom_dir.mkdir(parents=True)
    contour_dir.mkdir(parents=True)

    for s, depth in enumerate(depths):
        for p in range(phases):
            stem = f"IM-{s}-{p}"
            write_dicom(dicom_dir / f"{stem}.dcm", depth, 20.0 + 40.0 * p, **tags)
            if (s, p) in contours:
                write_square(contour_dir, stem, contours[(s, p)])

    series = cine.group_case_cine(tmp_path / "dicom", "CASE")
    return series, tmp_path / "contours"


def test_case_lv_function_from_files(tmp_path):
    # 위상 3(인덱스 2)이 ED, 위상 1(인덱스 0)이 ES. 심첨부(단면 3)는 ED에만 윤곽.
    contours = {(0, 0): 9, (0, 2): 19, (1, 0): 9, (1, 2): 19, (2, 2): 9}
    series, contour_root = make_case(tmp_path, contours)
    result = lv_function.case_lv_function(series, contour_root, "CASE")

    assert "error" not in result
    assert result["ed_phase"] == 3 and result["es_phase"] == 1
    assert result["spacing_mm"] == 10.0
    # 면적: ED 400, 400, 100 / ES 100, 100 (mm², 픽셀 간격 1mm)
    assert result["edv_ml"] == 9.0
    assert result["esv_ml"] == 2.0
    assert result["sv_ml"] == 7.0
    assert result["ef_pct"] == pytest.approx(77.8)
    assert result["slices_used"] == [1, 2, 3]
    assert result["paired_slices"] == [1, 2]
    assert result["per_slice"][2] == {"slice": 3, "ed_area_mm2": 400.0 / 4, "es_area_mm2": None}

    # 단면 하나의 FAC
    fac = lv_function.slice_ed_es(cine.lv_cavity_areas(series[1], contour_root, "CASE"))
    assert fac["ed_phase"] == 3 and fac["fac"] == 75.0


def test_case_lv_function_uses_pixel_spacing(tmp_path):
    contours = {(0, 0): 9, (0, 1): 19}
    series, contour_root = make_case(
        tmp_path, contours, depths=(-10.0, -18.0), phases=2, PixelSpacing=[2.0, 2.0]
    )
    result = lv_function.case_lv_function(series, contour_root, "CASE")

    # 면적 ×4, 간격 8mm: EDV = 1600 × 8 / 1000, ESV = 400 × 8 / 1000
    assert result["spacing_mm"] == 8.0
    assert (result["edv_ml"], result["esv_ml"]) == (12.8, 3.2)
    assert result["ef_pct"] == 75.0


def test_spacing_falls_back_to_header(tmp_path):
    # 단면이 하나뿐이면 위치 차이를 구할 수 없다.
    series, _ = make_case(tmp_path / "a", {}, depths=(-10.0,), phases=2,
                          SpacingBetweenSlices=9.0, SliceThickness=7.0)
    assert lv_function.slice_spacing_mm(series) == 9.0

    series, _ = make_case(tmp_path / "b", {}, depths=(-10.0,), phases=2, SliceThickness=7.0)
    assert lv_function.slice_spacing_mm(series) == 7.0

    series, _ = make_case(tmp_path / "c", {}, depths=(-10.0,), phases=2)
    assert lv_function.slice_spacing_mm(series) is None
    assert lv_function.slice_spacing_mm({}) is None


def test_case_lv_function_errors(tmp_path):
    assert "영상이 없어" in lv_function.case_lv_function({}, tmp_path, "CASE")["error"]

    series, contour_root = make_case(tmp_path / "none", {})
    assert "윤곽이 없어" in lv_function.case_lv_function(series, contour_root, "CASE")["error"]

    series, contour_root = make_case(tmp_path / "one", {(0, 2): 9, (1, 2): 9})
    assert "두 위상" in lv_function.case_lv_function(series, contour_root, "CASE")["error"]

    series, contour_root = make_case(
        tmp_path / "nospacing", {(0, 0): 5, (0, 2): 9}, spacing=None
    )
    assert "PixelSpacing" in lv_function.case_lv_function(series, contour_root, "CASE")["error"]

    # 단면 하나 + 헤더 간격 없음
    series, contour_root = make_case(
        tmp_path / "nogap", {(0, 0): 5, (0, 1): 9}, depths=(-10.0,), phases=2
    )
    assert "단면 간격" in lv_function.case_lv_function(series, contour_root, "CASE")["error"]


def test_case_lv_function_uses_contour_root_and_case_id(tmp_path, monkeypatch):
    calls = []

    def fake_areas(frames, contour_root, case_id):
        calls.append((contour_root, case_id))
        return [{"phase": 1, "area_px": 10, "area_mm2": 10.0},
                {"phase": 2, "area_px": 20, "area_mm2": 20.0}]

    monkeypatch.setattr(lv_function.cine, "lv_cavity_areas", fake_areas)
    monkeypatch.setattr(lv_function, "slice_spacing_mm", lambda series: 5.0)

    result = lv_function.case_lv_function({1: ["f"], 2: ["g"]}, "ROOT", "SC-N-02")

    assert calls == [("ROOT", "SC-N-02")] * 2
    assert result["edv_ml"] == 0.2 and result["esv_ml"] == 0.1 and result["ef_pct"] == 50.0
