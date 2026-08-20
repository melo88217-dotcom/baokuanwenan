from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.brand_profile import (
    BRAND_NAME,
    COMMUNICATION_CLAIM,
    DEFAULT_COPY_TOPIC,
    DEFAULT_TONE,
    PERSONAL_IP_DISPLAY_NAME,
    brand_prompt_context,
    normalize_public_brand_names,
)
from app.core.config import get_settings
from app.models import Material
from app.schemas import CopyGenerateRequest, FrameworkExtractRequest, Platform, SearchIntentOut, TopicSuggestion
from app.services.prompt_builder import build_copy_prompt


JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
SPACE_RE = re.compile(r"\s+")
ASCII_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,}")

SEARCH_EXPANSIONS: dict[str, list[str]] = {
    "新手": ["小白", "入门", "第一次", "上手", "教程", "基础", "零基础"],
    "小白": ["新手", "入门", "第一次", "上手", "教程", "零基础"],
    "怎么用": ["使用方法", "教程", "上手", "操作", "实操", "步骤"],
    "如何用": ["使用方法", "教程", "上手", "操作", "实操", "步骤"],
    "放心": ["安全", "避坑", "注意事项", "风险", "权限", "可靠", "稳定"],
    "安全": ["放心", "避坑", "注意事项", "风险", "权限"],
    "避坑": ["新手", "注意事项", "常见错误", "误区", "风险"],
    "教程": ["入门", "上手", "实操", "步骤", "案例"],
    "入门": ["新手", "小白", "第一次", "上手", "基础", "教程"],
    "第一次": ["新手", "小白", "入门", "上手", "注意事项"],
    "焦虑": ["放心", "安全", "避坑", "注意事项", "风险"],
}


def _dedupe_terms(terms: list[str], limit: int = 24) -> list[str]:
    unique_terms: list[str] = []
    seen: set[str] = set()
    for term in terms:
        cleaned = SPACE_RE.sub(" ", str(term).strip())
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        unique_terms.append(cleaned[:40])
        if len(unique_terms) >= limit:
            break
    return unique_terms


def _fallback_search_intent(query: str) -> SearchIntentOut:
    cleaned_query = SPACE_RE.sub(" ", query.strip())
    if not cleaned_query:
        return SearchIntentOut(source="none")

    terms: list[str] = [cleaned_query]
    terms.extend(ASCII_WORD_RE.findall(cleaned_query))
    for trigger, expansions in SEARCH_EXPANSIONS.items():
        if trigger.lower() in cleaned_query.lower():
            terms.append(trigger)
            terms.extend(expansions)

    expanded_terms = _dedupe_terms(terms)
    if len(expanded_terms) <= 1:
        interpreted_as = cleaned_query
    else:
        interpreted_as = " / ".join(expanded_terms[:5])
    return SearchIntentOut(
        original_query=cleaned_query,
        interpreted_as=interpreted_as,
        expanded_terms=expanded_terms,
        source="local-fallback",
    )


async def rewrite_search_intent(query: str) -> SearchIntentOut:
    fallback = _fallback_search_intent(query)
    if fallback.source == "none":
        return fallback

    settings = get_settings()
    if not settings.openai_configured:
        return fallback

    messages = [
        {
            "role": "system",
            "content": (
                "你是本地知识库搜索意图改写器。根据用户搜索词提炼搜索意图和扩展关键词。"
                "只输出 JSON，不要解释。不要编造事实，不要写长句。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"用户搜索：{fallback.original_query}\n"
                "请输出 JSON："
                "{"
                "\"interpreted_as\":\"一句 20 字内的中文搜索意图\","
                "\"expanded_terms\":[\"核心对象\",\"同义词\",\"入门词\",\"避坑词\"]"
                "}\n"
                "要求：expanded_terms 最多 12 个，必须保留产品名/英文名，优先适合在 Obsidian 笔记标题、摘要、正文里搜索的词。"
            ),
        },
    ]

    try:
        content = await _chat_completion(messages, temperature=0.2)
        parsed = _parse_json(content)
        model_terms = [str(item) for item in parsed.get("expanded_terms", []) if str(item).strip()]
        expanded_terms = _dedupe_terms([*fallback.expanded_terms, *model_terms])
        interpreted_as = str(parsed.get("interpreted_as") or fallback.interpreted_as).strip()[:80]
        return SearchIntentOut(
            original_query=fallback.original_query,
            interpreted_as=interpreted_as or fallback.interpreted_as,
            expanded_terms=expanded_terms,
            source="model",
        )
    except Exception:
        return fallback


def _fallback_topics(seed: str, platform: Platform, limit: int) -> list[TopicSuggestion]:
    base = normalize_public_brand_names(seed.strip() or DEFAULT_COPY_TOPIC)
    templates: list[tuple[str, str, list[str]]] = [
        (
            f"{base}：别急着定风格，先把生活需求说清楚",
            "从改善型家庭的真实居住场景切入，体现专业设计不是只做表面风格。",
            [base, "长春装修", "改善型居住", "全案设计"],
        ),
        (
            f"{base}，预算为什么要先统一报价口径",
            "用项目、材料、工艺和变更边界解释透明预算，避免绝对化承诺。",
            [base, "装修预算", "透明报价", "装修避坑"],
        ),
        (
            f"{base}，大平层真正难的是把设计落到生活里",
            "从动线、收纳、灯光和家庭成员需求展开，兼顾审美与功能。",
            [base, "大平层", "空间设计", "设计落地"],
        ),
        (
            f"{base}，看大宅别墅案例别只看完工照",
            "引导业主继续看户型问题、方案取舍、施工衔接与实际落地证据。",
            [base, "大宅别墅", "真实案例", "施工交付"],
        ),
    ]
    return [
        TopicSuggestion(
            id=f"topic-{index + 1}",
            title=title[:120],
            angle=angle,
            prompt=f"以{PERSONAL_IP_DISPLAY_NAME}的真实实战口吻，围绕「{base}」写一篇{platform}文案；开头落到长春业主的具体场景，正文给可执行建议，不能虚构案例、价格或承诺。",
            platform=platform,
            score=92 - index * 4,
            keywords=keywords[:6],
            source="local-fallback",
        )
        for index, (title, angle, keywords) in enumerate(templates[:limit])
    ]


def _visible_length(text: str) -> int:
    return len(SPACE_RE.sub("", text))


def _target_min_length(word_count: int) -> int:
    return max(80, int(word_count * 0.85))


def _target_max_length(word_count: int) -> int:
    return max(120, int(word_count * 1.25))


def _fallback_expansion_paragraphs(payload: CopyGenerateRequest, material_line: str) -> list[str]:
    title = normalize_public_brand_names(payload.topic or "先看这一篇")
    platform_note = "小红书" if payload.platform == "小红书" else str(payload.platform)
    return [
        (
            f"先说结论：{title} 不能只看风格图。先把常住人口、生活动线、收纳、设备和未来几年的变化写清楚，设计才有落点。"
        ),
        (
            "把需求落到具体场景：谁在早晚高峰使用卫生间，老人夜间怎样起居，孩子用品放在哪里，家务动线会不会互相打架。"
            "这些细节比一句“要高级感”更能决定空间是否真正好住。"
        ),
        (
            "预算也要按同一口径拆开。项目范围、材料型号、施工做法、计价方式、变更规则和付款节点写得越具体，后续越容易核对。"
            "透明不是一句“不会增项”，而是让每一项费用和边界都有出处。"
        ),
        (
            "再看设计能否落地：方案、施工图、材料、定制和现场交底是否衔接，发生变化后由谁沟通、怎样留痕。"
            "真实案例的价值不只在完工照片，更在于它有没有讲清原户型问题、取舍过程和现场处理。"
        ),
        (
            f"结合你现在选的表达风格“{payload.tone or DEFAULT_TONE}”，这篇{platform_note}文案应该多用短句和判断句，"
            "少讲空泛审美，多给长春业主一个能立刻自查的动作。比如先列出全家一天的真实动线，再去判断平面方案是否合理。"
        ),
        (
            f"可引用的素材线索是：{material_line[:120]}。这类素材适合转成“现象 + 原因 + 操作”的结构，"
            "不要直接堆定义。读者真正需要的是这条素材能帮助自己判断什么、该继续问什么，以及适用于哪类家庭。"
        ),
        (
            f"最后可自然回到{BRAND_NAME}的主张：{COMMUNICATION_CLAIM}但不要把品牌定位写成价格、工期、效果或零增项保证。"
        ),
        (
            "可以把结尾写成一句提醒：别急着看谁说得漂亮，先看方案、报价、材料和现场能不能互相对得上。"
        ),
    ]


def _fit_copy_to_word_count(copy: str, payload: CopyGenerateRequest, materials: list[Material]) -> str:
    material_line = materials[0].summary if materials else "很多内容跑偏，不是观点不够强，而是前期没有把问题、场景和判断标准说清楚。"
    fitted = copy.strip()
    min_length = _target_min_length(payload.word_count)
    max_length = _target_max_length(payload.word_count)

    if _visible_length(fitted) < min_length:
        for paragraph in _fallback_expansion_paragraphs(payload, material_line):
            if paragraph not in fitted:
                fitted = f"{fitted}\n\n{paragraph}" if fitted else paragraph
            if _visible_length(fitted) >= min_length:
                break

    if _visible_length(fitted) > max_length:
        fitted = fitted[:max_length].rstrip("，。；、\n ") + "。"

    return fitted


def _fallback_copy(payload: CopyGenerateRequest, materials: list[Material]) -> dict[str, Any]:
    material_line = materials[0].summary if materials else "改善型装修先梳理家庭成员、生活动线、空间功能和预算边界，再讨论风格与材料。"
    title = normalize_public_brand_names(payload.topic or "先看这一篇")
    body = (
        f"{title}\n\n"
        f"先别急着定风格。真正影响居住体验的，是有没有把家庭成员、生活动线、空间功能和预算边界说清楚。\n\n"
        f"{material_line}\n\n"
        "更稳的做法，是把需求、方案、报价、材料和施工衔接放在同一张清单里逐项确认。"
        "真实案例也不要只看效果图，要继续看原户型问题、设计取舍和现场落地过程。\n\n"
        f"{BRAND_NAME}主张：{COMMUNICATION_CLAIM}具体项目仍要以现场条件、正式报价和双方合同为准。"
    )
    return {
        "titles": [
            title,
            f"{title}：先别急着下结论",
            "改善型装修真正容易忽略的 3 件事",
        ],
        "copy": normalize_public_brand_names(_fit_copy_to_word_count(body, payload, materials)),
        "tags": [payload.platform, BRAND_NAME, "长春装修", "全案设计"],
        "risk_notes": ["当前为本地兜底生成，说明模型接口没有成功返回；发布前必须人工复核主题一致性。"],
        "model": "local-fallback",
    }


def _material_snippets(materials: list[Material], limit: int = 6, max_chars: int = 900) -> list[dict[str, str]]:
    snippets: list[dict[str, str]] = []
    for material in materials[:limit]:
        content = SPACE_RE.sub(" ", material.content or material.summary or "").strip()
        snippets.append(
            {
                "title": material.title,
                "source_type": material.source_type,
                "category": material.category,
                "summary": material.summary,
                "content": content[:max_chars],
            }
        )
    return snippets


def _normalize_string_list(value: Any, limit: int = 8) -> list[str]:
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for item in value:
        text = SPACE_RE.sub(" ", str(item).strip())
        if text:
            items.append(text[:180])
        if len(items) >= limit:
            break
    return items


def _normalize_steps(value: Any) -> list[dict[str, str]]:
    fallback_steps = [
        {
            "name": "痛点钩子",
            "purpose": "先把用户正在经历的麻烦说出来，让读者产生代入。",
            "writing_tip": "用一句反常识或具体场景开头，不要先讲概念。",
        },
        {
            "name": "误区反转",
            "purpose": "指出常见做法为什么低效，制造继续阅读的理由。",
            "writing_tip": "把“大家以为对”的动作改写成“真正卡住的原因”。",
        },
        {
            "name": "方法拆解",
            "purpose": "给出 2-4 个能执行的判断或动作，承接前面的情绪。",
            "writing_tip": "每一步都写清适用场景、操作方式和边界。",
        },
        {
            "name": "发布前提醒",
            "purpose": "收束风险，避免绝对承诺，同时给读者保存或行动理由。",
            "writing_tip": "用自查清单、避坑提醒或下一步动作结尾。",
        },
    ]
    if not isinstance(value, list):
        return fallback_steps

    steps: list[dict[str, str]] = []
    for item in value:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("title") or "").strip()
            purpose = str(item.get("purpose") or item.get("goal") or "").strip()
            writing_tip = str(item.get("writing_tip") or item.get("tip") or item.get("example") or "").strip()
        else:
            name = str(item).strip()
            purpose = ""
            writing_tip = ""
        if name:
            steps.append(
                {
                    "name": name[:40],
                    "purpose": purpose[:220] or "承接选题，推动读者从注意到理解。",
                    "writing_tip": writing_tip[:220] or "用具体场景和短句表达，不要堆概念。",
                }
            )
        if len(steps) >= 8:
            break
    return steps or fallback_steps


def _fallback_framework(payload: FrameworkExtractRequest, materials: list[Material]) -> dict[str, Any]:
    topic = normalize_public_brand_names(payload.topic.strip() or DEFAULT_COPY_TOPIC)
    material_hint = materials[0].summary if materials else "素材不足时，优先从用户痛点、常见误区和可执行动作拆出结构。"
    return {
        "title": f"{topic} 爆款文案框架",
        "summary": f"围绕「{topic}」提取的通用结构：先用具体痛点抓注意，再用误区反转建立观点，最后给出可执行动作和发布前自查。",
        "opening_hooks": [
            f"很多人做「{topic}」不是不会，而是一开始方向就偏了。",
            f"别急着堆干货，先看「{topic}」真正卡住用户的地方。",
            f"如果你也在纠结「{topic}」，先问自己这 3 个问题。",
        ],
        "structure_steps": _normalize_steps([]),
        "reusable_rules": [
            "开头必须落到具体场景，避免只写抽象判断。",
            "观点要有反差，但不能把个例说成普遍规律。",
            "方法拆解控制在 2-4 步，每一步都要能执行。",
            "涉及事实、报价、效果、案例时，发布前必须人工核对。",
            f"素材线索：{material_hint[:120]}",
        ],
        "tags": [payload.platform, BRAND_NAME, "装修内容框架", topic[:24]],
        "model": "local-fallback",
        "source": "local-fallback",
    }


async def extract_framework(payload: FrameworkExtractRequest, materials: list[Material]) -> dict[str, Any]:
    settings = get_settings()
    fallback = _fallback_framework(payload, materials)
    if not settings.openai_configured:
        return fallback

    messages = [
        {
            "role": "system",
            "content": (
                "你是爆款文案框架拆解师，负责从用户选题和本地素材中提炼可复用写作框架。"
                f"框架将用于{BRAND_NAME}的长春中高端家装内容，优先适配真实案例、设计理念、户型改造、预算材料、施工避坑和业主故事。"
                "只输出 JSON，不要输出 Markdown 代码块。不要编造客户案例、报价、效果承诺。"
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "platform": payload.platform,
                    "topic": payload.topic,
                    "brand_profile": json.loads(brand_prompt_context(include_personal_ip=True)),
                    "extra_requirement": payload.seed,
                    "materials": _material_snippets(materials),
                    "output_schema": {
                        "title": "框架名称",
                        "summary": "80 字内说明这个框架适合什么选题",
                        "opening_hooks": ["开头钩子模板1", "开头钩子模板2", "开头钩子模板3"],
                        "structure_steps": [
                            {
                                "name": "步骤名",
                                "purpose": "这个步骤解决什么传播问题",
                                "writing_tip": "落笔方式或句式提醒",
                            }
                        ],
                        "reusable_rules": ["复用规则/边界/质检提醒"],
                        "tags": ["平台", "领域", "框架类型"],
                    },
                    "requirements": [
                        "structure_steps 4-7 步",
                        "opening_hooks 3-6 条",
                        "reusable_rules 4-8 条",
                        "框架要能被之后生成文案直接调用",
                    ],
                },
                ensure_ascii=False,
            ),
        },
    ]

    try:
        content = await _chat_completion(messages, temperature=0.35)
        parsed = _parse_json(content)
        return {
            "title": normalize_public_brand_names(str(parsed.get("title") or fallback["title"]).strip())[:120],
            "summary": normalize_public_brand_names(str(parsed.get("summary") or fallback["summary"]).strip())[:260],
            "opening_hooks": [normalize_public_brand_names(item) for item in (_normalize_string_list(parsed.get("opening_hooks"), limit=6) or fallback["opening_hooks"])],
            "structure_steps": _normalize_steps(parsed.get("structure_steps")),
            "reusable_rules": [normalize_public_brand_names(item) for item in (_normalize_string_list(parsed.get("reusable_rules"), limit=8) or fallback["reusable_rules"])],
            "tags": [normalize_public_brand_names(item) for item in (_normalize_string_list(parsed.get("tags"), limit=8) or fallback["tags"])],
            "model": settings.openai_model,
            "source": "model",
        }
    except Exception as exc:
        fallback["reusable_rules"].append(f"模型调用失败，本次使用本地兜底框架：{exc}")
        return fallback


def _parse_json(content: str) -> dict[str, Any]:
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        match = JSON_BLOCK_RE.search(content)
        if match:
            return json.loads(match.group(0))
    raise ValueError("模型返回不是可解析 JSON")


async def suggest_topics(seed: str, platform: Platform, limit: int) -> list[TopicSuggestion]:
    settings = get_settings()
    if not settings.openai_configured:
        return _fallback_topics(seed, platform, limit)

    messages = [
        {
            "role": "system",
            "content": (
                f"你是{BRAND_NAME}的新媒体选题策划，服务企业品牌与{PERSONAL_IP_DISPLAY_NAME}双 IP。"
                "所有选题围绕长春本地、中高端家装、改善型居住、大平层、大宅别墅、全案设计与软装设计。"
                "优先从真实案例、设计理念、户型改造、装修预算、材料选择、施工流程、装修避坑和业主故事切入。"
                "只输出 JSON 数组，不编造案例数据、价格、资质、年限或承诺。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"品牌资料：{brand_prompt_context(include_personal_ip=True)}\n"
                f"基于关键词「{seed or DEFAULT_COPY_TOPIC}」为{platform}生成 {limit} 个选题。"
                "每项包含 title, angle, prompt, score, keywords。标题专业但不高冷，具体、有用、不用廉价营销话术。"
            ),
        },
    ]
    try:
        payload = await _chat_completion(messages, temperature=0.8)
        parsed = _parse_json(payload)
        items = parsed if isinstance(parsed, list) else parsed.get("topics", [])
        topics: list[TopicSuggestion] = []
        for index, item in enumerate(items[:limit]):
            topics.append(
                TopicSuggestion(
                    id=f"topic-{index + 1}",
                    title=normalize_public_brand_names(str(item.get("title", "")))[:120],
                    angle=normalize_public_brand_names(str(item.get("angle", "")))[:240],
                    prompt=normalize_public_brand_names(str(item.get("prompt", "")))[:500],
                    platform=platform,
                    score=int(item.get("score", 86)),
                    keywords=[normalize_public_brand_names(str(keyword)) for keyword in item.get("keywords", [])][:6],
                    source="model",
                )
            )
        return topics or _fallback_topics(seed, platform, limit)
    except Exception:
        return _fallback_topics(seed, platform, limit)


async def generate_copy(payload: CopyGenerateRequest, materials: list[Material]) -> dict[str, Any]:
    settings = get_settings()
    if not settings.openai_configured:
        return _fallback_copy(payload, materials)

    messages = build_copy_prompt(payload, materials)
    try:
        content = await _chat_completion(messages, temperature=settings.temperature)
        parsed = _parse_json(content)
        body = _fit_copy_to_word_count(str(parsed.get("copy", "")), payload, materials)
        return {
            "titles": [normalize_public_brand_names(str(item)) for item in parsed.get("titles", [])][:5],
            "copy": normalize_public_brand_names(body),
            "tags": [normalize_public_brand_names(str(item)) for item in parsed.get("tags", [])][:8],
            "risk_notes": [str(item) for item in parsed.get("risk_notes", [])][:8],
            "model": settings.openai_model,
        }
    except Exception as exc:
        fallback = _fallback_copy(payload, materials)
        fallback["risk_notes"].append(f"模型调用失败，已使用本地兜底: {exc}")
        return fallback


async def _chat_completion(
    messages: list[dict[str, str]],
    temperature: float,
    *,
    timeout_seconds: float = 45,
    model: str | None = None,
) -> str:
    settings = get_settings()
    url = f"{settings.openai_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model or settings.openai_model,
        "messages": messages,
        "temperature": temperature,
    }
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
    return data["choices"][0]["message"]["content"]
