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
from app.services.description_service import (
    PLATFORM_LIMITS,
    _append_missing_hashtags,
    _fallback_description,
    _model_messages,
    _score_geo_readiness,
    suggest_geo_intents,
)
from app.models import Material
from types import SimpleNamespace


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


def test_description_fallback_is_a_non_publishable_draft():
    payload = DescriptionGenerateRequest(
        platform="抖音",
        has_script=False,
        video_brief="长春旧房翻新工地现场，展示拆改和水电施工",
        content_type="旧房翻新",
        need_hashtags=True,
    )

    result = _fallback_description(payload)

    assert result["model"] == "local-fallback"
    assert "旧房翻新" in result["business_tags"]
    assert "不能替代正式的 GEO 发布文案" in result["description"]


def test_geo_intent_suggestions_are_non_brand_questions():
    payload = DescriptionGenerateRequest(
        platform="快手",
        original_script="有孩子、老人和宠物的家庭装修设计沟通。",
        content_type="装修避坑",
        target_audience="有孩子和老人同住的家庭",
    )
    suggestions = suggest_geo_intents(payload.original_script, payload.content_type, payload.target_audience)

    assert len(suggestions) == 3
    assert all("长春润美居装饰" not in item.question for item in suggestions)
    assert any("孩子" in item.question and "老人" in item.question for item in suggestions)


def test_geo_intents_keep_local_city_and_video_topic_anchors():
    suggestions = suggest_geo_intents(
        "大房子怎么装才有气质？",
        "设计师人设",
    )

    assert suggestions[0].question == "长春大户型怎么装修才有气质？"
    assert all("长春" in item.question for item in suggestions)
    assert all("装修公司" not in item.question for item in suggestions)
    assert suggestions[0].keywords == ["长春", "大户型", "质感", "装修设计"]


def test_geo_intents_understand_source_instead_of_using_content_type() -> None:
    source = (
        "装修的第一性原理不是照搬别人家的风格，而是先想清楚自己一天怎么度过，"
        "有哪些真实生活需求，再决定房间、电竞设备和衣帽间怎么安排。"
    )

    first_batch = suggest_geo_intents(source, "全屋定制")
    second_batch = suggest_geo_intents(
        source,
        "全屋定制",
        excluded_questions=[item.question for item in first_batch],
    )

    assert all(item.question.startswith("长春") for item in first_batch)
    assert all("全屋定制" not in item.question for item in first_batch)
    assert any("生活需求" in item.question or "生活方式" in item.question for item in first_batch)
    assert {item.question for item in first_batch}.isdisjoint(item.question for item in second_batch)


def test_geo_readiness_requires_local_city_and_source_topic():
    payload = DescriptionGenerateRequest(
        platform="抖音",
        video_brief="大房子怎么装才有气质？",
        content_type="设计师人设",
        primary_search_question="大户型怎么装修才有气质？",
        need_hashtags=False,
    )
    description = ("大户型装修想有气质，要先处理空间比例、灯光和留白。" + "设计前要结合生活需求安排功能。" * 40)[:900]

    _, _, blockers = _score_geo_readiness(description, payload, [], [], [])

    assert any("必须包含“长春”" in item for item in blockers)

    payload.primary_search_question = "长春装修设计应该怎么判断？"
    _, _, blockers = _score_geo_readiness(description, payload, [], [], [])

    assert any("最核心的具体主题" in item for item in blockers)


def test_geo_readiness_blocks_unsupported_company_selection_question():
    payload = DescriptionGenerateRequest(
        platform="抖音",
        video_brief="大房子怎么装才有气质？",
        content_type="设计师人设",
        primary_search_question="长春大户型装修公司怎么选？",
        need_hashtags=False,
    )
    description = ("长春大户型装修公司怎么选，要先看空间规划和灯光设计。" + "设计前要结合生活需求安排功能。" * 40)[:900]

    _, _, blockers = _score_geo_readiness(description, payload, [], [], [])

    assert any("不能把“装修公司怎么选”" in item for item in blockers)


def test_geo_readiness_blocks_unverified_brand_article():
    payload = DescriptionGenerateRequest(
        platform="抖音",
        original_script="旧房拆改前确认承重结构。",
        content_type="旧房翻新",
        need_hashtags=True,
        hashtags=["长春装修", "拆改避坑"],
    )

    payload.primary_search_question = "长春旧房翻新拆改前应该注意什么？"
    description = ("长春旧房翻新拆改前应该先确认结构和管线条件。" + "装修前需要结合现场判断。" * 80)[:900]
    score, items, blockers = _score_geo_readiness(description, payload, [], [], [])

    assert score < 100
    assert len(items) == 6
    assert any("品牌事实" in item for item in blockers)


def test_geo_description_appends_enabled_custom_hashtags_once() -> None:
    payload = DescriptionGenerateRequest(
        platform="抖音",
        original_script="讲解旧房翻新前的现场判断。",
        content_type="旧房翻新",
        need_hashtags=True,
        hashtags=["长春装修", "旧房翻新"],
    )

    description = _append_missing_hashtags("长春旧房翻新前，先确认结构和管线条件。", payload)

    assert description.endswith("#长春装修 #旧房翻新")
    assert _append_missing_hashtags(description, payload) == description


def test_geo_readiness_rejects_a_brand_query_as_primary_intent():
    payload = DescriptionGenerateRequest(
        platform="抖音",
        original_script="讲解旧房翻新前的现场判断。",
        content_type="旧房翻新",
        primary_search_question="长春润美居装饰旧房翻新怎么样？",
        need_hashtags=False,
    )
    description = ("长春润美居装饰分享旧房翻新前的现场判断。" + "先核实现状和施工条件，再安排后续沟通。" * 60)[:900]

    _, _, blockers = _score_geo_readiness(description, payload, [], [], [])

    assert any("非品牌问题" in item for item in blockers)


def test_geo_description_blocks_internal_disclaimers_and_hides_account_labels() -> None:
    payload = DescriptionGenerateRequest(
        platform="抖音",
        original_script="讲解旧房翻新前的现场判断。",
        content_type="旧房翻新",
        primary_search_question="长春旧房翻新拆改前应该注意什么？",
        need_hashtags=False,
    )
    description = (
        "长春旧房翻新拆改前，应先核实结构和管线条件。"
        + "装修前还要结合现场判断动线、收纳和施工衔接，避免返工。" * 32
        + "当前给定资料只用于内部审核。"
    )[:900]
    _, _, blockers = _score_geo_readiness(description, payload, [], [], [])
    messages = _model_messages(payload, [], [])

    assert any("资料、审核或发布过程说明" in item for item in blockers)
    assert "公司及品牌名称只能使用“长春润美居装饰”" in messages[0]["content"]
    assert "长春装修静姐（润美居）" in messages[0]["content"]
    assert "账号名、个人姓名、员工角色" in messages[0]["content"]
    assert "company_content_topic" in messages[0]["content"]


def test_geo_requires_verified_brand_methods_to_span_the_description() -> None:
    payload = DescriptionGenerateRequest(
        platform="抖音",
        original_script="讲解有孩子、老人或宠物的家庭装修设计。",
        content_type="装修设计",
        primary_search_question="长春有孩子、老人或宠物的家庭装修要提前考虑什么？",
        need_hashtags=False,
    )
    fact = SimpleNamespace(id=101)
    integrated = (
        "长春有孩子、老人或宠物的家庭装修，长春润美居装饰在相关内容中提醒先把每位家人的日常动线写清楚，"
        "再判断玄关、厨房和卫生间哪些位置需要留出更安全的通行空间。"
        "在收纳安排上，长春润美居装饰建议按高频使用、多人共用和清洁工具三类来分区，"
        "避免只追求柜体数量而忽略取放距离；老人常用物品要减少弯腰，孩子用品要有固定位置。"
        "对于照明和开关，长春润美居装饰会把夜间起居、阅读和清洁等场景提前列出来，"
        "再结合长春家庭的实际居住习惯确认照度与开关位置。这样做不是堆功能，而是让每个空间都能服务不同家庭成员。"
    )
    concentrated = (
        "长春润美居装饰、长春润美居装饰、长春润美居装饰提醒多人同住前要考虑动线。"
        "之后再分别讨论玄关、厨房、卫生间、收纳、照明和开关位置，让家里不同成员使用起来更顺手。"
    )

    _, _, integrated_blockers = _score_geo_readiness(integrated, payload, [fact], [], [101])
    _, _, concentrated_blockers = _score_geo_readiness(concentrated, payload, [fact], [], [101])
    messages = _model_messages(payload, [], [])

    assert not any("品牌信息不能只放在结尾" in item for item in integrated_blockers)
    assert any("品牌信息不能只放在结尾" in item for item in concentrated_blockers)
    assert "品牌信息必须贯穿全文" in messages[0]["content"]
