"""화면 틀 이식(Guest 로그아웃, 알림, 확인할 점, 메모·LLM 이동, 그래프 막대 이동)의 Python 쪽 테스트."""

from src.backend import access
from src.ui import case_ai, case_steps, review_data
from src.ui.components import case_events, image_events


def ev(event_id, kind, **payload):
    return {"id": event_id, "type": kind, "payload": payload}


# ── Guest 로그아웃 ──────────────────────────────────
def test_guest_logout_clears_guest_values_only_for_guest():
    state = {case_events.PICK_KEY: "c1", case_events.STEP_KEY: 2, case_events.PRACTICE_PREFIX + "c1": [{"text": "a"}],
             "guest_mode": True}
    assert case_events.handle(ev("g1", "guest_logout"), {"role": access.GUEST, "case_id": "c1"}, state)
    assert case_events.PICK_KEY not in state and "guest_mode" not in state
    assert case_events.PRACTICE_PREFIX + "c1" not in state


def test_guest_logout_is_is_ignored_for_other_roles():
    state = {case_events.PICK_KEY: "c1"}
    assert not case_events.handle(ev("g2", "guest_logout"), {"role": "reviewer", "case_id": "c1"}, state)
    assert state[case_events.PICK_KEY] == "c1"
    assert case_events.handle(ev("g3", "guest_logout"), {"role": access.GUEST, "case_id": "c1"}, state)
    assert not state  # 선택값이 남지 않는다


# ── 알림(toast) ─────────────────────────────────────
def test_toast_carries_kind_and_text_and_is_shown_once():
    state = {}
    case_events.say(state, "success", "메모 저장")
    toast = case_events.pop_toast(state)
    assert toast["kind"] == "success" and toast["text"] == "메모 저장" and toast["id"]
    assert case_events.pop_toast(state) is None


def test_each_toast_gets_a_new_id():
    state = {}
    case_events.say(state, "error", "a")
    first = case_events.pop_toast(state)["id"]
    case_events.say(state, "error", "a")
    assert case_events.pop_toast(state)["id"] != first


# ── AI Dice가 낮은 단면 ('확인할 점') ─────────────────
def test_lowest_dice_picks_minimum_with_marker_label():
    rows = [{"파일": "a/f1.dcm", "Dice": 0.91}, {"파일": "a/f2.dcm", "Dice": 0.74}]
    positions = {"f1": (3, 8), "f2": (11, 19)}
    low = case_ai.lowest_dice(rows, positions, {19: "ED", 8: "ES"})
    assert (low["slice"], low["phase"], low["text"]) == (11, 19, "단면 11 ED, 0.74")
    assert low["below"] is True
    assert case_ai.lowest_dice([], positions, None) is None


def test_low_dice_flag_appears_only_below_threshold_and_keeps_jump_number():
    case = {"status": "in_review", "assignee": "rev1"}
    low = {"dice": 0.74, "text": "단면 11 ED, 0.74", "go": 2}
    flags = review_data.flow_blocks(case, [], [{"memo_id": "m"}], low)[-1]["items"]
    assert flags and flags[0]["go"] == 2 and "0.74" in flags[0]["text"]
    ok = review_data.flow_blocks(case, [], [{"memo_id": "m"}], {**low, "dice": 0.95})[-1]["items"]
    assert ok == []


# ── 메모, LLM 보기 이동 ─────────────────────────────
def test_jump_to_sets_slice_phase_and_tab_key():
    state = {}
    case_events.jump_to(state, "c1", 6, 8, "CLAHE", tab="ai", flash="x")
    assert state["slice_c1"] == 6 and state["phase_c1_6"] == 8
    assert state[case_events.VIEWER_TABS_KEY] == "AI 분할" and state[case_events.OPEN_TAB_KEY] == "ai"
    assert state[case_events.STEP_KEY] == 2 and state["view_algorithm"] == "CLAHE"


def test_jump_without_tab_opens_image_tab():
    state = {}
    case_events.jump_to(state, "c1", 2, 3, None)
    assert state[case_events.VIEWER_TABS_KEY] == "영상"


def test_llm_jumps_target_comes_from_where_text_or_file_name():
    jumps = []
    points = [{"kind": "영상", "where": "단면 4, 위상 7", "text": "t"}, {"kind": "AI 분할", "where": "f9", "text": "u"},
              {"kind": "기타", "where": "", "text": "v"}]
    out = case_steps.llm_jumps(points, uid=None, case_id="c1", positions={"f9": (5, 2)}, jumps=jumps)
    assert out[0]["go"] == 0 and jumps[0]["slice"] == 4 and jumps[0]["phase"] == 7
    assert jumps[0]["tab"] == "img"
    assert jumps[1]["tab"] == "ai" and (jumps[1]["slice"], jumps[1]["phase"]) == (5, 2)
    assert "go" not in out[2] and len(jumps) == 2


def test_frame_jump_accepts_only_listed_numbers():
    state = {}
    ctx = {"case_id": "c1", "role": "reviewer", "uid": "u", "jumps": [{"tab": "lv", "slice": 3, "phase": 5,
                                                                      "algorithm": "Original", "flash": "f"}]}
    assert not case_events.handle(ev("j1", "frame_jump", i=5), ctx, state)
    assert not case_events.handle(ev("j2", "frame_jump", i=True), ctx, state)
    assert case_events.handle(ev("j3", "frame_jump", i=0), ctx, state)
    assert state["slice_c1"] == 3 and state[case_events.VIEWER_TABS_KEY] == "좌심실 기능"


# ── 좌심실 그래프 막대 ──────────────────────────────
def test_lv_bar_moves_slice_and_opens_image_tab():
    state = {case_events.VIEWER_TABS_KEY: "좌심실 기능"}
    image_events.handle(ev("b1", "lv_slice", slice=3), {"case_id": "c1", "slices": [1, 2, 3, 4], "phase_count": 20}, state)
    assert state["slice_c1"] == 3
    assert state[case_events.VIEWER_TABS_KEY] == "영상" and state[case_events.OPEN_TAB_KEY] == "img"
