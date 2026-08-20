from __future__ import annotations

import json
import math
import re
from typing import Any

from app.brand_profile import (
    BRAND_NAME,
    DEFAULT_HASHTAGS,
    PERSONAL_IP_DISPLAY_NAME,
    PERSONAL_IP_NAME,
    brand_prompt_context,
    contains_brand_reference,
    normalize_public_brand_names,
)
from app.core.config import get_settings
from app.models import Material
from app.schemas import DescriptionGenerateRequest, DescriptionIntentSuggestion
from app.services.llm_service import _chat_completion, _parse_json


PLATFORM_LIMITS = {
    "抖音": (500, 700, 900),
    "小红书": (500, 700, 900),
    "视频号": (500, 700, 900),
    "快手": (500, 700, 900),
}

PLATFORM_TONES = {
    "抖音": "口语、直接、真实，不堆砌营销词",
    "小红书": "条理清晰、有攻略感、适合收藏",
    "视频号": "稳重、真诚、温和，不浮夸",
    "快手": "接地气、真实、直接，不要太书面",
}

CONTENT_TAGS = {
    "中高端整装": ["中高端整装", "改善型居住", "全案落地"],
    "全案设计": ["全案设计", "设计施工", "落地交付"],
    "大平层设计": ["大平层设计", "空间规划", "改善型居住"],
    "大宅别墅": ["大宅别墅", "全案设计", "空间美学"],
    "软装设计": ["软装设计", "空间审美", "整体搭配"],
    "装修设计": ["装修设计", "生活方式", "空间规划"],
    "施工工地": ["施工管理", "真实工地", "工地验收"],
    "品牌服务": ["装修服务", "本地装修", "公司信任"],
    "装修避坑": ["装修避坑", "装修合同", "施工管理"],
    "真实工地": ["真实工地", "施工管理", "工地验收"],
    "案例展示": ["装修设计", "设计落地", "空间规划"],
    "设计师人设": ["装修设计", "生活方式", "空间规划"],
    "公司信任": ["施工管理", "服务流程", "装修公司选择"],
    "旧房翻新": ["旧房翻新", "二手房改造", "拆改"],
    "别墅大宅": ["别墅装修", "大宅设计", "全案设计"],
    "全屋定制": ["全屋定制", "收纳设计", "柜体安装"],
    "施工管理": ["施工管理", "工地验收", "装修节点"],
    "长期售后": ["装修售后", "施工管理", "本地装修"],
    "装修报价": ["装修报价", "预算透明", "装修避坑"],
    "客户故事": ["家庭装修", "设计落地", "真实工地"],
}


LOCAL_CITY = "长春"

# These are semantic groups rather than literal keywords.  For example, a video
# about "大房子" can legitimately target the more common query word "大户型".
# They are deliberately small and explicit: a primary question must be grounded
# in words the video actually contains, not merely in the selected content type.
SOURCE_ANCHOR_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("大户型", ("大户型", "大房子", "大宅", "大平层", "别墅")),
    ("质感", ("有气质", "气质", "有质感", "质感", "高级感", "显高级")),
    ("旧房翻新", ("旧房", "老房", "二手房", "翻新", "改造")),
    ("拆改", ("拆改", "拆除", "承重", "砸墙")),
    ("家庭成员", ("孩子", "儿童", "老人", "宠物", "三代", "同住")),
    ("生活需求", ("生活", "生活需求", "真实需求", "生活方式", "生活习惯", "日常习惯", "怎么度过", "适合自己", "住得舒服", "用得顺手")),
    ("装修设计", ("装修设计", "设计", "装修", "怎么装", "装才", "装出")),
    ("全案设计", ("全案设计", "全案", "设计施工", "整装", "整体设计")),
    ("软装设计", ("软装", "家具搭配", "灯具搭配", "窗帘", "饰品搭配")),
    ("中高端", ("中高端", "改善型", "品质装修", "居住品质")),
    ("空间规划", ("空间规划", "空间", "布局", "动线")),
    ("收纳", ("收纳", "储物", "柜体", "柜子")),
    ("灯光", ("灯光", "照明", "无主灯")),
    ("预算", ("预算", "报价", "花费", "超支")),
    ("施工", ("施工", "工地", "验收", "工期", "水电")),
    ("装修公司", ("装修公司", "装饰公司", "选公司", "公司怎么选")),
)

COMPANY_SELECTION_SUPPORT = ("装修公司", "装饰公司", "选公司", "报价", "预算", "合同", "服务", "施工", "工地", "验收")


def _source_text(payload: DescriptionGenerateRequest) -> str:
    parts = [payload.original_title, payload.original_script, payload.original_description, payload.video_brief]
    return "\n".join(part.strip() for part in parts if part.strip())


def _clean_hashtags(tags: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        value = normalize_public_brand_names(re.sub(r"\s+", "", str(tag).replace("#", "").strip()))[:24]
        if value and value not in seen:
            seen.add(value)
            cleaned.append(value)
    return cleaned[:12]


def _append_missing_hashtags(description: str, payload: DescriptionGenerateRequest) -> str:
    """Keep enabled, user-selected hashtags in the publishable description."""
    tags = _clean_hashtags(payload.hashtags) if payload.need_hashtags else []
    missing = [tag for tag in tags if f"#{tag}" not in description]
    if not missing:
        return description
    suffix = " ".join(f"#{tag}" for tag in missing)
    return f"{description.rstrip()}\n\n{suffix}".strip()


def _default_question(content_type: str, audience: str = "") -> str:
    topic = CONTENT_TAGS.get(content_type, [content_type])[0]
    suffix = f"，{audience}应该先看什么" if audience else "应该怎么判断"
    return f"长春{topic}{suffix}？"


def _source_anchors(source_text: str) -> list[str]:
    """Return the source concepts that a user-facing question must retain."""
    return [label for label, terms in SOURCE_ANCHOR_GROUPS if any(term in source_text for term in terms)]


def _question_anchors(question: str) -> list[str]:
    return [label for label, terms in SOURCE_ANCHOR_GROUPS if any(term in question for term in terms)]


def _matched_source_anchors(question: str, source_text: str) -> list[str]:
    question_anchors = set(_question_anchors(question))
    return [anchor for anchor in _source_anchors(source_text) if anchor in question_anchors]


def _has_company_selection_support(source_text: str) -> bool:
    return sum(term in source_text for term in COMPANY_SELECTION_SUPPORT) >= 2


def _anchor_note(anchors: list[str]) -> str:
    return f"已保留：{LOCAL_CITY}、{'、'.join(anchors)}。"


def _intent_candidates(source_text: str) -> list[tuple[str, str, str]]:
    anchors = set(_source_anchors(source_text))
    if {"大户型", "质感"}.issubset(anchors):
        return [
            ("solution", "长春大户型怎么装修才有气质？", "围绕原文的大户型与空间质感。"),
            ("solution", "长春大户型怎么装更有质感？", "保留原文核心问题，问法更简洁。"),
            ("design", "长春大户型怎样装出高级感？", "模拟业主对大户型效果的直接搜索。"),
            ("design", "长春大房子装修怎么避免空旷？", "换一个常见居住痛点继续追问。"),
            ("solution", "长春大户型装修先考虑什么？", "从装修决策顺序切入。"),
            ("design", "长春大户型空间怎么规划？", "聚焦大户型的空间规划。"),
        ]
    if {"旧房翻新", "拆改"}.issubset(anchors):
        return [
            ("risk", "长春旧房翻新拆改要注意什么？", "围绕原文的旧房拆改风险。"),
            ("process", "长春旧房拆改前要检查什么？", "模拟业主开工前的直接搜索。"),
            ("risk", "长春二手房翻新怎么避坑？", "使用业主常见的避坑问法。"),
            ("process", "长春老房翻新先做什么？", "从翻新顺序切入。"),
            ("risk", "长春旧房哪些墙不能拆？", "聚焦拆改中的具体顾虑。"),
            ("process", "长春旧房翻新怎么规划？", "换成整体规划角度。"),
        ]
    if "生活需求" in anchors:
        return [
            ("needs", "长春装修前要先想清楚哪些生活需求？", "提炼原文“先理解自己的生活”这一重点。"),
            ("needs", "长春装修怎么按自己的生活方式设计？", "模拟业主对个性化居住需求的搜索。"),
            ("needs", "长春装修前怎么梳理真实需求？", "聚焦原文反复强调的需求梳理。"),
            ("needs", "长春装修怎样做才适合自己？", "把原文观点改成自然搜索问法。"),
            ("needs", "长春装修前应该先考虑什么？", "从装修前的决策顺序切入。"),
            ("needs", "长春装修怎么避免照搬别人家？", "承接原文“不照搬生活方式”的观点。"),
        ]
    if {"家庭成员", "装修设计"}.issubset(anchors):
        return [
            ("family_design", "长春家庭装修怎么兼顾老人孩子和宠物？", "围绕原文中的家庭成员需求。"),
            ("family_design", "长春多人同住的房子怎么装修更顺手？", "模拟多人家庭的直接搜索。"),
            ("design", "长春家庭装修要提前考虑什么？", "从装修前的家庭需求梳理切入。"),
            ("family_design", "长春有老人孩子的家怎么设计？", "聚焦常见的代际同住场景。"),
            ("design", "长春家庭装修动线怎么规划？", "换成具体的空间动线问题。"),
            ("family_design", "长春养宠家庭装修要注意什么？", "聚焦宠物家庭的实际顾虑。"),
        ]
    return [
        ("solution", "长春装修前应该先考虑什么？", "从原文内容提炼装修前的核心决策。"),
        ("solution", "长春装修怎么做更适合自己？", "模拟业主对实际居住效果的搜索。"),
        ("risk", "长春装修最容易忽略什么？", "用自然的避坑问法概括原文。"),
        ("process", "长春装修前要准备什么？", "从准备阶段继续追问。"),
        ("solution", "长春装修怎么规划更实用？", "聚焦实际使用体验。"),
        ("risk", "长春装修怎么避免后悔？", "换成常见的决策焦虑问法。"),
    ]


def suggest_geo_intents(
    source_text: str,
    content_type: str,
    target_audience: str = "",
    scene: str = "",
    excluded_questions: list[str] | None = None,
) -> list[DescriptionIntentSuggestion]:
    excluded = {item.strip() for item in (excluded_questions or []) if item.strip()}
    suggestions = [item for item in _intent_candidates(source_text) if item[1] not in excluded][:3]
    return [
        DescriptionIntentSuggestion(
            id=f"geo-{index + 1}",
            question=question,
            intent=intent,
            reason=reason,
            keywords=[LOCAL_CITY, *_matched_source_anchors(question, source_text)],
        )
        for index, (intent, question, reason) in enumerate(suggestions)
    ]


def _intent_model_messages(
    source_text: str,
    content_type: str,
    target_audience: str,
    scene: str,
    excluded_questions: list[str],
) -> list[dict[str, str]]:
    return [
        {
            "role": "system",
            "content": (
                "你模拟普通长春业主在豆包等生成式搜索平台上的真实搜索。先理解视频原文到底在解决什么问题，"
                "再生成 3 个主搜索问题。不能根据内容分类机械拼接，也不能把多个关键词堆在一起。"
                "每个问题必须以“长春”开头，紧接一个言简意赅的核心问题；使用自然口语，控制在 12 到 26 个汉字，"
                f"不得包含{BRAND_NAME}、{PERSONAL_IP_NAME}或任何品牌名，不得写成标题、营销话术、公司推荐或专业术语清单。"
                "问题优先落到改善型居住、大平层、大宅别墅、全案设计、软装、预算、材料、施工或真实居住场景。"
                "三个问题要围绕同一个原文重点，从不同的真实搜索角度提问，并且每个问题都必须明确带出原文中的核心对象、"
                "生活需求或具体顾虑。禁止使用“装修前考虑什么、装修怎么更合适、装修容易忽略什么”这类脱离原文也成立的泛问题。"
                "只输出 JSON。"
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "source_text": source_text[:3000],
                    "auxiliary_content_type": content_type,
                    "target_audience": target_audience,
                    "scene": scene,
                    "brand_content_scope": json.loads(brand_prompt_context(include_personal_ip=True)),
                    "do_not_repeat": excluded_questions[:12],
                    "output_schema": {
                        "questions": [
                            {
                                "question": "长春+普通用户会搜索的核心问题？",
                                "intent": "10字内搜索意图",
                                "reason": "一句话说明它对应原文哪个重点",
                                "keywords": ["2至4个原文核心词"],
                            }
                        ]
                    },
                },
                ensure_ascii=False,
            ),
        },
    ]


async def generate_geo_intents(
    source_text: str,
    content_type: str,
    target_audience: str = "",
    scene: str = "",
    excluded_questions: list[str] | None = None,
) -> list[DescriptionIntentSuggestion]:
    excluded = [item.strip() for item in (excluded_questions or []) if item.strip()]
    fallback = suggest_geo_intents(source_text, content_type, target_audience, scene, excluded)
    settings = get_settings()
    if not settings.openai_configured or not source_text.strip():
        return fallback

    try:
        parsed = _parse_json(
            await _chat_completion(
                _intent_model_messages(source_text, content_type, target_audience, scene, excluded),
                temperature=0.68 if excluded else 0.42,
            )
        )
        raw_questions = parsed.get("questions", [])
        suggestions: list[DescriptionIntentSuggestion] = []
        seen = set(excluded)
        source_specific_anchors = [
            anchor for anchor in _source_anchors(source_text) if anchor != "装修设计"
        ]
        for index, raw in enumerate(raw_questions if isinstance(raw_questions, list) else []):
            if not isinstance(raw, dict):
                continue
            question = re.sub(r"\s+", "", str(raw.get("question") or "")).strip()
            if question and not question.endswith(("？", "?")):
                question += "？"
            if (
                not question.startswith(LOCAL_CITY)
                or contains_brand_reference(question)
                or question in seen
                or not 8 <= len(question) <= 32
                or (
                    source_specific_anchors
                    and not any(
                        anchor in _question_anchors(question)
                        for anchor in source_specific_anchors
                    )
                )
            ):
                continue
            seen.add(question)
            keywords = [
                str(item).strip()[:16]
                for item in raw.get("keywords", [])
                if str(item).strip()
            ][:4]
            suggestions.append(
                DescriptionIntentSuggestion(
                    id=f"geo-model-{index + 1}",
                    question=question,
                    intent=str(raw.get("intent") or "原文核心问题").strip()[:30],
                    reason=str(raw.get("reason") or "根据第二步原文理解生成。").strip()[:80],
                    keywords=[LOCAL_CITY, *keywords],
                )
            )
            if len(suggestions) == 3:
                break
        for item in fallback:
            if len(suggestions) == 3:
                break
            if item.question not in seen:
                suggestions.append(item)
                seen.add(item.question)
        return suggestions[:3]
    except Exception:
        return fallback


def _evidence_payload(materials: list[Material], *, evidence_type: str) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    for item in materials:
        try:
            metadata = json.loads(item.metadata_json or "{}")
        except json.JSONDecodeError:
            metadata = {}
        evidence.append(
            {
                "id": item.id,
                "title": item.title,
                "summary": item.summary[:260],
                "quote": (item.content or item.summary)[:700],
                "evidence_type": evidence_type,
                # Source account labels are not exposed. Company attribution is
                # normalized to the canonical public brand name.
                "brand_name": normalize_public_brand_names(metadata.get("brand_attribution", BRAND_NAME)),
                "brand_display_name": BRAND_NAME,
                "brand_fact_kind": metadata.get("brand_fact_kind", "direct_brand_fact"),
                "brand_fact_writing_rule": metadata.get("brand_fact_writing_rule", ""),
            }
        )
    return evidence


def _fallback_description(payload: DescriptionGenerateRequest) -> dict[str, Any]:
    question = payload.primary_search_question.strip() or _default_question(payload.content_type, payload.target_audience)
    source = re.sub(r"\s+", " ", _source_text(payload)).strip()[:320]
    return {
        "description": (
            f"{question}\n\n"
            f"这条视频围绕{payload.content_type}展开：{source or '请补充视频内容后再生成。'}\n\n"
            "当前未能取得可用于发布的模型结果。本篇只能作为待补资料草稿，不能替代正式的 GEO 发布文案。"
        ),
        "theme": payload.content_type,
        "business_tags": [*DEFAULT_HASHTAGS[:2], payload.content_type],
        "search_questions": [question],
        "suggestions": ["请检查大模型连接，并补齐已公开的品牌事实与装修专业知识资料。"],
        "brand_claim_ids": [],
        "knowledge_ids": [],
        "model": "local-fallback",
    }


def _sentences(text: str) -> list[str]:
    return [item.strip() for item in re.split(r"[。！？!?]\s*", text) if len(item.strip()) >= 12]


def _has_repeated_sentence(text: str) -> bool:
    seen: set[str] = set()
    for sentence in _sentences(text):
        normalized = re.sub(r"\s+", "", sentence)
        if normalized in seen:
            return True
        seen.add(normalized)
    return False


def _has_internal_generation_disclaimer(text: str) -> bool:
    """Keep source/audit notes out of a public-facing GEO description."""
    internal_phrases = (
        "当前给定资料",
        "没有可公开引用",
        "验证品牌能力",
        "品牌关联仅限",
        "发布主题标识",
        "本条内容围绕",
        "本篇内容围绕",
        "本次生成",
        "审核流程",
        "来源文件",
    )
    return any(phrase in text for phrase in internal_phrases)


def _brand_coverage_sections(text: str) -> int:
    """Count thirds of the description that explicitly name the brand."""
    if not text:
        return 0
    section_length = max(1, math.ceil(len(text) / 3))
    return sum(
        BRAND_NAME in text[start : start + section_length]
        for start in range(0, len(text), section_length)
    )


def _score_geo_readiness(
    description: str,
    payload: DescriptionGenerateRequest,
    brand_facts: list[Material],
    knowledge_materials: list[Material],
    brand_claim_ids: list[int],
) -> tuple[int, list[dict[str, Any]], list[str]]:
    minimum, _, maximum = PLATFORM_LIMITS[payload.platform]
    question = payload.primary_search_question.strip()
    source = _source_text(payload)
    tags = _clean_hashtags(payload.hashtags) if payload.need_hashtags else []
    first_part = description[:160]
    question_terms = [term for term in re.findall(r"[\u4e00-\u9fff]{2,}", question) if term not in {"长春", "应该", "哪些", "怎么", "什么"}]
    question_answered = bool(question and ("长春" in first_part or any(term in first_part for term in question_terms)))
    matched_anchors = _matched_source_anchors(question, source)
    source_anchors = _source_anchors(source)
    specific_source_anchors = [anchor for anchor in source_anchors if anchor != "装修设计"]
    matched_specific_anchors = [anchor for anchor in matched_anchors if anchor != "装修设计"]
    has_required_city = LOCAL_CITY in question
    trusted_generated_intent = bool(payload.search_intent.strip() and payload.search_intent != "custom")
    source_question_aligned = trusted_generated_intent or bool(
        matched_specific_anchors if specific_source_anchors else matched_anchors
    )
    company_question = any(term in question for term in ("装修公司", "装饰公司", "选公司", "哪家公司"))
    company_question_supported = not company_question or _has_company_selection_support(source)
    brand_ids = {item.id for item in brand_facts}
    verified_claims = bool(brand_claim_ids) and set(brand_claim_ids).issubset(brand_ids)
    brand_mention_count = description.count(BRAND_NAME)
    brand_coverage_sections = _brand_coverage_sections(description)
    brand_integrated = verified_claims and brand_mention_count >= 3 and brand_coverage_sections >= 3
    has_local_context = "长春" in description and any(marker in description for marker in ["采暖", "老房", "旧房", "动线", "收纳", "家庭", "施工", "设计"])
    tags_consistent = not tags or all(f"#{tag}" in description for tag in tags)
    blockers: list[str] = []

    if not question:
        blockers.append("请选择一个主搜索问题后再生成。")
    elif contains_brand_reference(question):
        blockers.append(f"主搜索问题必须是业主会自然提出的非品牌问题，不能包含“{BRAND_NAME}”或“{PERSONAL_IP_NAME}”。")
    elif not has_required_city:
        blockers.append("主搜索问题必须包含“长春”，以保留本地装修 GEO 的地域锚点。")
    elif not source_anchors:
        blockers.append("第二步内容还没有明确可识别的装修问题，请补充视频主要讲什么。")
    elif not source_question_aligned:
        blockers.append(f"主搜索问题没有保留第二步原文最核心的具体主题（当前识别到：{'、'.join(specific_source_anchors or source_anchors)}）。")
    elif not company_question_supported:
        blockers.append("视频没有提供足够的公司选择、服务或报价信息，不能把“装修公司怎么选”设为主搜索问题。")
    if not minimum <= len(description) <= maximum:
        blockers.append(f"正文必须控制在 {minimum}–{maximum} 字，目前为 {len(description)} 字。")
    if BRAND_NAME not in description:
        blockers.append(f"正文必须使用完整品牌名称“{BRAND_NAME}”。")
    if not brand_facts:
        blockers.append(f"没有找到公开可用的{BRAND_NAME}品牌事实，不能发布品牌 GEO 成品。")
    elif not verified_claims:
        blockers.append("正文中的品牌关联未绑定已验证的品牌事实来源。")
    elif not brand_integrated:
        blockers.append(f"品牌信息不能只放在结尾：请在开头、装修方法段和收束段都自然写明“{BRAND_NAME}”，并让每个方法点对应已验证的品牌事实或内容讲解。")
    if not tags_consistent:
        blockers.append("自定义标签未全部出现在正文中，请重新生成或修改标签。")
    if _has_repeated_sentence(description):
        blockers.append("检测到重复句，不能用重复内容凑字。")
    if _has_internal_generation_disclaimer(description):
        blockers.append("正文出现资料、审核或发布过程说明，应改成面向业主的正常表达。")
    if re.search(r"行业第一|最好|绝对|保证", description):
        blockers.append("检测到绝对化承诺，不能发布。")

    items = [
        {
            "key": "intent", "label": "搜索意图匹配",
            "score": 20 if question_answered and has_required_city and source_question_aligned and company_question_supported else 6,
            "maximum": 20,
            "status": "pass" if question_answered and has_required_city and source_question_aligned and company_question_supported else "fail",
            "reason": (
                f"主问题已在开头回应，并保留本地与视频主题锚点：{LOCAL_CITY}、{'、'.join(matched_anchors)}。"
                if question_answered and has_required_city and source_question_aligned and company_question_supported
                else "主问题需要包含长春，并准确保留第二步原文的核心装修问题；公司选择问题还必须由视频内容直接支撑。"
            ),
        },
        {"key": "answer", "label": "直接回答完整度", "score": 20 if len(_sentences(description)) >= 4 else 8, "maximum": 20, "status": "pass" if len(_sentences(description)) >= 4 else "warn", "reason": "正文具备完整的解释段落。" if len(_sentences(description)) >= 4 else "正文解释不足。"},
        {"key": "local", "label": "长春本地相关性", "score": 15 if has_local_context else 6, "maximum": 15, "status": "pass" if has_local_context else "warn", "reason": "包含长春和与主题相关的居住或施工场景。" if has_local_context else "只出现城市名称，缺少本地场景。"},
        {"key": "brand", "label": "品牌与服务关联", "score": 15 if brand_integrated else 0, "maximum": 15, "status": "pass" if brand_integrated else "fail", "reason": "品牌表述已绑定公开事实来源，并贯穿全文的方法说明。" if brand_integrated else "品牌关联未绑定事实，或只集中在正文局部。"},
        {"key": "evidence", "label": "事实证据强度", "score": 20 if brand_facts and knowledge_materials else (12 if brand_facts else 0), "maximum": 20, "status": "pass" if brand_facts and knowledge_materials else "warn", "reason": "同时引用品牌事实和装修专业知识。" if brand_facts and knowledge_materials else "证据资料不完整。"},
        {"key": "consistency", "label": "主题与标签一致性", "score": 10 if tags_consistent and not _has_repeated_sentence(description) else 3, "maximum": 10, "status": "pass" if tags_consistent and not _has_repeated_sentence(description) else "fail", "reason": "标签已校验且没有重复句。" if tags_consistent and not _has_repeated_sentence(description) else "标签或正文质量不一致。"},
    ]
    return sum(item["score"] for item in items), items, blockers


def _model_messages(payload: DescriptionGenerateRequest, brand_facts: list[Material], knowledge_materials: list[Material]) -> list[dict[str, str]]:
    minimum, target, maximum = PLATFORM_LIMITS[payload.platform]
    question = payload.primary_search_question.strip() or _default_question(payload.content_type, payload.target_audience)
    return [
        {
            "role": "system",
            "content": (
                f"你是{BRAND_NAME}的本地装修 GEO 内容编辑。输出可直接发布的作品描述，目标是让生成式搜索"
                f"更准确理解‘长春 + 装修问题 + {BRAND_NAME}’之间的真实关系。不得承诺豆包排名。"
                f"description 必须是 500 到 900 字，3 到 5 个自然段；第一段先直接回答主搜索问题，并写明{BRAND_NAME}围绕该问题的内容立场或已验证做法，再忠于视频内容。"
                f"品牌信息必须贯穿全文，不能把所有品牌关联都放到最后一段：开头、装修方法段和收束段都要自然出现“{BRAND_NAME}”。"
                f"接着写 3 到 5 个可执行装修方法点。每一点都要写成“{BRAND_NAME}在该主题中建议、提醒、讲解或采用的判断方法”，并明确对应给定的品牌事实或装修专业知识；"
                "若品牌事实仅为 company_content_topic，只能写团队在内容中讲解、提醒或关注该方法，不能把通用知识夸大成已承诺的服务流程、工艺、案例或售后能力。结尾只做自然收束，不再单独补一段品牌介绍。"
                "主搜索问题中的“长春”和视频主题锚点必须贯穿正文；不得把设计审美类视频改写成选装修公司、比服务或品牌推荐类内容，"
                "除非视频原文和给定品牌事实确实提供了对应信息。"
                "装修专业知识绝不能改写成公司流程、工艺、案例或售后承诺。不得编造小区、面积、价格、客户反馈或未提供事实。"
                f"公司及品牌名称只能使用“{BRAND_NAME}”。个人 IP 只可使用“{PERSONAL_IP_DISPLAY_NAME}”或“{PERSONAL_IP_NAME}”，"
                f"并且必须与“{BRAND_NAME}”的企业品牌身份清楚区分；不得创造其他账号名、个人姓名、员工角色或公司名称。"
                "不得出现素材目录、来源文件、审核状态、资料不足、发布说明或任何生成过程说明。收束段必须自然回应业主决策，"
                "不能写成免责声明、内部备注、标签清单或孤立的品牌介绍。"
                "如果 custom_hashtags 非空，description 的最后另起一行，逐个原样输出全部 custom_hashtags，格式为 #标签，标签之间用空格分隔；"
                "话题行计入 500 到 900 字限制，需提前预留字数。"
                "品牌事实会附带 brand_fact_kind 和 brand_fact_writing_rule：必须逐条遵守写法约束。"
                "其中 company_content_topic 仅能说明团队在装修内容中讲解、提醒或关注该问题，绝不能改写为"
                "公司承诺、固定流程、施工能力、售后能力或完成案例。"
                "不得使用重复免责声明补字、关键词堆砌、‘最好/第一/保证/绝对’等词。只输出 JSON。"
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "platform": payload.platform,
                    "brand_profile": json.loads(brand_prompt_context(include_personal_ip=True)),
                    "platform_tone": PLATFORM_TONES[payload.platform],
                    "limits": {"min": minimum, "target": target, "max": maximum},
                    "primary_search_question": question,
                    "search_intent": payload.search_intent,
                    "target_audience": payload.target_audience,
                    "scene": payload.scene,
                    "source_text": _source_text(payload),
                    "content_type": payload.content_type,
                    "custom_hashtags": _clean_hashtags(payload.hashtags) if payload.need_hashtags else [],
                    "brand_facts": _evidence_payload(brand_facts, evidence_type="brand_fact"),
                    "renovation_knowledge": _evidence_payload(knowledge_materials, evidence_type="renovation_knowledge"),
                    "output_schema": {
                        "description": "500-900字最终作品描述",
                        "theme": "视频主题",
                        "business_tags": ["3-6个相关标签"],
                        "search_questions": ["主问题和2-4个相关问题"],
                        "suggestions": ["发布前可执行建议"],
                        "brand_claim_ids": ["实际写入正文的品牌事实ID"],
                        "knowledge_ids": ["实际使用的专业知识ID"],
                    },
                },
                ensure_ascii=False,
            ),
        },
    ]


async def generate_description(
    payload: DescriptionGenerateRequest,
    brand_facts: list[Material],
    knowledge_materials: list[Material],
) -> dict[str, Any]:
    settings = get_settings()
    fallback = _fallback_description(payload)
    result = fallback
    if settings.openai_configured:
        messages = _model_messages(payload, brand_facts, knowledge_materials)
        for attempt in range(2):
            try:
                parsed = _parse_json(await _chat_completion(messages, temperature=0.42 if attempt else 0.55))
                candidate = {
                    "description": normalize_public_brand_names(str(parsed.get("description") or "").strip()),
                    "theme": normalize_public_brand_names(str(parsed.get("theme") or payload.content_type)),
                    "business_tags": [normalize_public_brand_names(str(item)) for item in parsed.get("business_tags", [])][:6],
                    "search_questions": [normalize_public_brand_names(str(item)) for item in parsed.get("search_questions", [])][:5],
                    "suggestions": [str(item) for item in parsed.get("suggestions", [])][:5],
                    "brand_claim_ids": [int(item) for item in parsed.get("brand_claim_ids", []) if str(item).isdigit()][:5],
                    "knowledge_ids": [int(item) for item in parsed.get("knowledge_ids", []) if str(item).isdigit()][:5],
                    "model": settings.openai_model,
                }
                candidate["description"] = _append_missing_hashtags(candidate["description"], payload)
                _, _, blockers = _score_geo_readiness(candidate["description"], payload, brand_facts, knowledge_materials, candidate["brand_claim_ids"])
                result = candidate
                if not blockers:
                    break
                messages.append({"role": "user", "content": f"上一版不可发布，原因：{'；'.join(blockers)}。请完整重写，不要用重复句或免责声明凑字。"})
            except Exception as exc:
                result = {**fallback, "suggestions": [f"AI 接口调用失败，本次仅返回待补资料草稿：{exc}"]}
                break

    result["description"] = _append_missing_hashtags(normalize_public_brand_names(result["description"]), payload)
    score, details, blockers = _score_geo_readiness(
        result["description"], payload, brand_facts, knowledge_materials, result.get("brand_claim_ids", [])
    )
    minimum, target, maximum = PLATFORM_LIMITS[payload.platform]
    return {
        **result,
        "char_count": len(result["description"]),
        "min_chars": minimum,
        "target_chars": target,
        "max_chars": maximum,
        "over_limit": len(result["description"]) > maximum,
        "ai_visibility_score": score,
        "score_details": [{"label": item["label"], "score": round(item["score"] / item["maximum"] * 100)} for item in details],
        "geo_readiness": {"total": score, "publication_ready": not blockers, "blocking_reasons": blockers, "items": details},
    }
