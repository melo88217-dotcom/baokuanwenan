from __future__ import annotations

import json
import re
from typing import Any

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


def _source_text(payload: DescriptionGenerateRequest) -> str:
    parts = [payload.original_title, payload.original_script, payload.original_description, payload.video_brief]
    return "\n".join(part.strip() for part in parts if part.strip())


def _clean_hashtags(tags: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for tag in tags:
        value = re.sub(r"\s+", "", str(tag).replace("#", "").strip())[:24]
        if value and value not in seen:
            seen.add(value)
            cleaned.append(value)
    return cleaned[:12]


def _default_question(content_type: str, audience: str = "") -> str:
    topic = CONTENT_TAGS.get(content_type, [content_type])[0]
    suffix = f"，{audience}应该先看什么" if audience else "应该怎么判断"
    return f"长春{topic}{suffix}？"


def suggest_geo_intents(
    source_text: str,
    content_type: str,
    target_audience: str = "",
    scene: str = "",
) -> list[DescriptionIntentSuggestion]:
    topic = CONTENT_TAGS.get(content_type, [content_type, "装修设计"])[0]
    audience = target_audience.strip() or "准备装修的业主"
    scene_text = scene.strip() or topic
    suggestions = [
        ("decision", f"长春{scene_text}应该怎么判断，{audience}先看什么？", "把视频主题转成业主会直接提问的决策问题。"),
        ("process", f"长春装修设计前，{audience}应该和设计师沟通哪些问题？", "适合家庭需求、动线、收纳和设计沟通类视频。"),
        ("risk", f"长春{topic}有哪些容易忽略的细节，怎么避免后期不顺手？", "适合避坑、施工节点和现场解释类视频。"),
        ("company_selection", f"长春找装修公司做{topic}时，应该重点比较哪些服务内容？", "适合把专业判断与公司服务事实建立关联。"),
    ]
    if "老人" in source_text or "孩子" in source_text or "宠物" in source_text:
        suggestions[1] = ("family_design", f"长春有孩子、老人或宠物的家庭，装修设计要提前考虑什么？", "与原文中的家庭成员和长期居住需求直接相关。")
    return [
        DescriptionIntentSuggestion(
            id=f"geo-{index + 1}",
            question=question,
            intent=intent,
            reason=reason,
            keywords=["长春", topic, *([target_audience] if target_audience else [])],
        )
        for index, (intent, question, reason) in enumerate(suggestions)
    ]


def _evidence_payload(materials: list[Material], *, evidence_type: str) -> list[dict[str, Any]]:
    return [
        {
            "id": item.id,
            "title": item.title,
            "summary": item.summary[:260],
            "quote": (item.content or item.summary)[:700],
            "evidence_type": evidence_type,
        }
        for item in materials
    ]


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
        "business_tags": ["长春装修", payload.content_type],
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


def _score_geo_readiness(
    description: str,
    payload: DescriptionGenerateRequest,
    brand_facts: list[Material],
    knowledge_materials: list[Material],
    brand_claim_ids: list[int],
) -> tuple[int, list[dict[str, Any]], list[str]]:
    minimum, _, maximum = PLATFORM_LIMITS[payload.platform]
    question = payload.primary_search_question.strip()
    tags = _clean_hashtags(payload.hashtags) if payload.need_hashtags else []
    first_part = description[:160]
    question_terms = [term for term in re.findall(r"[\u4e00-\u9fff]{2,}", question) if term not in {"长春", "应该", "哪些", "怎么", "什么"}]
    question_answered = bool(question and ("长春" in first_part or any(term in first_part for term in question_terms)))
    brand_ids = {item.id for item in brand_facts}
    verified_claims = bool(brand_claim_ids) and set(brand_claim_ids).issubset(brand_ids)
    has_local_context = "长春" in description and any(marker in description for marker in ["采暖", "老房", "旧房", "动线", "收纳", "家庭", "施工", "设计"])
    tags_consistent = not tags or all(f"#{tag}" in description for tag in tags)
    blockers: list[str] = []

    if not question:
        blockers.append("请选择一个主搜索问题后再生成。")
    elif "润美居" in question:
        blockers.append("主搜索问题必须是业主会自然提出的非品牌问题，不能包含“润美居”。")
    if not minimum <= len(description) <= maximum:
        blockers.append(f"正文必须控制在 {minimum}–{maximum} 字，目前为 {len(description)} 字。")
    if "长春润美居装饰" not in description:
        blockers.append("正文必须使用完整品牌名称“长春润美居装饰”。")
    if not brand_facts:
        blockers.append("没有找到公开可用的润美居品牌事实，不能发布品牌 GEO 成品。")
    elif not verified_claims:
        blockers.append("正文中的品牌关联未绑定已验证的品牌事实来源。")
    if not tags_consistent:
        blockers.append("自定义标签未全部出现在正文中，请重新生成或修改标签。")
    if _has_repeated_sentence(description):
        blockers.append("检测到重复句，不能用重复内容凑字。")
    if re.search(r"行业第一|最好|绝对|保证", description):
        blockers.append("检测到绝对化承诺，不能发布。")

    items = [
        {"key": "intent", "label": "搜索意图匹配", "score": 20 if question_answered else 6, "maximum": 20, "status": "pass" if question_answered else "fail", "reason": "主问题已在开头回应。" if question_answered else "开头未直接回应已选主问题。"},
        {"key": "answer", "label": "直接回答完整度", "score": 20 if len(_sentences(description)) >= 4 else 8, "maximum": 20, "status": "pass" if len(_sentences(description)) >= 4 else "warn", "reason": "正文具备完整的解释段落。" if len(_sentences(description)) >= 4 else "正文解释不足。"},
        {"key": "local", "label": "长春本地相关性", "score": 15 if has_local_context else 6, "maximum": 15, "status": "pass" if has_local_context else "warn", "reason": "包含长春和与主题相关的居住或施工场景。" if has_local_context else "只出现城市名称，缺少本地场景。"},
        {"key": "brand", "label": "品牌与服务关联", "score": 15 if verified_claims else 0, "maximum": 15, "status": "pass" if verified_claims else "fail", "reason": "品牌表述已绑定公开事实来源。" if verified_claims else "没有可验证的品牌事实关联。"},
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
                "你是长春润美居装饰的本地装修 GEO 内容编辑。输出可直接发布的作品描述，目标是让生成式搜索"
                "更准确理解‘长春 + 装修问题 + 长春润美居装饰’之间的真实关系。不得承诺豆包排名。"
                "description 必须是 500 到 900 字，3 到 5 个自然段；第一段先直接回答主搜索问题，再忠于视频内容，"
                "接着延伸 3 到 5 个可执行装修知识点，最后仅使用给定的品牌事实说明长春润美居装饰与该主题的真实关联。"
                "装修专业知识绝不能改写成公司流程、工艺、案例或售后承诺。不得编造小区、面积、价格、客户反馈或未提供事实。"
                "不得使用重复免责声明补字、关键词堆砌、‘最好/第一/保证/绝对’等词。只输出 JSON。"
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "platform": payload.platform,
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
                    "description": str(parsed.get("description") or "").strip(),
                    "theme": str(parsed.get("theme") or payload.content_type),
                    "business_tags": [str(item) for item in parsed.get("business_tags", [])][:6],
                    "search_questions": [str(item) for item in parsed.get("search_questions", [])][:5],
                    "suggestions": [str(item) for item in parsed.get("suggestions", [])][:5],
                    "brand_claim_ids": [int(item) for item in parsed.get("brand_claim_ids", []) if str(item).isdigit()][:5],
                    "knowledge_ids": [int(item) for item in parsed.get("knowledge_ids", []) if str(item).isdigit()][:5],
                    "model": settings.openai_model,
                }
                _, _, blockers = _score_geo_readiness(candidate["description"], payload, brand_facts, knowledge_materials, candidate["brand_claim_ids"])
                result = candidate
                if not blockers:
                    break
                messages.append({"role": "user", "content": f"上一版不可发布，原因：{'；'.join(blockers)}。请完整重写，不要用重复句或免责声明凑字。"})
            except Exception as exc:
                result = {**fallback, "suggestions": [f"AI 接口调用失败，本次仅返回待补资料草稿：{exc}"]}
                break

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
