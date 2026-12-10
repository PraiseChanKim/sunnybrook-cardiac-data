import base64
import json
import os
import random
import shutil
import subprocess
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

# 플레이어 HTML 테스트용 2x2 PNG
TINY_PNG = cine_view.encode_png_base64(np.zeros((2, 2), np.uint8))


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


def test_player_uses_team_colors_and_round_button():
    html = cine_view.build_player_html([TINY_PNG] * 3, [True, False, True])

    assert f"background: {cine_view.ACCENT_COLOR}" in html  # 재생 버튼
    assert f"accent-color: {cine_view.ACCENT_COLOR}" in html  # 슬라이더
    assert f"background: {cine_view.CONTOUR_DOT_COLOR}" in html  # 윤곽 위상 점
    assert cine_view.ACCENT_COLOR == "#d0393e"
    assert cine_view.CONTOUR_DOT_COLOR == "#ff999c"
    # 예전 색(초록 점, 다른 빨강)은 남아 있지 않아야 한다.
    assert "rgb(0, 220, 120)" not in html
    assert "rgb(207, 66, 80)" not in html

    # 지름 36px 원형 버튼, 아이콘은 ▶ / ❚❚
    assert "width: 36px; height: 36px" in html
    assert "border-radius: 50%; cursor: pointer" in html
    assert "&#9654;" in html and "&#10074;&#10074;" in html


def test_player_default_speed_is_half():
    html = cine_view.build_player_html([TINY_PNG] * 2)

    assert cine_view.SPEEDS == (0.5, 1.0, 2.0)
    assert cine_view.DEFAULT_SPEED == 0.5
    assert '<option value="0.5" selected>0.5x</option>' in html
    assert '<option value="1.0">1x</option>' in html
    assert '<option value="2.0">2x</option>' in html
    assert html.count(" selected") == 1


def test_state_key_format_and_escaping():
    assert cine_view.cine_state_key("SC-HF-I-01", 3) == "cine:SC-HF-I-01:3"
    assert cine_view.cine_state_key("SC-HF-I-01 · 단면 3", "3") == "cine:SC-HF-I-01 · 단면 3:3"

    # state_key가 없으면 null로 넣어 저장·복원을 하지 않는다.
    assert "const stateKey = null;" in cine_view.build_player_html([TINY_PNG])

    html = cine_view.build_player_html([TINY_PNG], state_key="cine:CASE:2")
    assert 'const stateKey = "cine:CASE:2";' in html
    assert "sessionStorage" in html

    # 제목 등에서 온 키에 </script>가 있어도 스크립트가 끊기지 않아야 한다.
    html = cine_view.build_player_html([TINY_PNG], state_key="cine:</script><b>&:1")
    assert html.count("</script>") == 1
    assert "\\u003c/script\\u003e\\u003cb\\u003e\\u0026" in html


# 플레이어 스크립트를 가짜 DOM에서 돌려 sessionStorage 저장·복원을 확인하는 node 스크립트
NODE_HARNESS = r"""
const fs = require("fs");
const [scriptPath, storagePath, action] = process.argv.slice(2);
const storage = JSON.parse(fs.readFileSync(storagePath, "utf8"));
const elements = {};
function el(id) {
  if (!elements[id]) {
    elements[id] = { id, value: id === "speed" ? "0.5" : "", innerHTML: "", textContent: "",
                     src: "", listeners: {},
                     addEventListener(type, fn) { this.listeners[type] = fn; } };
  }
  return elements[id];
}
global.document = { getElementById: el };
global.Image = function () {};
global.window = { sessionStorage: {
  getItem: k => (k in storage ? storage[k] : null),
  setItem: (k, v) => { storage[k] = String(v); },
} };
global.setInterval = () => 1;
global.clearInterval = () => {};
eval(fs.readFileSync(scriptPath, "utf8"));
if (action.startsWith("key:")) {  // 플레이어에서 키를 누른다 (쉼표로 여러 개)
  for (const key of action.slice(4).split(",")) {
    el("player").listeners.keydown({ key, target: null, preventDefault() {} });
  }
} else if (action) {  // 슬라이더를 action 위상으로 옮긴다
  el("slider").value = action;
  el("slider").listeners.input();
}
console.log(JSON.stringify({ label: el("label").textContent, storage }));
"""


def run_player_script(tmp_path, html, storage, action=""):
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    (tmp_path / "player.js").write_text(script, encoding="utf-8")
    (tmp_path / "storage.json").write_text(json.dumps(storage), encoding="utf-8")
    (tmp_path / "harness.js").write_text(NODE_HARNESS, encoding="utf-8")
    result = subprocess.run(
        ["node", str(tmp_path / "harness.js"), str(tmp_path / "player.js"),
         str(tmp_path / "storage.json"), action],
        capture_output=True, text=True, timeout=30, check=True,
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없음")
def test_player_script_saves_and_restores_phase(tmp_path):
    key = "cine:CASE:2"
    html = cine_view.build_player_html([TINY_PNG] * 5, start_phase=2, state_key=key)

    # 처음 열면 start_phase에서 시작하고 그 위상을 저장한다.
    first = run_player_script(tmp_path, html, {})
    assert first["label"].startswith("위상 2 / 5")
    assert first["storage"] == {key: "2"}

    # 슬라이더로 위상을 바꾸면 저장된다.
    moved = run_player_script(tmp_path, html, first["storage"], action="4")
    assert moved["storage"][key] == "4"

    # 다시 그리면(rerun) 저장된 위상에서 시작한다.
    again = run_player_script(tmp_path, html, moved["storage"])
    assert again["label"].startswith("위상 4 / 5")

    # 범위 밖이거나 잘못된 값은 무시하고 start_phase를 쓴다.
    for bad in ("9", "0", "abc"):
        result = run_player_script(tmp_path, html, {key: bad})
        assert result["label"].startswith("위상 2 / 5")

    # 다른 단면 키는 건드리지 않는다.
    other = run_player_script(tmp_path, html, {"cine:CASE:3": "5"})
    assert other["storage"] == {"cine:CASE:3": "5", key: "2"}

    # state_key가 없으면 저장하지 않는다.
    plain = cine_view.build_player_html([TINY_PNG] * 5, start_phase=2)
    assert run_player_script(tmp_path, plain, {key: "4"})["storage"] == {key: "4"}


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없음")
def test_player_keyboard_shortcuts(tmp_path):
    html = cine_view.build_player_html([TINY_PNG] * 5, start_phase=2)
    assert 'tabindex="0"' in html

    def label(keys):
        return run_player_script(tmp_path, html, {}, action="key:" + keys)["label"]

    assert label("ArrowRight").startswith("위상 3 / 5")
    assert label("ArrowLeft").startswith("위상 1 / 5")
    assert label("ArrowLeft,ArrowLeft").startswith("위상 5 / 5")  # 반복 재생이면 처음↔끝을 잇는다
    assert label("End").startswith("위상 5 / 5")
    assert label("End,Home").startswith("위상 1 / 5")
    assert label("End,ArrowRight").startswith("위상 1 / 5")

    no_loop = cine_view.build_player_html([TINY_PNG] * 5, start_phase=5, loop=False)
    assert run_player_script(tmp_path, no_loop, {}, action="key:ArrowRight")["label"].startswith("위상 5 / 5")


@pytest.mark.skipif(shutil.which("node") is None, reason="node가 없음")
def test_player_phase_markers(tmp_path):
    html = cine_view.build_player_html(
        [TINY_PNG] * 5, start_phase=1, markers={1: "ED", 4: "ES", 9: "밖", 2: " "}
    )
    assert run_player_script(tmp_path, html, {})["label"] == "위상 1 / 5 · ED"
    assert run_player_script(tmp_path, html, {}, action="4")["label"] == "위상 4 / 5 · ES"
    assert run_player_script(tmp_path, html, {}, action="2")["label"] == "위상 2 / 5"
    # 표시 글자도 스크립트를 끊지 못한다.
    bad = cine_view.build_player_html([TINY_PNG], markers={1: "</script>"})
    assert bad.count("</script>") == 1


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
