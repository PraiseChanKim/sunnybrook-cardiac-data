"""3단계 화면에 보낼 데이터 (순수 Python)."""

from src.ui import review_data

CASE = {"case_id": "c1", "status": "in_review", "assignee": "rev1"}
BASE = dict(memos_items=[], uid="rev1", history=[], names={"rev1": "김검토"}, llm_points=[], checked={},
            case_id="c1", memos=[], verdict=None, revision_open=False)


def kinds(data):
    return [b["t"] for b in data["blocks"]]


def test_reviewer_layout_matches_mockup_order():
    d = review_data.center_data(case=CASE, role="reviewer", **BASE)
    assert d["title"] == "검토하기"
    assert kinds(d) == ["notice", "synth", "wt", "memos", "verdict", "reason"]  # 메모가 없으면 안내가 맨 위


def test_reviewer_other_states_and_admin_registrar_guest():
    assert review_data.center_data(case={**CASE, "status": "revision"}, role="reviewer", **BASE)["title"] == "검토: 보완 기다리는 중"
    assert review_data.center_data(case=CASE, role="reviewer", **{**BASE, "uid": "rev2"})["title"] == "검토: 읽기 전용"
    admin = review_data.center_data(case=CASE, role="admin", **BASE)
    assert admin["title"] == "" and kinds(admin)[:2] == ["wt", "flow"]
    reg = review_data.center_data(case={**CASE, "status": "revision"}, role="registrar", **BASE)
    assert reg["title"].startswith("보완: 사유를 보고") and "acts" in kinds(reg)
    assert review_data.center_data(case=CASE, role="guest", **BASE)["blocks"][0]["t"] == "cmp2"


def test_public_note_follows_state():
    on = review_data.public_data({**CASE, "status": "completed", "public": True}, uid="rev1", role="reviewer")
    assert on["can"] and "로그인 없이" in on["note"]
    assert review_data.public_data(CASE, uid="rev2", role="reviewer")["can"] is False
    assert review_data.public_data(CASE, uid=None, role="guest") is None


def test_admin_data_by_status_and_loads():
    states = {"a": {"assignee": "rev1", "status": "in_review"}, "b": {"assignee": "rev1", "status": "completed"}}
    loads = review_data.reviewer_loads(states)
    assert loads["rev1"] == "검토 중 1, 완료 1"
    rev = [("rev1", "r1"), ("rev2", "r2")]
    assert review_data.admin_data({"status": "received"}, reviewers=rev, loads=loads, names={})["mode"] == "assign"
    change = review_data.admin_data(CASE, reviewers=rev, loads=loads, names={})
    assert change["mode"] == "change" and change["options"] == [["rev2", "r2"]]
    assert review_data.admin_data({**CASE, "status": "completed"}, reviewers=rev, loads=loads, names={})["mode"] == "reopen"


def test_quick_phrases_follow_the_open_tab():
    from src.ui import case_steps

    assert set(case_steps.QUICK_BY_TAB) == set(case_steps.TAB_KEYS)
    assert "기저부 윤곽 차이" in case_steps.QUICK_BY_TAB["ai"] and "기저부 윤곽 차이" not in case_steps.QUICK_BY_TAB["img"]
    assert all("판정" not in p and "진단" not in p and "정상" not in p and "·" not in p
               for phrases in case_steps.QUICK_BY_TAB.values() for p in phrases)
