import pytest

from src.imaging.ai_class_labels import (
    CLASS_NAMES,
    CLASS_COLORS_RGB,
    class_option,
    class_display_name,
    class_for_expert_region,
)


def test_class_names_and_palette_are_complete():
    assert set(CLASS_NAMES) == {0, 1, 2, 3}
    assert set(CLASS_COLORS_RGB) == {1, 2, 3}
    assert 'LV Cavity' in CLASS_NAMES[1]
    assert 'LV Myocardium' in CLASS_NAMES[2]
    assert 'RV Cavity' in CLASS_NAMES[3]


def test_display_keeps_raw_id():
    assert class_option(1).startswith('Class 1 · ')
    assert 'Class 3' in class_display_name(3)


def test_default_expert_region_hypotheses():
    assert class_for_expert_region('좌심실 내강 (LV cavity)') == 1
    assert class_for_expert_region('심근 (LV myocardium)') == 2
    with pytest.raises(ValueError):
        class_for_expert_region('RV')
