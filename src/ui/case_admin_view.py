"""새 케이스 등록 칸 (등록·관리 담당자): 케이스 문서 생성 + 영상 저장.

케이스 접수 화면(home_view.render_intake)이 이 칸을 펼쳐 보여 준다.

과제 요구사항 "영상 저장·검색·조회"의 저장·검색 부분이다.
- 등록 순서: 올린 파일을 먼저 전부 검사 → Firestore에 케이스 문서 생성(접수) → 서버 data/에 영상 저장.
  파일이 잘못되었으면 케이스 문서를 만들지 않아, 영상 없는 케이스가 남지 않게 한다.
- 권한은 cases.register_case와 storage.save_case_dicoms가 서버 역할로 다시 확인한다.
"""

from __future__ import annotations

import streamlit as st

from src.backend import cases, storage, users
from src.backend.firebase_client import FirebaseConfigError
from src.ui.cine_view import load_case_series

_MSG_KEY = "case_admin_msg"
_EXAM_TYPES = ["cine MRI"]  # 기본값 (시안 칸에 처음 들어 있는 글자). 다른 검사 이름도 직접 적을 수 있다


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


_REG_CSS = """
/* 새 케이스 등록 칸 (시안 .reg): 가운데 760px, 칸 이름은 작은 회색 글씨, 입력은 밑줄만, 파일 칸은 점선 */
.st-key-intake_reg { max-width: 760px; margin: 8px auto 0; padding-bottom: 14px; animation: reg-in 300ms cubic-bezier(.2,.8,.2,1) both; }
@keyframes reg-in { from { opacity: 0; transform: translateY(-6px); } to { opacity: 1; transform: none; } }
.st-key-intake_reg [data-testid="stHorizontalBlock"] { gap: 24px; flex-wrap: nowrap; }
.st-key-intake_reg [data-testid="stColumn"] { flex: 1 1 0; width: auto; min-width: 0; }
.st-key-intake_reg [data-testid="stWidgetLabel"] { min-height: 0; margin: 0 0 4px; padding: 0; }
.st-key-intake_reg label[data-testid="stWidgetLabel"] p { font-size: 12px !important; font-weight: 400 !important; color: rgba(237,235,232,.42); line-height: 1.55; }
.st-key-intake_reg [data-testid="stTextInput"] { gap: 0; }
.st-key-intake_reg [data-testid="stTextInputRootElement"], .st-key-intake_reg [data-baseweb="base-input"], .st-key-intake_reg [data-baseweb="input"] { min-height: 0; height: auto; }
.st-key-intake_reg [data-testid="stTextInput"] input { padding: 6px 0 !important; font-size: 15px !important; line-height: 1.55 !important; height: auto !important; min-height: 0 !important; }
.st-key-intake_reg [data-testid="stTextInput"] input::placeholder { color: rgba(237,235,232,.42); opacity: 1; }
.st-key-intake_files { margin-top: 18px; }
.st-key-intake_files [data-testid="stFileUploaderDropzone"] { position: relative; border: 1px dashed rgba(255,255,255,.2); border-radius: 10px;
  padding: 20px; background: transparent; display: block; text-align: center; color: rgba(237,235,232,.62); font-size: 14px; line-height: 1.55; }
.st-key-intake_files [data-testid="stFileUploaderDropzoneInstructions"] { display: none; }
.st-key-intake_files [data-testid="stFileUploaderDropzone"]::before { content: "DICOM 파일을 여기로 끌어다 놓거나 눌러서 고르기"; display: block; }
.st-key-intake_files [data-testid="stFileUploaderDropzone"]::after { content: "__LIMIT__"; display: block; color: rgba(237,235,232,.42); font-size: 12px; margin-top: 2px; }
.st-key-intake_files [data-testid="stFileUploaderDropzone"] button { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.st-key-new_case_go { margin-top: 14px; }
.st-key-new_case_go button { color: #ff999c; padding: 2px 4px; min-height: 0; }
.st-key-new_case_go button p { font-size: 15px; font-weight: 700; line-height: 1.55; }
.st-key-new_case_go button:hover:not(:disabled) { color: #ff5a5f; text-decoration: underline; text-underline-offset: 4px; }
"""


def render_register_form(user, *, train_dir) -> None:
    """새 케이스 등록 칸 (케이스 접수 화면에서 '+ 새 케이스 등록'을 누르면 펼쳐진다)."""
    limit = (f"파일당 {storage.MAX_FILE_BYTES // (1024 * 1024)}MB, 한 번에 {storage.MAX_FILES}장까지, "
             "하나라도 잘못되면 아무것도 저장하지 않습니다")
    st.markdown(f"<style>{_REG_CSS.replace('__LIMIT__', limit)}</style>", unsafe_allow_html=True)
    msg = st.session_state.pop(_MSG_KEY, None)
    if msg:
        getattr(st, msg[0])(msg[1])
    c1, c2 = st.columns(2, gap=None)
    c1.text_input("케이스 ID", key="new_case_id", placeholder="예: SC-N-41")
    c2.text_input("검사 구분", key="new_exam_type", value=_EXAM_TYPES[0])
    # 등록에 성공하면 업로더를 비우기 위해 key에 버전을 붙인다
    ver = st.session_state.get("new_case_files_ver", 0)
    with st.container(key="intake_files", gap=None):
        uploaded = st.file_uploader(
            "DICOM 파일 (.dcm)", type=["dcm"], accept_multiple_files=True,
            key=f"new_case_files_{ver}", label_visibility="collapsed",
        )
    st.session_state["new_case_files"] = uploaded
    with st.container(key="new_case_go", horizontal=True, horizontal_alignment="center"):
        st.button("등록하기", key="new_case_submit", type="tertiary",
                  on_click=_register, args=(user.uid, train_dir))
