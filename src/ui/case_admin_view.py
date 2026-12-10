"""케이스 관리 화면 (등록·관리 담당자): 새 케이스 등록 + 영상 저장, 케이스 검색.

app.py:
    from src.ui.case_admin_view import render_case_admin
    render_case_admin(user, role, train_dir=TRAIN_DIR)

과제 요구사항 "영상 저장·검색·조회"의 저장·검색 부분이다.
- 등록 순서: 올린 파일을 먼저 전부 검사 → Firestore에 케이스 문서 생성(접수) → 서버 data/에 영상 저장.
  파일이 잘못되었으면 케이스 문서를 만들지 않아, 영상 없는 케이스가 남지 않게 한다.
- 권한은 cases.register_case와 storage.save_case_dicoms가 서버 역할로 다시 확인한다.
"""

from __future__ import annotations

import streamlit as st

from src.backend import cases, storage, users
from src.backend.firebase_client import FirebaseConfigError
from src.review.review_status import STATUS_LABELS
from src.ui.cine_view import load_case_series

_MSG_KEY = "case_admin_msg"
_EXAM_TYPES = ["cine MRI", "Delayed Enhancement", "기타"]


def _register(actor_uid: str, train_dir) -> None:
    case_id = st.session_state.get("new_case_id", "").strip()
    exam_type = st.session_state.get("new_exam_type", _EXAM_TYPES[0])
    uploads = st.session_state.get("new_case_files") or []
    if not uploads:
        st.session_state[_MSG_KEY] = ("error", "DICOM 파일을 하나 이상 올리세요.")
        return
    files = [(f.name, f.getvalue()) for f in uploads]
    try:
        storage.check_dicom_files(files)  # 1) 저장 전에 파일부터 전부 검사
        cases.register_case(actor_uid, case_id, exam_type)  # 2) 케이스 문서 (접수)
        saved = storage.save_case_dicoms(actor_uid, case_id, files, train_dir=train_dir)  # 3) 영상
    except (storage.StorageError, cases.CaseError, users.UserError, FirebaseConfigError) as e:
        st.session_state[_MSG_KEY] = ("error", str(e))
        return
    load_case_series.clear()  # 새 영상이 뷰어에 바로 보이도록 묶음 캐시를 비운다
    st.session_state[_MSG_KEY] = (
        "success", f"{case_id}을(를) 접수했습니다. 영상 {len(saved)}장을 저장했습니다.")
    st.session_state["new_case_id"] = ""
    st.session_state["new_case_files_ver"] = st.session_state.get("new_case_files_ver", 0) + 1


def render_case_admin(user, role: str, *, train_dir) -> None:
    msg = st.session_state.pop(_MSG_KEY, None)
    if msg:
        getattr(st, msg[0])(msg[1])

    left, right = st.columns([2, 3], gap="large")

    with left:
        st.markdown("#### 새 케이스 등록")
        st.text_input("케이스 ID", key="new_case_id", placeholder="SC-HF-I-50",
                      help="영문·숫자·-·_ 만 쓸 수 있습니다. 서버 폴더 이름으로도 씁니다.")
        st.selectbox("검사 구분", _EXAM_TYPES, key="new_exam_type")
        # 등록에 성공하면 업로더를 비우기 위해 key에 버전을 붙인다
        ver = st.session_state.get("new_case_files_ver", 0)
        uploaded = st.file_uploader(
            "DICOM 파일 (.dcm)", type=["dcm"], accept_multiple_files=True,
            key=f"new_case_files_{ver}",
            help=f"한 번에 {storage.MAX_FILES}개, 파일 하나 {storage.MAX_FILE_BYTES // (1024 * 1024)}MB까지",
        )
        st.session_state["new_case_files"] = uploaded
        st.button("접수하고 영상 저장", type="primary", width="stretch",
                  on_click=_register, args=(user.uid, train_dir))
        st.caption("올린 파일은 모두 검사한 뒤에 저장합니다. 하나라도 잘못되면 아무것도 저장하지 않습니다.")

    with right:
        st.markdown("#### 케이스 검색")
        c1, c2 = st.columns([3, 2])
        keyword = c1.text_input("검색어", placeholder="케이스 ID 또는 검사 구분",
                                key="case_search_kw", label_visibility="collapsed")
        status_options = [None, *cases.STATUSES]
        status = c2.selectbox(
            "상태", status_options, key="case_search_status", label_visibility="collapsed",
            format_func=lambda s: "전체 상태" if s is None else STATUS_LABELS[s],
        )
        try:
            found = cases.search_cases(user.uid, keyword=keyword, status=status)
        except (cases.CaseError, users.UserError, FirebaseConfigError) as e:
            st.error(str(e))
            return
        if not found:
            st.caption("등록된 케이스가 없습니다.")
            return
        st.dataframe(
            [{
                "케이스": c.get("case_id"),
                "검사 구분": c.get("exam_type", ""),
                "상태": STATUS_LABELS.get(c.get("status"), c.get("status")),
                "등록": (c.get("created_at") or "")[:10],
            } for c in found],
            hide_index=True, width="stretch",
        )
        st.caption(f"{len(found)}건 · 영상은 'MRI 뷰어'에서 볼 수 있습니다.")
