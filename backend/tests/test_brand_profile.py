from __future__ import annotations

from app.brand_profile import (
    BRAND_NAME,
    CORE_SERVICES,
    DEFAULT_TARGET_AUDIENCE,
    FOUNDER_NAME,
    PERSONAL_IP_DISPLAY_NAME,
    UNVERIFIED_CLAIM_TYPES,
    normalize_public_brand_names,
    public_brand_context,
)
from app.schemas import CopyGenerateRequest, DescriptionGenerateRequest, GeoArticleGenerateRequest
from app.services.description_service import _model_messages
from app.services.prompt_builder import build_copy_prompt
from app.services.safety_service import check_copy_safety


def test_canonical_brand_profile_covers_double_ip_and_business_scope() -> None:
    context = public_brand_context(include_personal_ip=True)

    assert context["brand_name"] == BRAND_NAME
    assert context["positioning"] == "长春中高端装饰设计品牌"
    assert context["personal_ip"] == {
        "founder_and_principal": FOUNDER_NAME,
        "name": "长春装修静姐",
        "display_name": PERSONAL_IP_DISPLAY_NAME,
        "role": "以接地气的装修实战派专家身份，输出真实、有用、有温度的内容，帮助长春业主了解装修、规避陷阱并作出适合自己的选择",
        "usage_rule": f"个人内容可使用“{PERSONAL_IP_DISPLAY_NAME}”或“长春装修静姐”；介绍其身份时可写“{BRAND_NAME}创始人及主理人{FOUNDER_NAME}”，不得虚构其他履历。",
    }
    assert {"中高端家装整装", "大平层设计", "大宅别墅全案设计", "软装设计", "半包", "局部改造"}.issubset(CORE_SERVICES)
    assert {"成立时间", "团队规模", "从业年限", "奖项资质", "具体价格", "未审核的案例数据"}.issubset(UNVERIFIED_CLAIM_TYPES)


def test_known_historical_company_names_are_normalized_for_public_output() -> None:
    historical = "长春润美居空间设计、润美居空间设计、吉林省润美居装饰装潢工程有限公司、润美居装饰、润美居"

    normalized = normalize_public_brand_names(historical)

    assert normalized == "、".join([BRAND_NAME] * 5)
    assert normalize_public_brand_names(f"{PERSONAL_IP_DISPLAY_NAME}来自{BRAND_NAME}") == f"{PERSONAL_IP_DISPLAY_NAME}来自{BRAND_NAME}"

    safety = check_copy_safety("润美居装饰分享长春装修建议。")
    assert any(issue.label == "品牌名称不统一" for issue in safety.issues)
    assert not any(issue.label == "品牌名称不统一" for issue in check_copy_safety(f"{PERSONAL_IP_DISPLAY_NAME}来自{BRAND_NAME}。").issues)


def test_generation_defaults_and_prompts_share_the_brand_profile() -> None:
    copy_request = CopyGenerateRequest(topic="长春大平层全案设计")
    description_request = DescriptionGenerateRequest(original_script="讲大平层动线和收纳。")
    article_request = GeoArticleGenerateRequest()

    copy_messages = build_copy_prompt(copy_request, [])
    description_messages = _model_messages(description_request, [], [])

    assert PERSONAL_IP_DISPLAY_NAME in copy_request.persona
    assert DEFAULT_TARGET_AUDIENCE == description_request.target_audience == article_request.target_audience
    assert BRAND_NAME in copy_messages[0]["content"]
    assert "中高端家装" in copy_messages[0]["content"]
    assert FOUNDER_NAME in copy_messages[1]["content"]
    assert BRAND_NAME in description_messages[0]["content"]
    assert PERSONAL_IP_DISPLAY_NAME in description_messages[0]["content"]
    assert "团队规模" in description_messages[1]["content"]
