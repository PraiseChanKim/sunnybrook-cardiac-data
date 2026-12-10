import base64
import os
import random
from pathlib import Path

import numpy as np
import pydicom
import pytest
from pydicom.dataset import FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

from src.imaging import cine
from src.ui import cine_view

ROOT = Path(__file__).resolve().parents[1]
# 데이터 위치: 환경변수 SUNNYBROOK_DATA(data 폴더) 또는 저장소의 data/
DATA_ROOT = Path(os.environ.get("SUNNYBROOK_DATA", ROOT / "data"))
DICOM_ROOTS = list(DATA_ROOT.glob("*/*/TrainingDataDICOM"))
CONTOUR_ROOTS = list(DATA_ROOT.glob("*/*/TrainingDataContours"))

# SC-HF-I-01의 실제 방향. 법선이 기저부 쪽(오른쪽·뒤·위)을 향한다.
ORIENTATION = [-0.105, 0.346, -0.932, -0.733, -0.660, -0.163]


def header(name, depth, trigger, orientation=ORIENTATION, instance=0):
    """법선 방향 위치가 depth(mm)인 가짜 헤더."""

    normal = cine._normal(orientation)
    return {
        "path": Path(name),
        "orientation": list(orientation),
        "position": list(normal * depth),
        "trigger_time": trigger,
        "instance_number": instance,
    }


def fake_case(slices=3, phases=4, seed=0):
    """단면마다 TriggerTime이 조금씩 다른 가짜 케이스. 파일명은 일부러 뒤섞는다."""

    headers = []
    for s in range(slices):
        for p in range(phases):
            headers.append(
                header(
                    f"F{random.Random(s * 100 + p).randint(0, 9999):04d}-s{s}-p{p}.dcm",
                    depth=-40.0 - 10.0 * s,  # n·p가 클수록 기저부
                    trigger=20.0 + 37.5 * p + s * 0.7,
                )
            )
    random.Random(seed).shuffle(headers)
    return headers


def test_group_slices_and_phases_from_headers():
    series = cine.group_cine_headers(fake_case(3, 4))

    assert cine.series_shape(series) == (3, 4)
    for slice_no, frames in series.items():
        assert [f.phase for f in frames] == [1, 2, 3, 4]
        assert [f.path.name.split("-")[-1] for f in frames] == [
            "p0.dcm", "p1.dcm", "p2.dcm", "p3.dcm"
        ]
        # 단면 1 = 기저부 = n·p가 가장 큰 단면 (s0)
        assert all(f"-s{slice_no - 1}-" in f.path.name for f in frames)
        trigger = [f.trigger_time for f in frames]
        assert trigger == sorted(trigger)


def test_flipped_normal_keeps_base_first():
    # 행/열 방향을 바꿔 법선 부호가 뒤집혀도 해부학적 방향으로 판단해야 한다.
    flipped = ORIENTATION[3:] + ORIENTATION[:3]
    headers = [
        header("base.dcm", 0, 10, flipped),
        header("apex.dcm", 0, 10, flipped),
    ]
    normal = cine._normal(flipped)
    apex = cine.APEX_DIRECTION_LPS
    headers[0]["position"] = list(-apex * 30)  # 기저부: 심첨부 반대쪽
    headers[1]["position"] = list(apex * 30)
    assert np.dot(normal, apex) > 0  # 원래와 반대 부호

    series = cine.group_cine_headers(headers)
    assert series[1][0].path.name == "base.dcm"
    assert series[2][0].path.name == "apex.dcm"


def test_tolerance_and_tie_break():
    headers = [
        header("b.dcm", -10.0, 30.0, instance=2),
        header("a.dcm", -10.2, 30.0, instance=1),  # 0.2mm 차이는 같은 단면
        header("c.dcm", -20.0, 30.0),
    ]
    series = cine.group_cine_headers(headers)
    assert [f.path.name for f in series[1]] == ["a.dcm", "b.dcm"]
    assert [f.path.name for f in series[2]] == ["c.dcm"]


def test_other_orientation_is_ignored():
    headers = fake_case(2, 3) + [
        header("long-axis.dcm", 0, 10, [1, 0, 0, 0, 0, -1])
    ]
    series = cine.group_cine_headers(headers)
    assert cine.series_shape(series) == (2, 3)
    assert cine.find_frame_position(series, "long-axis.dcm") is None


def test_find_frame_position_and_interval():
    series = cine.group_cine_headers(fake_case(3, 4))
    target = series[2][2]
    assert cine.find_frame_position(series, target.path) == (2, 3)
    assert cine.find_frame_position(series, Path("/other/dir") / target.path.name) == (2, 3)
    assert cine.find_frame_position(series, "nothing.dcm") is None
    assert cine.frame_interval_ms(series[1]) == pytest.approx(37.5)
    assert cine.group_cine_headers([]) == {}


def write_dicom(path, depth, trigger, value):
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
    ds.PixelSpacing = [1.5, 1.5]
    ds.Rows = ds.Columns = 16
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsAllocated = ds.BitsStored = 16
    ds.HighBit = 15
    ds.PixelRepresentation = 0
    pixels = np.zeros((16, 16), np.uint16)
    pixels[4:12, 4:12] = value
    ds.PixelData = pixels.tobytes()
    ds.save_as(path, enforce_file_format=True)


def test_files_frames_overlay_and_area(tmp_path):
    dicom_dir = tmp_path / "dicom" / "CASE" / "DICOM"
    dicom_dir.mkdir(parents=True)
    # 파일명 순서와 실제 순서가 반대가 되게 만든다.
    write_dicom(dicom_dir / "IM-0003.dcm", -10, 20.0, 100)
    write_dicom(dicom_dir / "IM-0002.dcm", -10, 60.0, 200)
    write_dicom(dicom_dir / "IM-0001.dcm", -20, 20.0, 300)

    contour_dir = tmp_path / "contours" / "CASE" / "contours-manual" / "IRCCI-expert"
    contour_dir.mkdir(parents=True)
    np.savetxt(
        contour_dir / "IM-0002-icontour-manual.txt",
        [[2.0, 2.0], [12.0, 2.0], [12.0, 12.0], [2.0, 12.0]],
    )

    series = cine.group_case_cine(tmp_path / "dicom", "CASE")
    assert [f.path.name for f in series[1]] == ["IM-0003.dcm", "IM-0002.dcm"]
    assert [f.path.name for f in series[2]] == ["IM-0001.dcm"]

    images, has_contour = cine.load_slice_frames(
        series[1], contour_root=tmp_path / "contours", case_id="CASE", overlay=True
    )
    assert has_contour == [False, True]
    assert images[0].ndim == 2 and images[0].dtype == np.uint8
    assert images[1].shape == (16, 16, 3)

    plain, flags = cine.load_slice_frames(
        series[1], contour_root=tmp_path / "contours", case_id="CASE"
    )
    assert flags == [False, True] and plain[1].ndim == 2

    areas = cine.lv_cavity_areas(series[1], tmp_path / "contours", "CASE")
    assert [a["phase"] for a in areas] == [2]
    assert areas[0]["area_px"] == 121
    assert areas[0]["area_mm2"] == pytest.approx(121 * 2.25, abs=0.1)


def test_player_html():
    b64 = cine_view.encode_png_base64(np.zeros((4, 4), np.uint8))
    assert base64.b64decode(b64).startswith(b"\x89PNG")

    html = cine_view.build_player_html(
        [b64] * 5, [False, True, False, False, True], size=200, interval_ms=37.5,
        start_phase=9, title="<단면 1>",
    )
    assert html.count('class="dot"') == 2
    assert 'value="5"' in html  # 시작 위상은 범위 안으로 맞춘다
    assert "&lt;단면 1&gt;" in html
    assert "37.5" in html
    with pytest.raises(ValueError):
        cine_view.build_player_html([])


@pytest.mark.skipif(not DICOM_ROOTS, reason="data/에 Sunnybrook DICOM이 없음")
def test_real_case_sc_hf_i_01():
    dicom_root = DICOM_ROOTS[0]
    if not (dicom_root / "SC-HF-I-01").is_dir():
        pytest.skip("SC-HF-I-01이 없음")

    series = cine.group_case_cine(dicom_root, "SC-HF-I-01")
    assert cine.series_shape(series) == (12, 20)
    assert all(len(frames) == 20 for frames in series.values())

    # 이 케이스는 파일 1~20이 단면 1(기저부), 21~40이 단면 2 ... 이다.
    names = [f.path.name for f in series[1]]
    assert sorted(names) == [f"IM-0001-{i:04d}.dcm" for i in range(1, 21)]
    assert cine.find_frame_position(series, "IM-0001-0059.dcm") == (3, 19)

    if CONTOUR_ROOTS:
        areas = cine.lv_cavity_areas(series[3], CONTOUR_ROOTS[0], "SC-HF-I-01")
        assert {a["phase"] for a in areas} == {8, 19}
