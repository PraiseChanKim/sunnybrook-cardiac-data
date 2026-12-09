from pathlib import Path

import numpy as np
import pytest

from src.imaging.ai_batch_evaluation import (
    LV_CAVITY, LV_MYO, eligible_case_frames, run_case_evaluation,
)


def make_files(tmp_path):
    root = tmp_path / "contours"
    folder = root / "SC-HF-I-01" / "contours-manual" / "IRCCI-expert"
    folder.mkdir(parents=True)
    files = [tmp_path / f"IM-0001-000{i}.dcm" for i in range(1, 4)]
    for file in files:
        file.touch()
    for file in files[:2]:
        (folder / f"{file.stem}-icontour-manual.txt").touch()
    (folder / f"{files[0].stem}-ocontour-manual.txt").touch()
    return files, root


def test_region_eligibility_requires_appropriate_ground_truth(tmp_path):
    files, root = make_files(tmp_path)
    assert eligible_case_frames(files, root, "SC-HF-I-01", LV_CAVITY) == files[:2]
    assert eligible_case_frames(files, root, "SC-HF-I-01", LV_MYO) == files[:1]
    with pytest.raises(ValueError):
        eligible_case_frames(files, root, "SC-HF-I-01", "invalid")


def test_real_predictions_evaluated_only_after_model_inference(tmp_path):
    files, root = make_files(tmp_path)
    inner = np.array([[2,2], [4,2], [4,4], [2,4]], dtype=np.float32)
    calls = []
    progress = []

    def predict(path):
        calls.append(path.name)
        labels = np.zeros((8, 8), dtype=np.uint8)
        if path == files[0]:
            labels[2:5, 2:5] = 1  # perfect agreement, Dice=1
        else:
            labels[0:2, 0:2] = 1  # no agreement, Dice=0
        return labels

    def expert_loader(contour_root, case_name, stem):
        assert case_name == "SC-HF-I-01"
        return {"inner": inner}

    result = run_case_evaluation(
        files, root, "SC-HF-I-01", LV_CAVITY, 1,
        predict, expert_loader,
        on_progress=lambda done, total: progress.append((done,total)),
    )
    assert calls == [files[0].name, files[1].name]
    assert result["eligible_count"] == 2
    assert [r["Dice"] for r in result["rows"]] == [1, 0]
    assert result["errors"] == []
    assert progress == [(1, 2), (2, 2)]


def test_failed_frames_are_reported_not_silently_dropped(tmp_path):
    files, root = make_files(tmp_path)

    def bad_predict(path):
        raise RuntimeError("sample decode error")

    result = run_case_evaluation(
        files, root, "SC-HF-I-01", LV_MYO, 2,
        bad_predict, lambda *args: {},
    )
    assert result["eligible_count"] == 1
    assert not result["rows"]
    assert result["errors"] == [{"파일": files[0].name, "오류": "sample decode error"}]


def test_reject_invalid_class(tmp_path):
    files, root = make_files(tmp_path)
    with pytest.raises(ValueError):
        run_case_evaluation(files, root, "SC-HF-I-01", LV_CAVITY, 4, lambda p: None, lambda *a: {})
