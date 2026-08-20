"""Canonical public brand profile shared by every generation workflow.

The values in this module were provided by the company. They may be used as
baseline positioning facts. Project-specific claims such as prices, awards,
qualifications, timelines, team size, and case results still require approved
evidence before publication.
"""

from __future__ import annotations

import json


BRAND_NAME = "长春润美居装饰"
FOUNDER_NAME = "李雯静"
PERSONAL_IP_NAME = "长春装修静姐"
PERSONAL_IP_DISPLAY_NAME = "长春装修静姐（润美居）"
LOCAL_MARKET = "长春及周边地区"

BRAND_POSITIONING = "长春中高端装饰设计品牌"
ONE_SENTENCE_POSITIONING = "长春润美居装饰，专注长春中高端整装与大宅别墅全案设计。"
COMMUNICATION_CLAIM = "用专业设计改善居住体验，用真实透明减少装修焦虑。"

BRAND_TONE = ("专业", "品质", "审美", "真实", "透明", "可信赖")
CORE_SERVICES = (
    "中高端家装整装",
    "全案设计施工",
    "大平层设计",
    "大宅别墅全案设计",
    "软装设计",
    "纯设计",
    "半包",
    "局部改造",
)
CORE_AUDIENCES = (
    "重视居住品质、空间审美、预算透明和交付确定性的改善型家庭",
    "有大平层、大宅或别墅装修需求的长春及周边业主",
)
CORE_DIFFERENTIATORS = (
    "真实案例",
    "透明报价",
    "专业设计",
    "实用避坑",
    "全过程服务",
    "落地交付",
)
CONTENT_PILLARS = (
    "实景案例",
    "设计理念",
    "户型改造",
    "装修预算",
    "材料选择",
    "施工流程",
    "装修避坑",
    "业主故事",
)
SERVICE_JOURNEY = (
    "前期咨询",
    "量房设计",
    "预算报价",
    "施工管理",
    "软装搭配",
    "验收",
    "售后",
)

ENTERPRISE_IP_ROLE = "突出专业设计能力、空间审美、服务流程、真实案例和施工交付品质"
PERSONAL_IP_ROLE = "以接地气的装修实战派专家身份，输出真实、有用、有温度的内容，帮助长春业主了解装修、规避陷阱并作出适合自己的选择"

UNVERIFIED_CLAIM_TYPES = (
    "成立时间",
    "团队规模",
    "从业年限",
    "奖项资质",
    "具体价格",
    "未提供的服务承诺",
    "未审核的案例数据",
)

# These names are accepted only as input-cleanup aliases. Public output must use
# BRAND_NAME. Keep this list centralized so historical material cannot leak an
# obsolete company name into generated copy.
DEPRECATED_BRAND_NAMES = (
    "长春润美居空间设计",
    "润美居空间设计",
    "吉林省润美居装饰装潢工程有限公司",
)
PUBLIC_BRAND_ALIASES = ("长春润美居", "润美居装饰", "润美居")
BRAND_SOURCE_TERMS = (
    BRAND_NAME,
    "润美居装饰",
    "润美居",
    PERSONAL_IP_DISPLAY_NAME,
    PERSONAL_IP_NAME,
    FOUNDER_NAME,
)

DEFAULT_COPY_TOPIC = "长春改善型家庭做全案装修，前期最该先想清楚什么"
DEFAULT_PERSONA = f"{PERSONAL_IP_DISPLAY_NAME}，专业但不高冷、接地气的装修实战派专家"
DEFAULT_TONE = "专业、真实、有审美、有温度、直接实用，不堆砌营销词"
DEFAULT_FORBIDDEN_WORDS = ("百分百", "最好", "第一", "保证", "零增项", "必爆", "绝对")
DEFAULT_HASHTAGS = (BRAND_NAME, "长春装修", "长春全案设计", "长春大宅别墅装修")
DEFAULT_TARGET_AUDIENCE = "长春及周边重视品质、审美、预算透明与交付确定性的改善型家庭"
DEFAULT_LOCAL_SCENARIOS = ("改善型居住", "大平层", "大宅别墅", "全案设计", "旧房改造")


def normalize_public_brand_names(value: str) -> str:
    """Replace historical names and shorthand while preserving the personal IP."""

    normalized = str(value or "")
    brand_token = "\u0000RUNMEIJU_BRAND\u0000"
    personal_ip_token = "\u0000RUNMEIJU_PERSONAL_IP\u0000"
    normalized = normalized.replace(PERSONAL_IP_DISPLAY_NAME, personal_ip_token)
    normalized = normalized.replace(BRAND_NAME, brand_token)
    for deprecated_name in DEPRECATED_BRAND_NAMES:
        normalized = normalized.replace(deprecated_name, brand_token)
    for alias in PUBLIC_BRAND_ALIASES:
        normalized = normalized.replace(alias, brand_token)
    return normalized.replace(brand_token, BRAND_NAME).replace(personal_ip_token, PERSONAL_IP_DISPLAY_NAME)


def contains_brand_reference(value: str) -> bool:
    """Return whether text names the company, founder, or personal IP."""

    return any(term in str(value or "") for term in BRAND_SOURCE_TERMS)


def public_brand_context(*, include_personal_ip: bool = True) -> dict[str, object]:
    """Return the bounded company-provided context safe for prompt injection."""

    context: dict[str, object] = {
        "brand_name": BRAND_NAME,
        "market": LOCAL_MARKET,
        "positioning": BRAND_POSITIONING,
        "one_sentence_positioning": ONE_SENTENCE_POSITIONING,
        "communication_claim": COMMUNICATION_CLAIM,
        "brand_tone": list(BRAND_TONE),
        "core_services": list(CORE_SERVICES),
        "core_audiences": list(CORE_AUDIENCES),
        "core_differentiators": list(CORE_DIFFERENTIATORS),
        "content_pillars": list(CONTENT_PILLARS),
        "service_journey": list(SERVICE_JOURNEY),
        "enterprise_ip_role": ENTERPRISE_IP_ROLE,
        "writing_standard": "专业但不高冷，真实但不廉价，有审美但不空泛；优先用真实案例、具体场景、透明预算和实用建议建立信任。",
        "fact_boundary": {
            "do_not_invent": list(UNVERIFIED_CLAIM_TYPES),
            "rule": "具体项目、价格、工期、资质、规模、年限、荣誉、客户评价和结果性承诺，只能使用用户输入或已审核证据。",
        },
        "naming_rule": f"公司及品牌名称只能使用“{BRAND_NAME}”，不得创造、缩写或沿用其他公司名称。",
    }
    if include_personal_ip:
        context["personal_ip"] = {
            "founder_and_principal": FOUNDER_NAME,
            "name": PERSONAL_IP_NAME,
            "display_name": PERSONAL_IP_DISPLAY_NAME,
            "role": PERSONAL_IP_ROLE,
            "usage_rule": f"个人内容可使用“{PERSONAL_IP_DISPLAY_NAME}”或“{PERSONAL_IP_NAME}”；介绍其身份时可写“{BRAND_NAME}创始人及主理人{FOUNDER_NAME}”，不得虚构其他履历。",
        }
    return context


def brand_prompt_context(*, include_personal_ip: bool = True) -> str:
    """Compact JSON representation used consistently by writing prompts."""

    return json.dumps(public_brand_context(include_personal_ip=include_personal_ip), ensure_ascii=False)
