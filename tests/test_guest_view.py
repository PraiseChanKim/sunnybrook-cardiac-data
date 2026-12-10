"""Guest(로그인 없이 둘러보기) 화면 테스트 — docs/access-policy.md 기준."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import src.review.review_page as review_page  # noqa: E402
from src.backend import auth, users  # noqa: E402
from src.backend.review_store import Change, MemoryReviewStore  # noqa: E402
from tests.component_helpers import MOUNTS, install, send  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = list((ROOT / "data").glob("*/*/TrainingDataDICOM"))
pytestmark = pytest.mark.skipif(not DATA, reason="data/에 Sunnybrook DICOM이 없음")
CASE_IDS = sorted(p.name for p in DATA[0].iterdir() if p.is_dir())


@pytest.fixture
def store(monkeypatch):
    install(monkeypatch)
    memory = MemoryReviewStore()
    monkeypatch.setattr(review_page, "get_store", lambda: memory)
    monkeypatch.setattr(review_page, "list_reviewers", lambda: ["rev1"])

    def no_firebase(*args, **kwargs):
        raise AssertionError("Guest 화면이 Firebase 로그인·역할 조회를 부르면 안 된다")

    monkeypatch.setattr(auth, "sign_in", no_firebase)
    monkeypatch.setattr(users, "get_role", no_firebase)
    return memory


def complete(store, case_id, memo_text):
    store.apply(case_id, "rev1", lambda case: Change(
        "completed", "rev1",
        memos=[{"memo_id": "m1", "case_id": case_id, "text": memo_text, "by": "rev1", "at": "2026-12-10T03:00:00+00:00",
                "edits": [], "processing": None}],
    ))
    store.set_public(case_id, "rev1", "reviewer", True)  # Guest는 공개된 케이스만 본다


def enter_as_guest(page=None):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=90).run()
    at.button(key="guest_button").click().run()
    if page:
        at.radio(key="nav_page").set_value(page).run()
    assert not at.exception, at.exception
    return at


def official_items():
    """Guest 3단계 왼쪽 공식 메모 (가운데 칸의 cmp2 블록)."""
    return next(b for b in MOUNTS["ui_rv_center"]["data"]["blocks"] if b["t"] == "cmp2")["left"]["items"]


def test_guest_sees_no_cases_until_review_is_done(store):
    at = enter_as_guest()
    assert list(at.radio(key="nav_page").options) == ["둘러보기", "케이스"]
    explore = MOUNTS["ui_explore"]["data"]  # 둘러보기
    assert explore["cards"] == [] and "아직 공개된 케이스가 없습니다" in explore["empty"]
    at.radio(key="nav_page").set_value("케이스").run()
    assert any("볼 수 있는 케이스가 없습니다" in i.value for i in at.info)


def open_as_guest(case_id, step):
    """둘러보기에서 카드를 눌러 케이스를 연 것과 같은 상태로 그 단계를 연다."""
    at = enter_as_guest("케이스")
    at.session_state["case_pick"] = case_id
    at.session_state["case_step"] = step
    at.run()
    assert not at.exception, at.exception
    return at


def test_guest_reads_completed_case_with_masked_names(store):
    complete(store, CASE_IDS[1], "윤곽 정합 양호")
    store.apply(CASE_IDS[0], "admin1", lambda case: Change("in_review", "rev1"))  # 미완료
    at = enter_as_guest("케이스")
    assert [r["id"] for r in MOUNTS["ui_pick"]["data"]["rows"]] == [CASE_IDS[1]]  # 공개된 완료 케이스만
    at = open_as_guest(CASE_IDS[1], 3)  # 3단계 '연습': 공식 메모와 연습 메모
    items = official_items()
    assert [i["text"] for i in items] == ["윤곽 정합 양호"]
    assert items[0]["by"] == "검토 담당자 A" and not items[0]["own"]
    assert "rev1" not in str(MOUNTS)  # 실제 계정이 드러나지 않는다


def test_practice_memo_stays_in_session_only(store):
    case_id = CASE_IDS[1]
    complete(store, case_id, "공식 메모")
    at = open_as_guest(case_id, 2)
    send(at, "ui_strip", "memo_save", {"text": "연습입니다"})
    assert not at.exception, at.exception
    assert [i["text"] for i in MOUNTS["ui_strip"]["data"]["items"]] == ["연습입니다"]
    assert [m["text"] for m in store.memos] == ["공식 메모"]  # 공식 기록은 그대로
    assert store.cases[case_id]["status"] == "completed"


def test_guest_edits_and_deletes_only_own_practice_memo(store):
    case_id = CASE_IDS[1]
    complete(store, case_id, "공식 메모")
    at = open_as_guest(case_id, 2)
    send(at, "ui_strip", "memo_save", {"text": "연습 하나"})
    send(at, "ui_strip", "memo_save", {"text": "연습 둘"})
    items = MOUNTS["ui_strip"]["data"]["items"]
    assert [i["text"] for i in items] == ["연습 둘", "연습 하나"] and all(i["own"] for i in items)
    send(at, "ui_strip", "memo_edit", {"memo_id": items[1]["id"], "text": "고친 연습"})
    assert [i["text"] for i in MOUNTS["ui_strip"]["data"]["items"]] == ["연습 둘", "고친 연습"]
    assert MOUNTS["ui_strip"]["data"]["items"][1]["edited"]
    # 공식 메모는 Guest 이벤트로 고치거나 지울 수 없다 (저장소는 그대로)
    send(at, "ui_strip", "memo_edit", {"memo_id": "m1", "text": "바꿈"})
    send(at, "ui_strip", "memo_delete", {"memo_id": "m1"})
    assert [m["text"] for m in store.memos] == ["공식 메모"]
    send(at, "ui_strip", "memo_delete", {"memo_id": items[0]["id"]})
    assert [i["text"] for i in MOUNTS["ui_strip"]["data"]["items"]] == ["고친 연습"]
    assert store.history == [h for h in store.history if h["action"] != "memo_delete"]  # 연습 메모는 이력에 남기지 않는다


def test_guest_leaves_with_logout(store):
    at = enter_as_guest()
    assert at.button(key="guest_exit_button").label == "Guest"
    at.button(key="guest_exit_button").click().run()  # 한 번 누르면 '로그아웃 →'으로 바뀐다
    assert at.button(key="guest_exit_button").label == "로그아웃 →"
    at.button(key="guest_exit_button").click().run()
    assert any(b.key == "guest_button" for b in at.button)  # 다시 로그인 화면


def test_ai_verdict_memo_is_hidden_from_guest(store):
    case_id = CASE_IDS[1]
    complete(store, case_id, "공식 메모")
    store.memos.append({"memo_id": "m2", "case_id": case_id, "text": "[AI 거절] 경계 차이", "by": "rev1",
                        "at": "2026-12-10T04:00:00+00:00", "edits": [], "processing": None,
                        "ai": {"verdict": "reject"}})
    at = open_as_guest(case_id, 3)
    texts = [i["text"] for i in official_items()]
    assert texts == ["공식 메모"]  # 판정 메모는 Guest에게 보이지 않는다
    assert not any("AI 거절" in t for t in texts)  # 판정 메모는 Guest에게 보이지 않는다
