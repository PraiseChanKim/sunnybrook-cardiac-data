from src.backend.case_timeline import format_kst, latest_revision_request, timeline


def entry(action, at, *, by="rev1", role="reviewer", frm="in_review", to="in_review",
          assignee="rev1", reason=""):
    return {"action": action, "from_status": frm, "to_status": to, "by": by, "role": role,
            "assignee": assignee, "reason": reason, "at": at}


ASSIGN = entry("assign", "2026-12-01T00:00:00+00:00", by="admin1", role="admin",
               frm="received", to="assigned")
START = entry("start", "2026-12-01T01:00:00+00:00", frm="assigned", to="in_review")
REQ1 = entry("request_revision", "2026-12-01T02:00:00+00:00", to="revision", reason="영상 흐림")
RESUB = entry("resubmit", "2026-12-01T03:00:00+00:00", by="reg1", role="registrar",
              frm="revision", to="in_review")
REQ2 = entry("request_revision", "2026-12-01T04:00:00+00:00", to="revision", reason="위상 누락")


# ── latest_revision_request ──
def test_no_revision_request():
    assert latest_revision_request([]) is None
    assert latest_revision_request([ASSIGN, START]) is None


def test_open_revision_request_is_returned():
    assert latest_revision_request([ASSIGN, START, REQ1]) == {
        "reason": "영상 흐림", "by": "rev1", "at": REQ1["at"]}


def test_resubmitted_request_is_handled():
    assert latest_revision_request([ASSIGN, START, REQ1, RESUB]) is None


def test_newest_request_after_resubmit_wins_regardless_of_input_order():
    found = latest_revision_request([REQ2, RESUB, START, REQ1, ASSIGN])
    assert found["reason"] == "위상 누락"


def test_resubmit_before_request_does_not_cancel_it():
    early = entry("resubmit", "2026-11-30T00:00:00+00:00", by="reg1", role="registrar")
    assert latest_revision_request([early, REQ1])["reason"] == "영상 흐림"


# ── timeline ──
NAMES = {"admin1": "관리자 김", "rev1": "검토자 이", "reg1": "등록자 박"}


def test_timeline_newest_first_with_labels_and_kst():
    rows = timeline([ASSIGN, START, REQ1], NAMES)
    assert [r["action_label"] for r in rows] == ["보완 요청", "검토 시작", "담당자 배정"]
    assert rows[0] == {
        "at": "2026-12-01 11:00", "action_label": "보완 요청", "from_label": "검토 중",
        "to_label": "보완 요청", "who": "검토자 이", "assignee": "검토자 이",
        "reason": "영상 흐림",
    }
    assert rows[-1]["who"] == "관리자 김"
    assert rows[-1]["from_label"] == "접수" and rows[-1]["to_label"] == "배정"


def test_timeline_unknown_uid_is_shortened():
    rows = timeline([entry("start", "2026-12-01T00:00:00+00:00", by="abcdefghijklmnop")], {})
    assert rows[0]["who"] == "abcdefgh"


def test_timeline_keeps_reassign_reason_and_new_assignee():
    reassign = entry("reassign", "2026-12-02T00:00:00+00:00", by="admin1", role="admin",
                     to="assigned", assignee="rev2", reason="휴가")
    rows = timeline([ASSIGN, reassign], {**NAMES, "rev2": "검토자 최"})
    assert rows[0]["action_label"] == "담당자 변경"
    assert rows[0]["assignee"] == "검토자 최" and rows[0]["reason"] == "휴가"


def test_timeline_masked_for_guest():
    rows = timeline([ASSIGN, START, REQ1, RESUB], NAMES, mask=True)
    text = repr(rows)
    for real in ("admin1", "rev1", "reg1", "김", "이", "박", "영상 흐림"):
        assert real not in text
    by_action = {r["action_label"]: r for r in rows}
    assert by_action["담당자 배정"]["who"] == "관리 담당자"
    assert by_action["검토 시작"]["who"] == "검토 담당자 A"
    assert by_action["보완 후 재제출"]["who"] == "등록 담당자"
    assert all(r["reason"] == "" for r in rows)


def test_timeline_empty():
    assert timeline([], NAMES) == []
    assert timeline(None, None, mask=True) == []


def test_format_kst():
    assert format_kst("2026-12-31T15:30:00+00:00") == "2027-01-01 00:30"
    assert format_kst("2026-12-31T15:30:00") == "2027-01-01 00:30"  # 시간대 없으면 UTC
    assert format_kst(None) == ""
    assert format_kst("어제") == "어제"


def test_public_toggle_has_label():
    from src.backend import case_timeline
    rows = case_timeline.timeline([{"action": "publish", "by": "u", "at": "2026-12-10T00:00:00+00:00"}], {})
    assert rows[0]["action_label"] == "Guest 공개"
