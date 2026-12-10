"""영상처리·성능 검증 탭의 LLM 참고 코멘트: 보내는 수치, 응답 검사, 화면, 참고 모음."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from src.backend import analysis, cases, llm, users
from src.backend.llm_payloads import (
    case_positions,
    image_payload,
    image_rows,
    validation_payload,
    validation_rows,
)
from src.imaging.ai_batch_evaluation import LV_CAVITY
from src.imaging.roi_analysis import analyze_roi
from src.ui import llm_tab_view
from tests.test_llm import CONFIG, FakePost, ok

# ---------- 보내는 수치 ----------


def roi_pair():
    rng = np.random.default_rng(0)
    original = rng.integers(60, 180, (32, 32)).astype(np.uint8)
    processed = np.clip(original.astype(int) * 2 - 120, 0, 255).astype(np.uint8)
    before = analyze_roi(original, 4, 4, 20, 20)
    after = analyze_roi(processed, 4, 4, 20, 20)
    return before, after


def make_image_payload(**changes):
    before, after = roi_pair()
    values = dict(
        frame_info={"slice": 6, "slice_count": 12, "phase": 8, "phase_count": 20, "phase_label": "ES"},
        algorithm="CLAHE",
        params={"clip_limit": np.float64(2.0), "tile_size": 8},
        roi_box=None,
        before=before,
        after=after,
        window={"level": 128, "width": 255},
    )
    values.update(changes)
    return image_payload(**values)


def test_image_payload_has_only_numbers_and_is_json_safe():
    payload = make_image_payload(pixel_spacing=(1.5, 1.5))
    text = json.dumps(payload, allow_nan=False)  # NaN이나 배열이 있으면 실패
    assert "roi_image" not in text

    assert payload["kind"] == llm.IMAGE_PROCESSING
    assert payload["algorithm"] == {"name": "CLAHE", "params": {"clip_limit": 2.0, "tile_size": 8}}
    assert payload["roi"] == {"x": 4, "y": 4, "width": 20, "height": 20, "area_px": 400, "area_mm2": 900.0}
    for side in ("original", "processed"):
        stats = payload[side]
        assert {"mean", "std", "min", "max", "p5", "p95", "area_px", "histogram_16"} <= set(stats)
        assert len(stats["histogram_16"]) == 16 and sum(stats["histogram_16"]) == 400
        assert stats["min"] <= stats["p5"] <= stats["p95"] <= stats["max"]
    assert payload["processed"]["std"] > payload["original"]["std"]
    assert payload["frame"]["phase_label"] == "ES" and payload["window"]["level"] == 128


def test_image_payload_from_raw_pixels_and_drops_nan():
    pixels = np.array([[10.0, 20.0], [30.0, np.nan]])
    payload = image_payload(
        frame_info=None, algorithm="Gaussian Blur", params={}, roi_box={"x": 0, "y": 0, "width": 2, "height": 2},
        before={"mean": float("nan")}, after={}, before_pixels=pixels, after_pixels=np.full((2, 2), 7),
    )
    json.dumps(payload, allow_nan=False)
    assert "frame" not in payload and "window" not in payload
    assert payload["original"]["max"] == 30 and "mean" not in payload["original"]
    assert payload["processed"]["mean"] == 7 and payload["processed"]["histogram_16"][0] == 4


def test_image_rows_name_known_items():
    rows = image_rows(make_image_payload())
    assert [name for name, _ in rows] == ["mean", "spread", "range", "histogram"]
    assert set(dict(rows)) <= set(llm.ITEM_NAMES[llm.IMAGE_PROCESSING])


def row(name, dice):
    return {"파일": name, "Dice": dice, "IoU": dice - 0.1, "AI 면적(px²)": 1, "전문가 면적(px²)": 1,
            "면적 차이(px²)": 0, "절대 면적 오차(%)": 5.0}


BATCH = {
    "case": "SC-1", "region": LV_CAVITY, "ai_class": 1, "eligible_count": 7,
    "rows": [
        row("IM-0001-0001.dcm", 0.6),   # 단면 1 ED (위)
        row("IM-0001-0008.dcm", 0.8),   # 단면 1 ES (위)
        row("IM-0005-0001.dcm", 0.9),   # 단면 6 ED (가운데)
        row("IM-0005-0008.dcm", 0.86),  # 단면 6 ES (가운데)
        row("IM-0009-0001.dcm", 0.95),  # 단면 12 ED (아래)
        row("IM-0010-0003.dcm", 0.7),   # 위치 정보 없음
    ],
    "errors": [{"파일": "x", "오류": "y"}],
}
POSITIONS = {
    "IM-0001-0001.dcm": (1, "ED"),
    "IM-0001-0008": (1, "ES"),  # 확장자 없는 이름도 찾는다
    "IM-0005-0001.dcm": (6, "ED"),
    "IM-0005-0008.dcm": (6, "ES"),
    "IM-0009-0001.dcm": (12, "ED"),
}


def test_validation_payload_summary_by_phase_and_thirds():
    payload = validation_payload(BATCH, POSITIONS, 12)
    json.dumps(payload, allow_nan=False)
    assert payload["kind"] == llm.CASE_VALIDATION
    assert payload["region"] == "lv_cavity" and payload["slice_count"] == 12
    assert payload["frames"][0] == {
        "slice": 1, "phase_label": "ED", "dice": 0.6, "iou": 0.5, "area_error_percent": 5.0,
    }
    assert payload["frames"][-1]["slice"] is None  # 위치를 모르는 프레임은 뒤로

    summary = payload["summary"]
    assert summary["evaluated"] == 6 and summary["failed"] == 1
    assert summary["min_dice"] == 0.6 and summary["max_dice"] == 0.95
    assert summary["mean_dice_ed"] == pytest.approx((0.6 + 0.9 + 0.95) / 3, abs=1e-4)
    assert summary["mean_dice_es"] == pytest.approx(0.83)
    # 12개 단면: 1~4 위, 5~8 가운데, 9~12 아래
    assert summary["mean_dice_by_position"] == {"upper": 0.7, "middle": 0.88, "lower": 0.95}
    assert summary["frames_below_low"] == 1  # 0.70은 기준값 아래가 아니다


def test_validation_payload_empty_groups_and_no_results():
    assert validation_payload(None, {}, 12) is None
    assert validation_payload({**BATCH, "rows": []}, {}, 12) is None
    payload = validation_payload({**BATCH, "rows": BATCH["rows"][:1]}, POSITIONS, 12)
    summary = payload["summary"]
    assert summary["mean_dice_by_position"] == {"upper": 0.6, "middle": None, "lower": None}
    assert summary["mean_dice_es"] is None


@pytest.mark.parametrize(
    "count, expected", [(3, ["upper", "middle", "lower"]), (10, ["upper"] * 4 + ["middle"] * 3 + ["lower"] * 3)]
)
def test_thirds_split_slices_top_to_bottom(count, expected):
    from src.backend.llm_payloads import _position

    assert [_position(n, count) for n in range(1, count + 1)] == expected


def test_case_positions_from_series_and_markers():
    frame = lambda name, phase: SimpleNamespace(path=f"/d/{name}", phase=phase)  # noqa: E731
    series = {1: [frame("a.dcm", 1), frame("b.dcm", 8)], 2: [frame("c.dcm", 1)]}
    assert case_positions(series, {1: "ED", 8: "ES"}) == {
        "a.dcm": (1, "ED"), "b.dcm": (1, "ES"), "c.dcm": (2, "ED"),
    }


def test_validation_rows_name_known_items():
    rows = dict(validation_rows(validation_payload(BATCH, POSITIONS, 12)))
    assert set(rows) == {"overall", "position", "phase", "low_frames"}
    assert "단면 1 ED" in rows["low_frames"]


# ---------- 응답 검사 ----------

IMAGE_PAYLOAD = make_image_payload()
VALIDATION_PAYLOAD = validation_payload(BATCH, POSITIONS, 12)

ITEMS_OPINION = {
    "summary": "처리 후 std가 커졌습니다.",
    "items": [{"name": "spread", "explanation": "std가 처리 전보다 큽니다."}],
    "possibilities": [{"statement": "대비가 커졌을 수 있습니다.", "basis": "std=21.3→29.8"}],
    "check_points": ["단면 6 ES 경계"],
    "limitations": "ROI 하나의 수치만 보았습니다.",
}


def ask(post, metrics):
    return llm.request_opinion(metrics, config=CONFIG, post=post, sleep=lambda s: None)


@pytest.mark.parametrize("payload, kind", [(IMAGE_PAYLOAD, llm.IMAGE_PROCESSING), (VALIDATION_PAYLOAD, llm.CASE_VALIDATION)])
def test_items_opinion_is_accepted_with_kind_instruction(payload, kind):
    opinion = ITEMS_OPINION if kind == llm.IMAGE_PROCESSING else {
        **ITEMS_OPINION, "items": [{"name": "position", "explanation": "위쪽 단면 평균이 낮습니다."}]
    }
    post = FakePost(ok(opinion))
    result = ask(post, payload)

    assert result["opinion"]["items"] == opinion["items"]
    assert "structures" not in result["opinion"]
    assert result["instruction"] == llm.INSTRUCTIONS[kind] == llm.instruction_for(payload)
    sent = post.calls[0][1]["json"]
    assert [p["type"] for p in sent["input"]] == ["text"]  # 영상 없이 수치만
    assert sent["input"][0]["text"].startswith(llm.COMMON_PREFIX)
    schema = sent["response_format"]["schema"]
    assert "items" in schema["required"] and "structures" not in schema["properties"]
    assert schema["properties"]["items"]["items"]["properties"]["name"]["enum"] == list(llm.ITEM_NAMES[kind])


@pytest.mark.parametrize(
    "bad",
    [
        {**ITEMS_OPINION, "summary": "이 설정이 더 낫습니다."},
        {**ITEMS_OPINION, "summary": "CLAHE 설정이 적절합니다."},
        {**ITEMS_OPINION, "check_points": ["정상 범위인지 확인"]},
        {**ITEMS_OPINION, "possibilities": [{"statement": "대비가 커졌다.", "basis": "std=29.8"}]},
        {**ITEMS_OPINION, "items": [{"name": "lv_cavity", "explanation": "x"}]},
        {**ITEMS_OPINION, "items": ITEMS_OPINION["items"] * 2},
        {k: v for k, v in ITEMS_OPINION.items() if k != "items"},
    ],
)
def test_bad_items_opinion_is_retried(bad):
    post = FakePost(ok(bad), ok(ITEMS_OPINION))
    result = ask(post, IMAGE_PAYLOAD)
    assert result["attempts"] == 2
    assert "형식이 틀렸습니다" in post.calls[1][1]["json"]["input"][-1]["text"]


def test_validation_items_must_have_numbers():
    payload = validation_payload({**BATCH, "rows": BATCH["rows"][-1:]}, POSITIONS, 12)  # 위치·위상 정보 없음
    bad = {**ITEMS_OPINION, "items": [{"name": "phase", "explanation": "ED가 높습니다."}]}
    good = {**ITEMS_OPINION, "items": [{"name": "overall", "explanation": "한 장뿐입니다."}]}
    post = FakePost(ok(bad), ok(good))
    assert ask(post, payload)["attempts"] == 2


def test_ai_path_is_unchanged():
    from tests.test_llm import METRICS

    assert llm.instruction_for(METRICS) == llm.DEFAULT_INSTRUCTION
    assert llm.response_schema(llm.AI_SEGMENTATION) is llm.RESPONSE_SCHEMA
    # AI 분할 응답에는 영상처리용 추천 표현 검사를 하지 않는다 (예전 응답과 같게)
    assert "더 낫" not in llm.JUDGMENT_WORDS


def test_instructions_follow_spec():
    for text in (llm.IMAGE_INSTRUCTION, llm.VALIDATION_INSTRUCTION):
        assert "영상은 보내지 않았습니다" in text and "판정하지 마세요" in text
        assert "가능성으로만" in text and "items" in text
    assert "histogram_16" in llm.IMAGE_INSTRUCTION
    assert "mean_dice_by_position" in llm.VALIDATION_INSTRUCTION


@pytest.mark.parametrize("metrics", [{"kind": "image_processing"}, {"kind": "case_validation", "frames": []}, {"kind": "lv_function"}])
def test_nothing_is_sent_without_numbers_or_unknown_kind(metrics):
    post = FakePost()
    with pytest.raises(llm.LLMError):
        ask(post, metrics)
    assert post.calls == []


def test_saved_opinions_are_filtered_by_kind_instruction():
    from tests.test_analysis import FakeDB

    db = FakeDB()
    record = analysis.save_analysis(
        "rev", "C1", frame="case", algorithm="llm_case_validation", params={},
        metrics=VALIDATION_PAYLOAD, db=db,
    )
    calls = []

    def request(metrics):
        calls.append(metrics)
        return {"opinion": {"summary": "s"}, "instruction": llm.instruction_for(metrics),
                "requested_at": f"2026-12-10T00:00:0{len(calls)}+00:00"}

    # AI 분할 문구로 받은 의견이 섞여 있어도 쓰지 않는다
    ref = db.collection("cases").document("C1").collection("analyses").document(record["record_id"])
    ref.collection("opinions").document("old").create(
        {"instruction": llm.DEFAULT_INSTRUCTION, "requested_at": "2026-01-01", "opinion": {}}
    )
    first = analysis.get_or_create_opinion("rev", "C1", record["record_id"], db=db, request=request)
    again = analysis.get_or_create_opinion("rev", "C1", record["record_id"], db=db, request=request)
    assert first == again and len(calls) == 1
    assert first["instruction"] == llm.VALIDATION_INSTRUCTION


# ---------- 화면 ----------


def image_app():
    import streamlit as st

    from src.ui import llm_tab_view as view
    from tests.test_llm_tabs import IMAGE_PAYLOAD

    class User:
        uid = "u1"

    payload = IMAGE_PAYLOAD if st.session_state.get("has_payload", True) else None
    view.render_image_comment(
        case_id="C1", frame="IM-1", payload=payload, rows=None,
        user=User(), role=st.session_state.get("role", "reviewer"),
    )


def validation_app():
    import streamlit as st

    from src.ui import llm_tab_view as view
    from tests.test_llm_tabs import VALIDATION_PAYLOAD

    class User:
        uid = "u1"

    view.render_validation_comment(
        case_id="C1", payload=VALIDATION_PAYLOAD, rows=[("overall", "평가 6장")],
        user=User(), role=st.session_state.get("role", "reviewer"),
    )


SAVED = {
    "opinion": ITEMS_OPINION,
    "instruction": llm.IMAGE_INSTRUCTION,
    "model": "test-model",
    "requested_at": "2026-12-10T00:00:00+00:00",
}


@pytest.fixture
def backend(monkeypatch):
    state = {"records": [], "opinions": {}, "calls": [], "error": None}

    def list_analyses(uid, case_id):
        if state["error"]:
            raise state["error"]
        return list(state["records"])

    def save_analysis(uid, case_id, **values):
        record = {"record_id": f"analysis_{len(state['records'])}", **values}
        state["records"].append(record)
        return record

    def list_opinions(uid, case_id, record_id):
        return state["opinions"].get(record_id, [])

    def get_or_create(uid, case_id, record_id, *, refresh=False):
        state["calls"].append((record_id, refresh))
        record = next(r for r in state["records"] if r["record_id"] == record_id)
        saved = {**SAVED, "instruction": llm.instruction_for(record["metrics"])}
        state["opinions"].setdefault(record_id, []).append(saved)
        return saved

    monkeypatch.setattr(analysis, "list_analyses", list_analyses)
    monkeypatch.setattr(analysis, "save_analysis", save_analysis)
    monkeypatch.setattr(analysis, "list_opinions", list_opinions)
    monkeypatch.setattr(analysis, "get_or_create_opinion", get_or_create)
    return state


def run(app=image_app, **session):
    at = AppTest.from_function(app, default_timeout=30)
    for key, value in session.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


def texts(elements):
    return " ".join(str(e.value) for e in elements)


def test_reviewer_gets_image_comment(backend):
    at = run()
    assert backend["calls"] == []
    assert at.button[0].label == "LLM 설명 받기"
    assert "영상을 보지 않고 수치 정보를 토대로" in texts(at.caption)
    at.button[0].click().run()

    record = backend["records"][0]
    assert record["algorithm"] == llm_tab_view.IMAGE_ALGORITHM and record["frame"] == "IM-1"
    assert record["metrics"] == IMAGE_PAYLOAD
    assert "대비가 커졌을 수 있습니다" in texts(at.markdown) and "근거: std" in texts(at.markdown)
    table = at.dataframe[0].value
    assert list(table.columns) == ["항목", "앱이 계산한 수치", "LLM 설명"]
    assert "std가 처리 전보다 큽니다." in table["LLM 설명"].tolist()


def test_saved_comment_is_reused(backend):
    run().button[0].click().run()
    backend["calls"].clear()
    at = run()
    assert at.button[0].label == "코멘트 다시 생성"
    assert "처리 후 std가 커졌습니다." in texts(at.markdown)
    assert backend["calls"] == []


def test_validation_comment_uses_case_frame(backend):
    at = run(validation_app)
    at.button[0].click().run()
    record = backend["records"][0]
    assert record["frame"] == "case" and record["algorithm"] == llm_tab_view.VALIDATION_ALGORITHM
    assert at.dataframe[0].value["항목"].tolist() == ["전체 분포"]


def test_no_payload_shows_hint(backend):
    at = run(has_payload=False)
    assert len(at.button) == 0
    assert "영상처리를 고르고 ROI를 지정하면" in texts(at.caption)


@pytest.mark.parametrize("has_payload", [True, False])
def test_guest_sees_nothing(backend, has_payload):
    at = run(role="guest", has_payload=has_payload)
    assert len(at.button) == 0 and len(at.caption) == 0 and len(at.subheader) == 0


@pytest.mark.parametrize("role", ["admin", "registrar"])
def test_non_reviewer_cannot_create(backend, role):
    at = run(role=role)
    assert len(at.button) == 0
    assert "담당 검토자만" in texts(at.info)


@pytest.mark.parametrize(
    "error, message",
    [(users.PermissionDenied("x"), "담당 검토자"), (cases.CaseError("x"), "배정되지 않은")],
)
def test_no_access_shows_reason(backend, error, message):
    backend["error"] = error
    at = run()
    assert len(at.button) == 0
    assert message in texts(at.info)


def test_llm_failure_shows_message(backend, monkeypatch):
    def fail(*args, **kwargs):
        raise llm.LLMError("LLM 서버에 오류가 있습니다.")

    monkeypatch.setattr(analysis, "get_or_create_opinion", fail)
    at = run()
    at.button[0].click().run()
    assert "LLM 서버" in texts(at.error)


# ---------- 검토하기의 LLM 참고 모음 ----------


def test_case_check_points_collects_and_dedups(backend):
    ai_metrics = {"structures": {"lv_cavity": {}}, "frame": {"slice": 3, "phase": 1, "phase_label": "ED"}}
    backend["records"] = [
        {"record_id": "a1", "algorithm": "llm_image_roi", "frame": "IM-1", "metrics": IMAGE_PAYLOAD},
        {"record_id": "a2", "algorithm": "ai_cine_mobileunetv2", "frame": "IM-2", "metrics": ai_metrics},
        {"record_id": "a3", "algorithm": "llm_case_validation", "frame": "case", "metrics": VALIDATION_PAYLOAD},
        {"record_id": "a4", "algorithm": "threshold", "frame": "IM-1", "metrics": {"x": 1}},
    ]
    opinion = lambda points, instruction, summary="s": {  # noqa: E731
        "opinion": {"summary": summary, "check_points": points}, "instruction": instruction,
    }
    backend["opinions"] = {
        "a1": [opinion(["단면 6 ES 경계"], llm.IMAGE_INSTRUCTION, "영상 요약")],
        "a2": [
            opinion(["옛 문구"], "old"),
            opinion(["내강 경계", "단면 6 ES 경계"], llm.DEFAULT_INSTRUCTION),
        ],
        "a3": [opinion(["단면 1 ED"], llm.VALIDATION_INSTRUCTION), opinion(["단면 1 ES"], "old")],
    }

    found = llm_tab_view.case_check_points("u1", "C1")
    assert found == [
        {"text": "단면 6 ES 경계", "kind": "영상", "where": "단면 6, 위상 8 (ES)", "summary": "영상 요약"},
        {"text": "내강 경계", "kind": "AI 분할", "where": "단면 3, 위상 1 (ED)", "summary": "s"},
        {"text": "단면 1 ED", "kind": "성능 검증", "where": "케이스 전체", "summary": "s"},
    ]


@pytest.mark.parametrize("error", [users.PermissionDenied("x"), cases.CaseError("x")])
def test_case_check_points_without_access_is_empty(backend, error):
    backend["error"] = error
    assert llm_tab_view.case_check_points("u1", "C1") == []
