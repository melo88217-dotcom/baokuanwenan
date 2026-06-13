from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.core.config import get_settings
from app.models import Material
from app.schemas import CopyGenerateRequest, Platform, SearchIntentOut, TopicSuggestion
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
    base = seed.strip() or "当前选题"
    templates: list[tuple[str, str, list[str]]] = [
        (
            f"{base}：为什么很多人一开始就做错了",
            "用反常识切入，把用户的惯性做法改写成可纠正的问题。",
            [base, "反常识", "避坑"],
        ),
        (
            f"{base} 的 3 个高转化切入点",
            "用清单式表达降低理解成本，适合收藏和转发。",
            [base, "清单", "高转化"],
        ),
        (
            f"把 {base} 写成爆款内容，关键不是堆干货",
            "从用户常见误区切入，突出观点、场景和具体判断。",
            [base, "爆款框架", "观点"],
        ),
        (
            f"关于 {base}，新手最容易忽略的一件事",
            "制造轻微悬念，适合短视频口播和小红书开头。",
            [base, "新手", "细节"],
        ),
    ]
    return [
        TopicSuggestion(
            id=f"topic-{index + 1}",
            title=title[:120],
            angle=angle,
            prompt=f"围绕「{base}」写一篇{platform}文案，开头要有冲突，正文给具体建议。",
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
    title = payload.topic or "先看这一篇"
    platform_note = "小红书" if payload.platform == "小红书" else str(payload.platform)
    return [
        (
            f"先说结论：{title} 不能只写成一句提醒，它要让读者马上意识到自己可能正在犯同一个错误。"
            "好的开头不是吓人，而是把模糊焦虑变成一个可以检查的问题：这个判断为什么重要，错在什么地方，下一步应该怎么做。"
        ),
        (
            "第一步，先把问题落到具体场景。不要只讨论一个抽象概念，而要说清楚它会影响谁、发生在什么时候、会带来什么后果。"
            "场景越清楚，读者越容易判断这件事和自己有没有关系。"
        ),
        (
            "第二步，把观点拆成优先级，而不是平均铺开。先讲最影响判断的原因，再讲容易被忽略的细节，最后给一个能执行的动作。"
            "这样写不是降低信息密度，而是避免读者看完只觉得热闹，却不知道该怎么用。"
        ),
        (
            "第三步，判断一个观点能不能站住，不要只看情绪强不强。你要问它解决了哪个痛点，证据是什么，边界在哪里，"
            "有没有把个例说成普遍规律。如果这些问题回答不清楚，再顺耳的表达也可能只是制造错觉。"
        ),
        (
            f"结合你现在选的表达风格“{payload.tone or '专业、犀利、种草'}”，这篇{platform_note}文案应该多用短句和判断句，"
            "少讲大道理，多给读者一个可以立刻自查的动作。比如：先写下自己最容易被哪类说法带节奏，再反过来核对事实和场景。"
        ),
        (
            f"可引用的素材线索是：{material_line[:120]}。这类素材适合转成“现象 + 原因 + 操作”的结构，"
            "不要直接堆定义。读者真正需要的不是知道一个概念，而是知道这个概念和自己的判断、选择或行动有什么关系。"
        ),
        (
            "最后收束时，不要做绝对承诺。更稳的表达是：发布前把概念、事实、适用场景和不确定性再核对一遍，"
            "让观点先服务判断，再服务传播。这样文案既有态度，也不会越过事实边界。"
        ),
        (
            "可以把结尾写成一句提醒：别急着站队，先看问题有没有被真正解决。"
            "如果一个判断能减少误解、减少跟风、减少无效行动，它就已经在帮读者省时间。"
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
    material_line = materials[0].summary if materials else "很多内容跑偏，不是观点不够强，而是前期没有把问题、场景和判断标准说清楚。"
    title = payload.topic or "先看这一篇"
    body = (
        f"{title}\n\n"
        f"先别急着下结论。真正拉开差距的，往往不是观点喊得多响，而是有没有把问题、场景和判断标准说清楚。\n\n"
        f"{material_line}\n\n"
        "一个更稳的做法是：先确认这个选题面对的是谁，再说明他们为什么容易误判，最后给出一个能马上自查的动作。"
        "这样写不是为了显得更复杂，而是为了让读者看完之后真的能少走一步弯路。\n\n"
        "发布前建议再对照事实、适用场景和不确定性做一次确认，避免把通用建议写成绝对承诺。"
    )
    return {
        "titles": [
            title,
            f"{title}：先别急着下结论",
            "真正容易做错的是这 3 件事",
        ],
        "copy": _fit_copy_to_word_count(body, payload, materials),
        "tags": [payload.platform, "观点拆解", "内容自查"],
        "risk_notes": ["当前为本地兜底生成，说明模型接口没有成功返回；发布前必须人工复核主题一致性。"],
        "model": "local-fallback",
    }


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
            "content": "你是通用领域的新媒体选题策划。根据用户关键词判断内容领域，只输出 JSON 数组。",
        },
        {
            "role": "user",
            "content": (
                f"基于关键词「{seed or '当前选题'}」为{platform}生成 {limit} 个爆款选题。"
                "每项包含 title, angle, prompt, score, keywords。不要编造具体客户案例。"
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
                    title=str(item.get("title", ""))[:120],
                    angle=str(item.get("angle", ""))[:240],
                    prompt=str(item.get("prompt", ""))[:500],
                    platform=platform,
                    score=int(item.get("score", 86)),
                    keywords=[str(keyword) for keyword in item.get("keywords", [])][:6],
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
            "titles": [str(item) for item in parsed.get("titles", [])][:5],
            "copy": body,
            "tags": [str(item) for item in parsed.get("tags", [])][:8],
            "risk_notes": [str(item) for item in parsed.get("risk_notes", [])][:8],
            "model": settings.openai_model,
        }
    except Exception as exc:
        fallback = _fallback_copy(payload, materials)
        fallback["risk_notes"].append(f"模型调用失败，已使用本地兜底: {exc}")
        return fallback


async def _chat_completion(messages: list[dict[str, str]], temperature: float) -> str:
    settings = get_settings()
    url = f"{settings.openai_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.openai_model,
        "messages": messages,
        "temperature": temperature,
    }
    async with httpx.AsyncClient(timeout=45) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
    return data["choices"][0]["message"]["content"]
