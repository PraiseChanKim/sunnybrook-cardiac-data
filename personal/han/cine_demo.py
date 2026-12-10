"""cine 플레이어 확인용 데모.

실행: streamlit run personal/han/cine_demo.py --server.port 8600
데이터 위치는 환경변수 SUNNYBROOK_DATA(data 폴더) 또는 저장소의 data/.
"""

import os
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.imaging import cine  # noqa: E402
from src.ui import cine_view  # noqa: E402

DATA = Path(os.environ.get("SUNNYBROOK_DATA", ROOT / "data"))
dicom_roots = list(DATA.glob("*/*/TrainingDataDICOM"))
contour_roots = list(DATA.glob("*/*/TrainingDataContours"))

st.title("cine 플레이어 데모")

if not dicom_roots:
    st.error(f"DICOM 데이터가 없습니다: {DATA}")
    st.stop()

dicom_root = dicom_roots[0]
contour_root = contour_roots[0] if contour_roots else None
case_ids = sorted(p.name for p in dicom_root.iterdir() if p.is_dir())

case_id = st.selectbox("케이스", case_ids)
series = cine_view.load_case_series(str(dicom_root), case_id)
slices, phases = cine.series_shape(series)
st.caption(f"단면 {slices}개 × 위상 {phases}개 (단면 1 = 기저부)")

slice_no = st.selectbox("단면", list(series), format_func=lambda n: f"단면 {n}")
overlay = st.checkbox("전문가 윤곽 표시", value=True)

has_contour = cine_view.render_cine_player(
    series[slice_no],
    case_id=case_id,
    contour_root=contour_root,
    overlay=overlay,
    size=384,
    title=f"{case_id} · 단면 {slice_no}",
)

if contour_root is not None:
    areas = cine.lv_cavity_areas(series[slice_no], contour_root, case_id)
    if areas:
        st.write("좌심실 내강 면적 (윤곽 있는 위상)")
        st.dataframe(areas, hide_index=True)
