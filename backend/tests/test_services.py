from app.schemas import CopyGenerateRequest, FrameworkExtractRequest
from app.services.safety_service import check_copy_safety
from app.services.llm_service import (
    _fallback_copy,
    _fallback_framework,
    _fallback_search_intent,
    _fallback_topics,
    _visible_length,
)
from app.schemas import DescriptionGenerateRequest
from app.services.description_service import PLATFORM_LIMITS, _fallback_description, _fit_length, _score


def test_check_copy_safety_detects_phone_and_key():
    phone = "138" + "0013" + "8000"
    api_key = "sk-" + "testabcdefghijklmnop"
    report = check_copy_safety(f"联系 {phone}，key={api_key}", [])

    labels = {issue.label for issue in report.issues}
    assert "手机号" in labels
    assert "API Key" in labels or "Token" in labels
    assert report.risk_level == "高"


def test_check_copy_safety_detects_forbidden_words():
    report = check_copy_safety("这个方案保证转化，而且必爆。", ["必爆"])

    labels = {issue.label for issue in report.issues}
    assert "禁用词" in labels
    assert report.score < 96


def test_fallback_topics_reflect_seed_keyword():
    topics = _fallback_topics("obsidian使用", "小红书", 3)

    assert len(topics) == 3
    assert all("obsidian使用" in topic.title for topic in topics)
    assert all(topic.source == "local-fallback" for topic in topics)


def test_fallback_copy_respects_requested_word_count():
    payload = CopyGenerateRequest(
        platform="小红书",
        topic="obsidian使用方法：为什么很多人一开始就做错了",
        word_count=800,
        persona="专业但说人话的新媒体内容作者",
        tone="年轻、犀利、种草、高转化",
        forbidden_words=[],
        material_ids=[],
        seed="",
    )

    result = _fallback_copy(payload, [])

    assert result["model"] == "local-fallback"
    assert _visible_length(result["copy"]) >= 680


def test_fallback_framework_extracts_reusable_structure():
    payload = FrameworkExtractRequest(
        platform="小红书",
        topic="装修预算为什么总是超支",
        material_ids=[],
        seed="适合装修业主避坑",
    )

    result = _fallback_framework(payload, [])

    assert result["model"] == "local-fallback"
    assert result["source"] == "local-fallback"
    assert "装修预算为什么总是超支" in result["title"]
    assert len(result["opening_hooks"]) >= 3
    assert len(result["structure_steps"]) >= 4
    assert len(result["reusable_rules"]) >= 4


def test_fallback_search_intent_expands_beginner_safety_query():
    intent = _fallback_search_intent("Codex新手怎么用这个放心")

    assert intent.source == "local-fallback"
    assert "Codex" in intent.expanded_terms
    assert "小白" in intent.expanded_terms
    assert "入门" in intent.expanded_terms
    assert "避坑" in intent.expanded_terms
    assert "安全" in intent.expanded_terms


def test_description_fallback_contains_brand_city_and_relevant_tags():
    payload = DescriptionGenerateRequest(
        platform="抖音",
        has_script=False,
        video_brief="长春旧房翻新工地现场，展示拆改和水电施工",
        content_type="旧房翻新",
        need_hashtags=True,
    )

    result = _fallback_description(payload)

    assert "长春润美居装饰" in result["description"]
    assert "旧房翻新" in result["business_tags"]
    assert "#长春装修" in result["description"]


def test_description_length_and_score_follow_platform_rules():
    payload = DescriptionGenerateRequest(
        platform="快手",
        original_script="真实工地施工展示",
        content_type="真实工地",
    )
    minimum, _, maximum = PLATFORM_LIMITS[payload.platform]
    fitted = _fit_length("施工现场。", minimum, maximum)
    score, details = _score(_fallback_description(payload)["description"], payload)

    assert minimum <= len(fitted) <= maximum
    assert score >= 90
    assert len(details) == 5
