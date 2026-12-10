"""도움말 글·용어 사전·상태 배지 테스트."""

from streamlit.testing.v1 import AppTest

from src.ui import help_content, layout


def test_every_role_has_a_guide():
    from src.ui.auth_view import ROLE_LABELS

    for role in ROLE_LABELS:
        assert help_content.ROLE_GUIDES[role], role


def test_case_group_from_sunnybrook_ids():
    assert help_content.case_group("SC-HF-I-01") == "심부전 (허혈성)"
    assert help_content.case_group("SC-HF-NI-34") == "심부전 (비허혈성)"
    assert help_content.case_group("SC-HYP-03") == "좌심실 비대"
    assert help_content.case_group("SC-N-40") == "정상"
    assert help_content.case_group("sc-n-02") == "정상"
    for other in ("UP-CASE-1", "", None, "SC-X-01", "SC-HF-I-01/../x"):
        assert help_content.case_group(other) is None


def test_glossary_search():
    assert help_content.search_glossary("") == help_content.GLOSSARY
    terms = [term for term, _ in help_content.search_glossary("ef")]
    assert "박출률 (EF)" in terms
    assert help_content.search_glossary("없는말ㅋ") == []
    # 용어 이름이 겹치지 않는다
    names = [term for term, _ in help_content.GLOSSARY]
    assert len(names) == len(set(names))


def test_badge_escapes_and_falls_back():
    html = layout.badge_html("<b>완료</b>", "done")
    assert "&lt;b&gt;" in html and "#ff999c" in html
    assert layout.BADGE_STYLES["muted"] in layout.badge_html("x", "unknown")


def _help_app(role):
    from src.ui.help_view import render_help

    render_help(role)


def test_help_view_renders_and_searches():
    at = AppTest.from_function(_help_app, args=("guest",)).run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "검토가 끝나고 공개된 케이스만" in text
    assert "Space" in text

    at.text_input(key="help_glossary_search").input("Dice").run()
    text = " ".join(m.value for m in at.markdown)
    assert "Dice 계수" in text and "박출률" not in text
