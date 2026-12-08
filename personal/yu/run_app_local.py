"""팀 app.py를 로그인 없이 내 컴퓨터에서 실행하기 (개발·테스트용)

실행 (저장소 맨 위 폴더에서):
    python -m streamlit run personal/yu/run_app_local.py

- 사이드바 맨 위에서 '테스트 사용자'를 바꿔 가며 관리자·검토자·등록 담당 흐름을 확인합니다.
- Firebase 로그인과 서버 역할 재확인만 흉내 내고, 나머지는 팀 app.py 그대로 실행합니다.
- secrets.toml이 없어도 됩니다. 검토 기록은 이 프로그램을 끄면 사라집니다.
- 시작할 때 케이스 5개를 rev1에게 배정해 두어 검토자 화면부터 바로 확인할 수 있습니다.

주의: 이 파일은 로그인을 우회하므로 테스트에만 쓰고, 배포(deploy/setup.sh)에는 쓰지 않습니다.
app.py와 배포된 서버에는 영향이 없습니다.
"""

import runpy
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

import src.review.review_page as review_page  # noqa: E402
import src.ui.auth_view as auth_view  # noqa: E402
from src.backend.review_store import Change, MemoryReviewStore  # noqa: E402

TEST_USERS = {
    "admin1 (관리 담당)": ("admin1", "admin"),
    "rev1 (검토 담당 1)": ("rev1", "reviewer"),
    "rev2 (검토 담당 2)": ("rev2", "reviewer"),
    "reg1 (등록 담당)": ("reg1", "registrar"),
}
ROLE_OF = dict(TEST_USERS.values())


@dataclass
class TestUser:
    uid: str
    email: str
    id_token: str = ""
    refresh_token: str = ""


def fake_require_login():
    # app.py가 화면 설정(넓은 화면)을 마친 뒤 호출되므로 여기서 사이드바를 그린다
    st.sidebar.warning("로컬 테스트 모드: 로그인·서버 역할 확인을 흉내 냅니다.")
    if st.sidebar.button("🧹 검토 기록 초기화"):
        memory_store.clear()
        seed_test_cases()
    label = st.sidebar.selectbox("🧪 테스트 사용자 (로그인 흉내)", list(TEST_USERS),
                                 index=1, key="local_test_user")  # 기본: rev1 (검토 담당)
    uid, role = TEST_USERS[label]
    return TestUser(uid, f"{uid}@test.local"), role


def fake_check_role(uid, *allowed):
    if ROLE_OF.get(uid) not in allowed:
        raise review_page.AccessDenied("이 작업을 할 권한이 없습니다.")


@st.cache_resource
def memory_store():
    """실제 Firestore 대신 쓰는 메모리 저장소."""
    return MemoryReviewStore()


auth_view.require_login = fake_require_login
review_page.get_store = memory_store
review_page.check_role = fake_check_role
review_page.list_reviewers = lambda: ["rev1", "rev2"]




def seed_test_cases():
    """처음 한 번: 케이스 몇 개를 미리 rev1에게 배정해 둔다 (관리자 단계 생략)."""
    store = memory_store()
    if store.cases:
        return
    from src.review.review_status import ADMIN, apply_action

    def assign(case):
        r = apply_action(case, "assign", "admin1", ADMIN, assignee="rev1")
        return Change(r.new_status, r.assignee, history=[r.history_entry])

    data = ROOT / "data"
    cases = sorted(p.name for p in data.glob("*/*/TrainingDataDICOM/*") if p.is_dir())
    for cid in cases[:5]:
        store.apply(cid, "admin1", assign)
    for uid in ROLE_OF:
        store.remember_name(uid, f"{uid}@test.local")


seed_test_cases()

runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
