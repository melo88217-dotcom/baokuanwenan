from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from app.brand_profile import (
    BRAND_NAME,
    CORE_SERVICES,
    PERSONAL_IP_DISPLAY_NAME,
    brand_prompt_context,
    normalize_public_brand_names,
)
from app.core.config import get_settings
from app.models import Material
from app.schemas import GeoArticleGenerateRequest
from app.services.case_story_service import build_case_story_dossiers
from app.services.geo_article_planning_service import build_editorial_plan
from app.services.llm_service import _chat_completion


REQUIRED_HEADINGS = (
    "常见问题",
)

KNOWLEDGE_EDITORIAL_NOISE = (
    "索引",
    "关联清单",
    "只允许用于",
    "不得反向推断",
    "生成器",
    "来源回链",
    "可回答的问题",
    "可公开性",
    "来源文件",
)

LOW_VALUE_FACT_MARKERS = (
    "被称为",
    "老板娘",
    "装修公司老板",
    "人物自述",
    "讲述者自述",
    "发言者自称",
    "来源归档",
    "目录信息",
    "文件归档",
    "在长春做设计",
    "从事设计相关工作",
    "从事室内设计",
    "从事装修工作",
    "做一家负责的装修公司",
    "说话人以设计或装修实施方口吻",
    "公司内部人员的口吻",
    "将“润美居”称为“咱家”",
)

CASE_DETAIL_TERMS = (
    "地热",
    "分水器",
    "循环泵",
    "热水器",
    "烟道",
    "下水",
    "横管",
    "混凝土",
    "厨房",
    "卫生间",
    "主卫",
    "餐边柜",
    "橱柜",
    "电器点位",
    "水电",
    "施工图",
    "工长",
    "项目经理",
    "瓦工",
    "木工",
    "墙面",
    "腻子",
    "浴缸",
    "吊顶",
    "收口",
    "门洞",
    "结构梁",
    "现场",
    "拆除",
    "复尺",
    "交底",
    "验收",
    "整改",
)

COMPANY_SELECTION_KNOWLEDGE_TERMS = (
    "报价",
    "合同",
    "增项",
    "付款",
    "工地",
    "施工",
    "验收",
    "交底",
    "变更",
    "售后",
    "保修",
    "主体",
    "负责人",
    "项目经理",
    "工长",
    "图纸",
    "专业",
    "配合",
    "现场",
    "采暖",
    "旧房",
)

FACT_CATEGORY_RULES = (
    ("主体信息", ("工商主体", "营业执照", "统一社会信用代码", "签约主体", "合同主体")),
    ("团队经验", ("设计师", "设计团队", "专业全案团队", "合作已有", "从事高端", "从事装修")),
    ("服务范围", ("全案装修", "全案设计", "全屋定制", "施工落地", "毛坯房", "精装房", "旧房", "大宅", "服务范围", "业务范围")),
    ("设计施工衔接", ("施工图", "图纸", "交底", "水电", "定制", "工长", "点位", "全流程")),
    ("工地与验收", ("验收", "监理", "工艺", "施工节点", "整改", "施工检查", "施工队", "规范标准", "售后", "质保", "保修")),
    ("线下核验", ("展厅", "平方米", "平米")),
    ("本地项目", ("楼盘", "项目", "案例")),
)


@dataclass(frozen=True)
class WebResearch:
    sources: list[dict[str, str]]
    selection_points: list[dict[str, str]]
    local_points: list[str]
    used: bool


@dataclass(frozen=True)
class EditorialComposition:
    title: str
    article: str
    faqs: list[dict[str, str]]
    used_evidence_keys: list[str]
    used: bool
    diagnostics: tuple[str, ...] = ()


def _compact(value: str, limit: int = 260) -> str:
    text = re.sub(r"\s+", " ", value or "").strip()
    return text[:limit].rstrip("，。；;、 ")


def _safe_url(value: object) -> str:
    url = str(value or "").strip()
    parsed = urlparse(url)
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else ""


def _source_kind(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if host.endswith("gov.cn") or ".gov.cn" in host:
        return "official"
    if "std." in host or "standard" in host or "cnis" in host:
        return "standard"
    return "web"


def _walk_source_candidates(value: Any, found: list[dict[str, str]]) -> None:
    if isinstance(value, dict):
        url = _safe_url(value.get("url") or value.get("uri") or value.get("link"))
        if url:
            title = _compact(str(value.get("title") or value.get("name") or url), 120)
            found.append({"title": title or url, "url": url, "source_type": _source_kind(url), "note": ""})
        for child in value.values():
            _walk_source_candidates(child, found)
    elif isinstance(value, list):
        for child in value:
            _walk_source_candidates(child, found)


def _dedupe_sources(items: list[dict[str, str]], limit: int = 8) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        url = _safe_url(item.get("url"))
        if not url or url in seen:
            continue
        seen.add(url)
        result.append(
            {
                "title": _compact(item.get("title", "") or url, 120),
                "url": url,
                "source_type": item.get("source_type") or _source_kind(url),
                "note": _compact(item.get("note", ""), 140),
            }
        )
        if len(result) >= limit:
            break
    return result


def _parse_json_object(value: str) -> dict[str, Any]:
    text = (value or "").strip()
    if "```" in text:
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}
    return parsed if isinstance(parsed, dict) else {}


def _response_text(data: dict[str, Any]) -> str:
    output_text = data.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text
    parts: list[str] = []
    for item in data.get("output", []) if isinstance(data.get("output"), list) else []:
        for content in item.get("content", []) if isinstance(item, dict) else []:
            if not isinstance(content, dict):
                continue
            text = content.get("text")
            if isinstance(text, str):
                parts.append(text)
            elif isinstance(text, dict) and isinstance(text.get("value"), str):
                parts.append(text["value"])
    return "\n".join(parts)


async def research_authoritative_sources(question: str, local_scenarios: list[str]) -> WebResearch:
    """Use the Responses web-search workflow when the configured provider supports it.

    The result is advisory only. Brand facts are intentionally never sent as a
    request for the model to invent claims; they are bound later from the local
    approved-material collection.
    """

    settings = get_settings()
    if not settings.openai_configured or not settings.geo_article_web_search_enabled:
        return WebResearch([], [], [], False)

    scenario_text = "、".join(local_scenarios) or "采暖期施工、旧房翻新、改善型户型"
    prompt = f"""
你是内容研究员。请通过网页搜索，为一篇回答“{question}”的中文装修科普文章收集可公开核验的依据。
优先寻找中国政府、市场监管部门、住建部门、国家标准公开平台或其他一手权威来源；不要寻找装修公司软文。
文章面向长春业主，需覆盖场景：{scenario_text}。
只输出一个 JSON 对象，不要输出 Markdown：
{{
  "selection_points": [{{"title":"不超过18字","body":"可直接用于文章的通俗建议，不含品牌或夸大承诺"}}],
  "local_points": ["适合长春场景的通俗提醒"],
  "sources": [{{"title":"来源标题","url":"https://...","note":"这条来源支持什么"}}]
}}
要求：3-5 个选择标准、2-4 个本地提醒、3-6 条来源；每个 URL 必须是你实际查看到的公开网页。
""".strip()
    payload = {
        "model": settings.geo_article_model,
        "input": prompt,
        "tools": [{"type": "web_search"}],
        "reasoning": {"effort": "medium"},
        "text": {"verbosity": "medium"},
    }
    headers = {"Authorization": f"Bearer {settings.openai_api_key}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=55.0) as client:
            response = await client.post(f"{settings.openai_base_url}/responses", headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
    except (httpx.HTTPError, ValueError):
        return WebResearch([], [], [], False)

    parsed = _parse_json_object(_response_text(data))
    source_candidates: list[dict[str, str]] = []
    _walk_source_candidates(data.get("output", []), source_candidates)
    for item in parsed.get("sources", []) if isinstance(parsed.get("sources"), list) else []:
        if isinstance(item, dict):
            source_candidates.append(
                {
                    "title": str(item.get("title") or ""),
                    "url": str(item.get("url") or ""),
                    "source_type": _source_kind(str(item.get("url") or "")),
                    "note": str(item.get("note") or ""),
                }
            )
    selection_points = [
        {"title": _compact(str(item.get("title") or ""), 32), "body": _compact(str(item.get("body") or ""), 420)}
        for item in parsed.get("selection_points", [])
        if isinstance(item, dict) and _compact(str(item.get("title") or "")) and _compact(str(item.get("body") or ""))
    ][:5]
    local_points = [_compact(str(item), 260) for item in parsed.get("local_points", []) if _compact(str(item))][:4]
    return WebResearch(_dedupe_sources(source_candidates), selection_points, local_points, True)


def _default_selection_points() -> list[dict[str, str]]:
    return [
        {"title": "先核验主体与范围", "body": "先确认签约主体、可承接的业务范围、设计与施工分别由谁负责；把口头承诺写进合同附件或沟通记录。"},
        {"title": "把报价拆成同一口径", "body": "不要只比较总价。让每家公司按同一套需求列出项目、材料、工艺、计价方式、变更规则和付款节点，再比较差异。"},
        {"title": "看现场与节点管理", "body": "重点问清现场负责人、图纸交底、隐蔽工程、阶段验收和问题闭环怎样执行；能看真实工地或同类项目更容易核对。"},
        {"title": "把交付和售后说清", "body": "验收标准、资料交接、保修范围与售后响应应以合同约定为准。没有写清的内容，不应当被当作确定承诺。"},
    ]


def _default_local_points(scenarios: list[str]) -> list[str]:
    selected = "、".join(scenarios) or "采暖期施工、旧房翻新、改善型户型"
    return [
        f"长春业主做决策时，除了通用标准，还要把 {selected} 放进方案、工期和验收的沟通清单。",
        "采暖期要提前确认施工安排、成品保护和通风条件；不要只听一句“能做”，而要问到具体节点怎么安排。",
        "旧房翻新先做现场勘查：原有水电、墙地面、门窗、管线和可拆改条件，要以现场结果与物业要求为准。",
        "改善型或大户型要把动线、收纳、家庭成员和设备需求先写清，避免设计、定制和施工分别推进后再反复改动。",
    ]


def _material_metadata(material: Material) -> dict[str, Any]:
    try:
        value = json.loads(material.metadata_json or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _fact_claim_from_material(material: Material) -> str:
    """Use only the card's explicitly approved public wording.

    `summary` and `content` can contain review notes, transcript excerpts, and
    risks. They must never be used as a public GEO claim.
    """
    claim = normalize_public_brand_names(_compact(str(_material_metadata(material).get("allowed_claim") or ""), 280))
    return claim or f"可公开核验的公司资料：{material.title}。"


def _case_claim_from_material(material: Material) -> str:
    """Build a case summary from the public case-card fields only."""
    metadata = _material_metadata(material)
    reference = _compact(str(metadata.get("project_reference") or material.title), 120)
    original_problem = _compact(str(metadata.get("original_problem") or ""), 190)
    implemented_solution = _compact(str(metadata.get("implemented_solution") or ""), 220)
    source_excerpt = _compact(str(metadata.get("source_excerpt") or ""), 160)
    parts = [reference]
    if original_problem:
        parts.append(f"公开资料说明的需求：{original_problem}")
    if implemented_solution:
        parts.append(f"公开资料展示的落地内容：{implemented_solution}")
    elif source_excerpt:
        parts.append(source_excerpt)
    return normalize_public_brand_names("；".join(parts) + "。")


def _fact_category(material: Material) -> str:
    text = f"{material.title} {_fact_claim_from_material(material)}"
    for label, keywords in FACT_CATEGORY_RULES:
        if any(keyword in text for keyword in keywords):
            return label
    return "公开资料"


def _fact_quality_score(material: Material) -> int:
    text = f"{material.title} {_fact_claim_from_material(material)}"
    score = 1 if len(_fact_claim_from_material(material)) >= 24 else 0
    strong_markers = (
        "工商主体",
        "全案装修",
        "毛坯房",
        "精装房",
        "旧房",
        "设计施工",
        "设计与施工",
        "全案设计",
        "全屋定制",
        "施工落地",
        "完整生产体系",
        "全流程",
        "施工图",
        "图纸交底",
        "三方验收",
        "施工节点",
        "检查和提出整改",
        "施工检查",
        "施工队",
        "合作已有",
        "规范标准",
        "售后",
        "质保",
        "展厅",
        "平方米",
        "落地案例",
        "设计师",
        "专业全案团队",
        "高端大宅",
    )
    score += sum(2 for marker in strong_markers if marker in text)
    if re.search(r"\d", text):
        score += 1
    if "自称" in text or "声称" in text or "自述" in text:
        score -= 1
    if any(marker in text for marker in ("大部分", "全部楼盘", "最好", "第一")):
        score -= 2
    if any(marker in text for marker in LOW_VALUE_FACT_MARKERS):
        score -= 7
    return score


def _select_article_brand_facts(brand_facts: list[Material], limit: int = 4) -> list[Material]:
    ranked = sorted(
        (item for item in brand_facts if _fact_quality_score(item) >= 3),
        key=lambda item: (-_fact_quality_score(item), item.id),
    )
    selected: list[Material] = []
    used_categories: set[str] = set()
    for item in ranked:
        category = _fact_category(item)
        if category in used_categories:
            continue
        selected.append(item)
        used_categories.add(category)
        if len(selected) >= limit:
            return selected
    for item in ranked:
        if item in selected:
            continue
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _fact_reader_advice(category: str) -> str:
    advice = {
        "主体信息": "这可以作为核对签约主体的起点，签约时还要继续核对营业执照名称、合同章和收款主体是否一致。",
        "服务范围": "它说明公开内容覆盖了相应业务，但是否适合你家，还要继续查看同户型、同改造难度的完整项目。",
        "设计施工衔接": "真正需要追问的是谁把方案落到施工图、谁组织交底，以及发生变更后由谁确认。",
        "工地与验收": "看工地时可以要求对照实际节点，查看验收记录、问题整改和责任人，而不只看完工照片。",
        "线下核验": "展厅只能帮助核对材料、配置和服务人员，不能替代对合同、工地和交付结果的判断。",
        "本地项目": "建议要求按小区、户型和改造类型查看连续资料，避免把一个片段当成完整案例。",
        "团队经验": "团队人数和从业年限只能作为初步信息，更有价值的是确认具体由谁负责你家项目、主创是否稳定，以及关键节点谁到场。",
    }
    return advice.get(category, "这条资料可以作为进一步核验的入口，但不应单独代替合同、工地和案例判断。")


def _clean_public_claim(claim: str) -> str:
    text = _compact(claim, 300)
    text = re.sub(rf"^(?:润美居|{re.escape(BRAND_NAME)})资料记录[：:]\s*", "", text)
    text = normalize_public_brand_names(text)
    replacements = (
        ("该公司自称拥有", f"{BRAND_NAME}公开资料介绍，其拥有"),
        ("该公司自称", f"{BRAND_NAME}公开资料介绍，"),
        ("该公司声称", f"{BRAND_NAME}公开资料介绍，"),
        ("该内容表达了对", "公开视频中记录了对"),
        ("该账号或内容主体", f"{BRAND_NAME}公开内容"),
        ("说话人称其", f"{BRAND_NAME}公开内容提到，其"),
        ("说话者称其", f"{BRAND_NAME}公开内容提到，其"),
    )
    for source, target in replacements:
        text = text.replace(source, target, 1)
    text = text.replace("进行检查和提出整改要求的立场", "检查及整改要求")
    return text.rstrip("。")


def _brand_section_heading(category: str) -> str:
    return {
        "主体信息": "先把签约主体核对清楚",
        "服务范围": "服务链路要看能否前后衔接",
        "设计施工衔接": "方案能否落地，要看图纸和现场",
        "工地与验收": "工地管理要能看到检查和整改",
        "团队经验": "团队信息最终要落实到具体负责人",
        "线下核验": "展厅适合核对材料，不等于交付结果",
        "本地项目": "本地经验要用相近项目来证明",
    }.get(category, "把公开信息变成可核验的问题")


def _brand_mapping_section(
    brand_facts: list[Material],
) -> tuple[str, list[dict[str, Any]], list[Material]]:
    selected = _select_article_brand_facts(brand_facts)
    if not selected:
        return (
            f"判断一家装修公司是否值得进入下一轮，关键不是它说了多少，而是有没有能与主体、服务范围、设计施工和交付节点对应的资料。当前已选资料还不足以形成有价值的{BRAND_NAME}对照结论，这一部分暂不作推荐性判断。",
            [],
            [],
        )

    lines = [
        f"把{BRAND_NAME}现有的公开资料放回前面的核验框架里，真正有参考价值的不是人物身份介绍，而是下面这些能够继续追问和现场核对的信息："
    ]
    bindings: list[dict[str, Any]] = []
    grouped: dict[str, list[str]] = {}
    for item in selected:
        claim = _fact_claim_from_material(item)
        category = _fact_category(item)
        grouped.setdefault(category, []).append(_clean_public_claim(claim))
        bindings.append({"material_id": item.id, "title": item.title, "claim": claim, "evidence_type": "brand_fact"})
    for category, claims in grouped.items():
        natural_claims = "；".join(claims) + "。"
        lines.extend(
            [
                f"### {_brand_section_heading(category)}",
                f"{natural_claims}{_fact_reader_advice(category)}",
            ]
        )
    lines.append(
        "这些信息能帮助业主决定下一步该看什么、问什么，但最终是否适合，仍取决于与你家需求接近的方案、报价、工地记录和合同约定能否互相对得上。"
    )
    return "\n\n".join(lines), bindings, selected


def _source_video_title(material: Material) -> str:
    source_file = str(_material_metadata(material).get("source_file") or "").replace("\\", "/")
    filename = source_file.rsplit("/", 1)[-1]
    return re.sub(r"\.[^.]+$", "", filename).strip()


def _source_file(material: Material) -> str:
    return str(_material_metadata(material).get("source_file") or "").replace("\\", "/").strip()


def _source_transcript(material: Material) -> str:
    content = material.content or ""
    match = re.search(r"(?ms)^## Transcript\s*(.*?)(?=^##\s|\Z)", content)
    transcript = match.group(1) if match else ""
    if not transcript:
        transcript = material.summary or ""
    return _compact(transcript, 4600)


def _case_source_map(source_materials: list[Material]) -> dict[str, Material]:
    selected: dict[str, Material] = {}
    for material in source_materials:
        source_file = _source_file(material)
        if not source_file:
            continue
        current = selected.get(source_file)
        if current is None or len(_source_transcript(material)) > len(_source_transcript(current)):
            selected[source_file] = material
    return selected


def _case_story_score(material: Material, source_map: dict[str, Material]) -> int:
    source = source_map.get(_source_file(material))
    if source is None:
        return 0
    transcript = _source_transcript(source)
    if len(transcript) < 300:
        return 0
    detail_hits = sum(1 for term in CASE_DETAIL_TERMS if term in transcript)
    action_hits = len(re.findall(r"发现|拆除|改造|调整|确认|沟通|交底|复尺|处理|安装|验收|整改", transcript))
    return min(6, len(transcript) // 600) + min(5, detail_hits // 3) + min(3, action_hits // 3)


def _has_specific_project_reference(material: Material) -> bool:
    text = f"{material.title} {_source_video_title(material)}"
    return bool(
        re.search(r"\d+\s*(?:㎡|平|平方米)", text)
        or any(marker in text for marker in ("万科", "中海", "龙湖", "伟峰", "保利", "华润", "南湖", "绿地"))
    )


def _case_quality_score(material: Material, source_map: dict[str, Material] | None = None) -> int:
    metadata = _material_metadata(material)
    reference = _compact(str(metadata.get("project_reference") or material.title), 160)
    text = f"{material.title} {reference}"
    if any(marker in text for marker in ("目录", "归档", "文件路径", "来源文件")):
        return -10
    score = 0
    if _compact(str(metadata.get("original_problem") or "")):
        score += 3
    if _compact(str(metadata.get("implemented_solution") or "")):
        score += 4
    if _compact(str(metadata.get("source_excerpt") or "")):
        score += 2
    if re.search(r"\d+\s*(?:㎡|平|平方米)", text):
        score += 2
    if _has_specific_project_reference(material):
        score += 3
    elif any(marker in text for marker in ("项目", "住宅")):
        score += 2
    if any(marker in text for marker in ("精装改造", "旧房改造", "旧房翻新", "毛坯房")):
        score += 1
    if any(marker in f"{text} {_compact(str(metadata.get('source_excerpt') or ''))}" for marker in ("开工仪式", "客户介绍", "最大认可", "满屋贴金箔")):
        score -= 4
    if source_map:
        score += _case_story_score(material, source_map)
    return score


def _select_article_cases(
    cases: list[Material],
    source_materials: list[Material] | None = None,
    limit: int = 2,
) -> list[Material]:
    source_materials = source_materials or []
    source_map = _case_source_map(source_materials)
    dossiers = build_case_story_dossiers(cases, source_materials)
    material_by_id = {int(item.id or 0): item for item in cases}
    selected: list[Material] = []
    for dossier in dossiers:
        if not dossier.is_article_ready:
            continue
        candidates = [
            material_by_id[material_id]
            for material_id in dossier.evidence_material_ids
            if material_id in material_by_id
        ]
        if not candidates:
            continue
        representative = max(
            candidates,
            key=lambda item: (_case_quality_score(item, source_map), -(int(item.id or 0))),
        )
        selected.append(representative)
        if len(selected) >= limit:
            break
    return selected


def _case_takeaway(material: Material) -> str:
    text = f"{material.title} {_case_claim_from_material(material)}"
    if any(marker in text for marker in ("工长", "定制", "地热", "施工图", "水电")):
        return "对业主来说，这类资料的价值在于能继续核对多工种是否在开工前完成点位确认，以及确认结果有没有真正落到图纸和变更记录中。"
    if any(marker in text for marker in ("旧房", "翻新", "拆改")):
        return "旧房项目更值得追问勘查结果、保留与拆除边界、隐蔽问题处理以及新增费用如何确认。"
    return "判断案例是否有参考价值，还要继续核对户型、原始问题、预算范围、施工过程和完工结果是否完整。"


def _case_public_heading(material: Material) -> str:
    video_title = _source_video_title(material)
    reference = _compact(str(_material_metadata(material).get("project_reference") or material.title), 80)
    if video_title and _has_specific_project_reference(material):
        return _compact(video_title, 46)
    return normalize_public_brand_names(_compact(re.sub(r"^润美居资料记录[：:]\s*", "", reference), 46))


def _case_public_body(material: Material) -> str:
    metadata = _material_metadata(material)
    reference = _clean_public_claim(str(metadata.get("project_reference") or material.title))
    heading = _case_public_heading(material)
    return f"在“{heading}”的公开内容里，{reference}。{_case_takeaway(material)}"


def _cases_section(
    cases: list[Material],
    source_materials: list[Material] | None = None,
) -> tuple[str, list[dict[str, Any]], list[Material]]:
    selected = _select_article_cases(cases, source_materials)
    if not selected:
        return "目前已选资料里还没有信息完整到足以写成公开案例的项目。合格案例至少应能说明项目背景、原始问题、实际方案或施工动作，而不是只有一句口头表态或文件归档信息。", [], []

    lines = [
        "看案例时，不必追求数量多，先看它能不能把项目、问题和现场动作说清楚。现有资料中，下面这些内容比泛泛的“做过很多案例”更值得核对。"
    ]
    dossiers = build_case_story_dossiers(cases, source_materials or [])
    dossier_by_material_id = {
        material_id: dossier
        for dossier in dossiers
        for material_id in dossier.evidence_material_ids
    }
    bindings: list[dict[str, Any]] = []
    for item in selected:
        claim = _case_claim_from_material(item)
        lines.extend([f"### {_case_public_heading(item)}", _case_public_body(item)])
        dossier = dossier_by_material_id.get(int(item.id or 0))
        source_file = dossier.source_files[0] if dossier and dossier.source_files else _source_file(item)
        supporting_ids = (
            [material_id for material_id in dossier.evidence_material_ids if material_id != item.id]
            if dossier
            else []
        )
        bindings.append(
            {
                "material_id": item.id,
                "title": item.title,
                "claim": claim,
                "evidence_type": "case",
                "supporting_material_ids": supporting_ids,
                "source_file": source_file,
            }
        )
    return "\n\n".join(lines), bindings, selected


def _sources_markdown(sources: list[dict[str, str]]) -> str:
    return "\n".join(
        f"- [{item['title']}]({item['url']})：{item['note'] or '用于补充通用选择标准。'}"
        for item in sources
    )


def _knowledge_notes(
    materials: list[Material],
    limit: int = 2,
    *,
    question: str = "",
) -> list[dict[str, str]]:
    notes: list[tuple[int, dict[str, str]]] = []
    seen: set[str] = set()
    selection_question = "公司" in question and any(term in question for term in ("选", "选择", "比较", "判断"))
    for material in materials:
        title = _compact(material.title, 28)
        metadata = _material_metadata(material)
        body = _compact(
            str(metadata.get("allowed_claim") or material.summary or ""),
            220,
        )
        combined = f"{title} {body}"
        if (
            not title
            or not body
            or body in seen
            or any(marker in combined for marker in KNOWLEDGE_EDITORIAL_NOISE)
            or combined.count("|") >= 2
        ):
            continue
        relevance = sum(1 for term in COMPANY_SELECTION_KNOWLEDGE_TERMS if term in body)
        if selection_question and relevance < 2:
            continue
        seen.add(body)
        notes.append((relevance, {"title": title, "body": body}))
    notes.sort(key=lambda item: item[0], reverse=True)
    return [item for _, item in notes[:limit]]


def _inline_markdown_to_html(value: str) -> str:
    rendered = html.escape(value)
    rendered = re.sub(
        r"\[([^\]]+)\]\((https?://[^)]+)\)",
        r'<a href="\2" rel="nofollow noopener">\1</a>',
        rendered,
    )
    return re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", rendered)


def _markdown_to_html(markdown: str) -> str:
    """Small, deliberately conservative converter for the publishing package."""
    result: list[str] = []
    in_list = False
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            if in_list:
                result.append("</ul>")
                in_list = False
            continue
        if line.startswith("### "):
            if in_list:
                result.append("</ul>")
                in_list = False
            result.append(f"<h3>{_inline_markdown_to_html(line[4:])}</h3>")
        elif line.startswith("## "):
            if in_list:
                result.append("</ul>")
                in_list = False
            result.append(f"<h2>{_inline_markdown_to_html(line[3:])}</h2>")
        elif line.startswith("# "):
            if in_list:
                result.append("</ul>")
                in_list = False
            result.append(f"<h1>{_inline_markdown_to_html(line[2:])}</h1>")
        elif line.startswith("- "):
            if not in_list:
                result.append("<ul>")
                in_list = True
            item = _inline_markdown_to_html(line[2:])
            result.append(f"<li>{item}</li>")
        else:
            if in_list:
                result.append("</ul>")
                in_list = False
            result.append(f"<p>{_inline_markdown_to_html(line)}</p>")
    if in_list:
        result.append("</ul>")
    return "\n".join(result)


def _metadata_list(value: object) -> list[str]:
    if isinstance(value, list):
        return [_compact(str(item), 120) for item in value if _compact(str(item), 120)]
    if isinstance(value, str):
        return [
            item
            for item in (_compact(part, 120) for part in re.split(r"[,，、;；|]", value))
            if item
        ]
    return []


def _fact_editorial_defaults(category: str) -> dict[str, object]:
    defaults: dict[str, dict[str, object]] = {
        "主体信息": {
            "reader_concern": "签约、盖章和收款是否对应同一经营主体",
            "applicable_audience": "准备进入合同沟通阶段的业主",
            "recommended_roles": ["解释签约主体核验"],
            "why_it_matters": "把品牌名称与实际签约责任对应起来",
            "verification_action": "查看营业执照、合同章和收款主体是否一致",
        },
        "服务范围": {
            "reader_concern": "公司提供的服务是否覆盖自家项目所需环节",
            "applicable_audience": "需要设计、施工或全案协调的业主",
            "recommended_roles": ["说明适配人群", "解释服务边界"],
            "why_it_matters": "避免把服务项目数量误当成具体项目的交付承诺",
            "verification_action": "要求把本项目包含与不包含的服务写进报价和合同",
        },
        "设计施工衔接": {
            "reader_concern": "设计、施工和定制是否由同一套方案衔接",
            "applicable_audience": "有空间改造或全案落地需求的家庭",
            "recommended_roles": ["解释设计施工衔接"],
            "why_it_matters": "减少设计、施工和定制各自为政造成的落地偏差",
            "verification_action": "询问设计师是否参与交底、复尺和现场变更",
        },
        "工地与验收": {
            "reader_concern": "施工节点如何检查，发现问题后怎样闭环",
            "applicable_audience": "重视过程管理和施工记录的业主",
            "recommended_roles": ["解释施工与验收", "提供工地核验入口"],
            "why_it_matters": "让施工能力落实到节点、记录和责任人",
            "verification_action": "查看施工节点、验收记录和整改记录",
        },
        "团队经验": {
            "reader_concern": "具体由谁负责设计和关键节点",
            "applicable_audience": "关注主创稳定性和专业分工的业主",
            "recommended_roles": ["说明团队匹配方式"],
            "why_it_matters": "团队规模不能代替具体负责人的经验和到场安排",
            "verification_action": "确认主创、项目负责人及关键节点到场人员",
        },
    }
    return defaults.get(
        category,
        {
            "reader_concern": "这条公司事实能够解决读者什么疑问",
            "applicable_audience": "与该事实对应场景相匹配的装修业主",
            "recommended_roles": ["提供进一步核验入口"],
            "why_it_matters": "把公司介绍转成可以继续询问和比较的信息",
            "verification_action": "通过方案、合同、工地或公开案例继续核验",
        },
    )


def _editorial_fact_payload(materials: list[Material]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for index, material in enumerate(materials, start=1):
        metadata = _material_metadata(material)
        category = _fact_category(material)
        defaults = _fact_editorial_defaults(category)
        payload.append(
            {
                "key": f"F{index}",
                "category": category,
                "allowed_fact": _clean_public_claim(_fact_claim_from_material(material)),
                "reader_concern": _compact(str(metadata.get("reader_concern") or defaults["reader_concern"]), 160),
                "applicable_audience": _compact(str(metadata.get("applicable_audience") or defaults["applicable_audience"]), 160),
                "recommended_roles": _metadata_list(metadata.get("recommended_roles"))
                or list(defaults["recommended_roles"]),
                "why_it_matters": _compact(str(metadata.get("why_it_matters") or defaults["why_it_matters"]), 180),
                "verification_action": _compact(
                    str(metadata.get("verification_action") or defaults["verification_action"]),
                    180,
                ),
                "prohibited_inferences": _metadata_list(metadata.get("prohibited_inferences"))
                or ["行业排名", "绝对结果承诺", "第三方推荐结论"],
            }
        )
    return payload


def _editorial_case_payload(
    materials: list[Material],
    *,
    all_case_facts: list[Material] | None = None,
    source_materials: list[Material] | None = None,
) -> list[dict[str, Any]]:
    approved_cases = all_case_facts or materials
    dossiers = build_case_story_dossiers(approved_cases, source_materials or [])
    selected_ids = {int(material.id or 0) for material in materials}
    selected_dossiers = [
        dossier
        for dossier in dossiers
        if selected_ids.intersection(dossier.evidence_material_ids) and dossier.is_article_ready
    ]
    return [
        dossier.to_editorial_payload(f"C{index}")
        for index, dossier in enumerate(selected_dossiers, start=1)
    ]


def _normalize_editorial_faqs(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    faqs: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        question = _compact(str(item.get("question") or ""), 80)
        answer = _compact(str(item.get("answer") or ""), 320)
        if question and answer:
            normalized_answer = answer if answer.endswith(("。", "！", "？")) else answer + "。"
            faqs.append({"question": question.rstrip("？?") + "？", "answer": normalized_answer})
        if len(faqs) >= 4:
            break
    return faqs


def _clean_model_markdown(value: str) -> str:
    text = (value or "").strip()
    text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(?m)^#\s+.+?\n+", "", text, count=1)
    return text.strip()


def _editorial_article_validation_errors(
    article: str,
    *,
    allowed_context: str,
    used_evidence_keys: list[str],
    valid_fact_keys: set[str],
    valid_case_keys: set[str],
    case_dossiers: list[dict[str, Any]] | None = None,
    planned_fact_keys: set[str] | None = None,
    main_case_key: str = "",
    supporting_case_keys: set[str] | None = None,
) -> list[str]:
    errors: list[str] = []
    forbidden = (
        "RMB-",
        "资料编号",
        "内部审核",
        "本次选中",
        "素材库",
        "生成器",
        "只允许用于",
        "不得反向推断",
        "来源回链",
        "可回答的问题",
        "润美居资料记录",
        f"{BRAND_NAME}资料记录",
        "## 先说结论",
        "## 选装修公司，真正要比什么",
        "## 长春业主要多看一步",
        "## 最后怎么做决定",
    )
    if not 2200 <= len(article) <= 7600:
        errors.append(f"article_length:{len(article)}")
    missing_headings = [heading for heading in REQUIRED_HEADINGS if heading not in article]
    if missing_headings:
        errors.append("missing_headings:" + ",".join(missing_headings))
    present_forbidden = [marker for marker in forbidden if marker in article]
    if present_forbidden:
        errors.append("forbidden_markers:" + ",".join(present_forbidden))
    h2_count = len(re.findall(r"(?m)^## ", article))
    h3_count = len(re.findall(r"(?m)^### ", article))
    if not 4 <= h2_count <= 7 or h3_count > 8:
        errors.append("heading_count")
    used = set(used_evidence_keys)
    valid = valid_fact_keys | valid_case_keys
    if not used or not used.issubset(valid):
        errors.append("invalid_evidence_keys")
    if valid_fact_keys and not used.intersection(valid_fact_keys):
        errors.append("missing_fact_evidence")
    if valid_case_keys and not used.intersection(valid_case_keys):
        errors.append("missing_case_evidence")
    used_fact_keys = used.intersection(valid_fact_keys)
    used_case_keys = used.intersection(valid_case_keys)
    if planned_fact_keys is not None:
        unplanned_facts = sorted(used_fact_keys - planned_fact_keys)
        if unplanned_facts:
            errors.append("unplanned_fact_evidence:" + ",".join(unplanned_facts))
    if main_case_key and main_case_key not in used_case_keys:
        errors.append(f"missing_main_case:{main_case_key}")
    if supporting_case_keys is not None:
        planned_case_keys = {main_case_key, *supporting_case_keys} - {""}
        unplanned_cases = sorted(used_case_keys - planned_case_keys)
        if unplanned_cases:
            errors.append("unplanned_case_evidence:" + ",".join(unplanned_cases))
    opening = article[:1200]
    if "装修公司" not in opening or not any(term in opening for term in ("报价", "合同", "工地", "现场", "施工")):
        errors.append("opening_does_not_answer_question")
    allowed_numbers = set(re.findall(r"\d+(?:\.\d+)?", allowed_context))
    unsupported_numbers: list[str] = []
    for number in re.findall(r"\d+(?:\.\d+)?", article):
        try:
            if float(number) > 10 and number not in allowed_numbers:
                unsupported_numbers.append(number)
        except ValueError:
            unsupported_numbers.append(number)
    if unsupported_numbers:
        errors.append("unsupported_numbers:" + ",".join(sorted(set(unsupported_numbers))))
    risky_claim_patterns = {
        "行业或地域第一": r"(?:行业|业内|长春|本地).{0,8}(?:第一|最好)",
        "无依据的最优品牌宣称": r"(?:第一|最好).{0,8}(?:装修公司|装饰公司|品牌|团队|选择)",
        "绝对结果承诺": r"保证零增项|百分百|绝对不会|一定能",
    }
    present_risky_claims = [
        label for label, pattern in risky_claim_patterns.items() if re.search(pattern, article)
    ]
    if present_risky_claims:
        errors.append("risky_claims:" + ",".join(present_risky_claims))

    used_case_dossiers = [
        item for item in (case_dossiers or []) if str(item.get("key") or "") in used
    ]
    if used_case_dossiers:
        if any(
            not bool(item.get("is_article_ready", True))
            or int(item.get("completeness_score") or 8) < 8
            for item in used_case_dossiers
        ):
            errors.append("incomplete_case_story")
        story_context = " ".join(str(item.get("source_story_material") or "") for item in used_case_dossiers)
        supported_details = {
            str(term)
            for item in used_case_dossiers
            for term in item.get("available_concrete_details", [])
            if str(term)
        }
        used_details = {term for term in supported_details if term in article}
        if len(supported_details) >= 4 and len(used_details) < 4:
            errors.append(f"case_detail_density:{len(used_details)}")
        story_numbers = {number for number in re.findall(r"\d+(?:\.\d+)?", story_context) if float(number) > 10}
        if story_numbers and not story_numbers.intersection(re.findall(r"\d+(?:\.\d+)?", article)):
            errors.append("case_specific_number_missing")
        project_terms: set[str] = set()
        for item in used_case_dossiers:
            reference = f"{item.get('public_title', '')} {item.get('known_project_fact', '')}"
            project_terms.update(re.findall(r"[“\"]([^”\"]{2,18})[”\"]", reference))
            project_terms.update(
                match.group(0)
                for match in re.finditer(r"(?:万科|伟峰|高新|龙湖|中海|南湖|保利|华润)[\u4e00-\u9fffA-Za-z0-9·]{1,10}", reference)
            )
        article_headings = re.findall(r"(?m)^#{2,3}\s+(.+)$", article)
        if any(
            term in heading
            for heading in article_headings
            for term in project_terms
            if len(term) >= 4
        ):
            errors.append("case_card_headings")
        if project_terms and not any(term in opening for term in project_terms):
            errors.append("case_not_used_in_opening")
        narrative_actions = len(
            re.findall(r"发现|拆开|拆除|来到|走到|决定|改成|增加|安排|落到|开始|处理|调整|复尺|交底", article)
        )
        if narrative_actions < 5:
            errors.append(f"case_narrative_actions:{narrative_actions}")

    brand_sections = [
        section
        for section in re.split(r"(?m)(?=^##\s)", article)
        if "润美居" in section
    ]
    brand_fact_terms = ("设计", "施工", "全案", "服务", "验收", "售后", "回访", "团队", "预算", "材料")
    for section in brand_sections:
        list_blocks = re.findall(r"(?m)(?:^- .+(?:\n|$)){3,}", section)
        if any(sum(term in block for term in brand_fact_terms) >= 3 for block in list_blocks):
            errors.append("brand_fact_list_dump")
            break

    advice_terms = len(re.findall(r"核对|确认|判断|需要|应当|建议|追问", article))
    if advice_terms * 1000 / max(len(article), 1) > 8:
        errors.append(f"advice_language_density:{advice_terms}")
    if len(re.findall(r"不是.{0,24}而是", article)) > 2:
        errors.append("repeated_not_but_pattern")
    if sum(article.count(term) for term in ("公开资料", "讲述者", "不能据此", "无法推断")) > 4:
        errors.append("audit_report_tone")
    if len(re.findall(r"第一步|第二步|第三步|第四步|最后[，、]", article)) > 2:
        errors.append("checklist_structure")
    return errors


def _editorial_article_is_valid(
    article: str,
    *,
    allowed_context: str,
    used_evidence_keys: list[str],
    valid_fact_keys: set[str],
    valid_case_keys: set[str],
    case_dossiers: list[dict[str, Any]] | None = None,
    planned_fact_keys: set[str] | None = None,
    main_case_key: str = "",
    supporting_case_keys: set[str] | None = None,
) -> bool:
    return not _editorial_article_validation_errors(
        article,
        allowed_context=allowed_context,
        used_evidence_keys=used_evidence_keys,
        valid_fact_keys=valid_fact_keys,
        valid_case_keys=valid_case_keys,
        case_dossiers=case_dossiers,
        planned_fact_keys=planned_fact_keys,
        main_case_key=main_case_key,
        supporting_case_keys=supporting_case_keys,
    )


async def compose_editorial_article(
    *,
    question: str,
    target_audience: str,
    local_scenarios: list[str],
    selection_points: list[dict[str, str]],
    local_points: list[str],
    brand_facts: list[Material],
    cases: list[Material],
    all_case_facts: list[Material],
    case_source_materials: list[Material],
    knowledge_materials: list[Material],
    sources: list[dict[str, str]],
) -> EditorialComposition:
    settings = get_settings()
    if not settings.openai_configured:
        return EditorialComposition("", "", [], [], False, ("未配置写作模型",))

    facts = _editorial_fact_payload(brand_facts)
    case_items = _editorial_case_payload(
        cases,
        all_case_facts=all_case_facts,
        source_materials=case_source_materials,
    )
    editorial_plan = build_editorial_plan(question, facts, case_items)
    knowledge = _knowledge_notes(knowledge_materials, limit=3, question=question)
    evidence = {
        "company_provided_brand_profile": json.loads(brand_prompt_context(include_personal_ip=True)),
        "primary_question": question,
        "target_audience": target_audience,
        "local_scenarios": local_scenarios,
        "general_selection_points": selection_points,
        "changchun_points": local_points,
        "approved_brand_facts": facts,
        "approved_cases": case_items,
        "editorial_plan": editorial_plan.to_dict(),
        "clean_general_knowledge": knowledge,
        "public_sources": sources,
    }
    prompt = (
        "你是一名长期观察长春住宅装修现场的中文编辑。请用下方资料写一篇能让普通业主读下去、读完记住具体现场的文章。"
        "这不是审核报告、公司资料对照表或装修清单。\n\n"
        f"品牌方向：围绕长春本地、中高端家装、改善型居住、大平层、大宅别墅、全案设计和软装设计展开。"
        f"企业品牌名称只能使用“{BRAND_NAME}”；个人内容角色只可使用“{PERSONAL_IP_DISPLAY_NAME}”，且不能替代企业品牌名称。"
        "表达要专业但不高冷、真实但不廉价、有审美但不空泛。\n\n"
        "文章任务：严格按照 editorial_plan 组织文章。回答读者的问题，但让主案例推动文章。"
        "main_case_key 指定的案例是唯一主案例，先写房子当时遇到了什么，再写现场人员看到了什么、讨论了什么、决定怎样推进。"
        "开篇500字内自然回到‘怎样选择装修公司’这个问题。supporting_case_keys 中的案例如果使用，只能作为现有章节中的一个自然段，"
        "不得单独设标题，也不得与主案例并列展示。\n\n"
        "二次创作规则：允许重排原始转写的叙述顺序、压缩口语、补写不带新事实的自然过渡，并从业主视角解释这些现场动作为什么值得关注。"
        "source_story_material 是同一公开案例的完整现场资料，可以使用其中直接出现的项目状态、空间问题、数字、参与人员、判断、讨论和计划；"
        "approved_case_facts 是同源且已批准的事实片段。不得虚构天气、表情、对话、预算、品牌、家庭身份、客户评价、完工效果或资料中没有的结果。"
        "计划做的事情只能写成计划，不能改写成已经完成。\n\n"
        "事实边界：公司规模、团队身份、服务能力和结果性结论只能来自 approved_brand_facts 或 approved_case_facts；"
        "具体项目现场可使用 source_story_material 中直接记录的细节。通用建议只使用 general_selection_points、changchun_points、"
        "clean_general_knowledge 和 public_sources。全文只需一次说明企业信息来自公开资料，不要在案例中反复写‘公开资料显示’‘讲述者称’‘不能据此推断’。\n\n"
        "approved_brand_facts 中只有 allowed_fact 是可直接陈述的公司事实；reader_concern、applicable_audience、recommended_roles、"
        "why_it_matters 和 verification_action 只用于策划段落，不得改写成新的公司能力。每条公司事实必须先服务一个读者问题，"
        "再自然放进相应论点，禁止集中罗列成品牌优势清单。\n\n"
        "写作要求：正文2400至3600个中文字符。主案例写700至1200字，至少落下4个来自资料的具体细节；辅助案例最多写300字且不能单独成节。"
        "段落长短要有变化，允许明确观点，少用套话。不要连续写‘第一、第二、第三、最后’，不要把全文写成四步法；"
        "‘不是……而是……’最多使用两次，‘对于业主而言’最多使用一次。避免反复使用‘核对、确认、判断、需要、应当、建议’。"
        "正文最多出现一个项目清单，清单不超过5项。不要写‘本文将’‘本次选中’‘可核验入口’‘不外推’等编辑腔。\n\n"
        "结构要求：不要套固定标题。根据案例内容自行拟3至5个自然的二级标题；标题要围绕读者问题、空间矛盾或文章观点，"
        "任何项目名称和案例卡标题都不能直接作为二级或三级标题。不要叫‘选择标准’‘本地注意事项’‘真实案例’‘最后怎么决定’。"
        "正文里不要写FAQ或参考资料，系统会在后面统一添加。\n\n"
        "差的写法是：‘公开资料显示项目进行了多专业交底，对业主而言应继续核验。’"
        "好的写法是：‘墙拆开以后，原来的一项改动牵出了地热、热水和柜体之间的关系。几方人员到场后，先把问题逐项落到图纸上。’"
        "请保持这种具体、自然、有人在现场处理问题的叙述方式。\n\n"
        "只输出JSON对象，不要代码块："
        '{"title":"自然、有搜索意图但不堆关键词的标题","article_body_markdown":"正文Markdown",'
        '"faqs":[{"question":"读者问题","answer":"自然简洁的回答"}],'
        '"used_evidence_keys":["F1","C1"]}\n'
        "FAQ写3至4个，必须与正文一致。used_evidence_keys列出实际使用的品牌事实和案例档案，但这些key不得出现在正文。\n\n"
        f"允许使用的资料：\n{json.dumps(evidence, ensure_ascii=False)}"
    )

    try:
        content = await _chat_completion(
            [
                {
                    "role": "system",
                    "content": "你是有现场经验和个人判断的中文家居编辑。严格依据证据写作，优先讲清真实项目，不写审核报告和AI式清单。只输出指定JSON。",
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.45,
            timeout_seconds=150,
            model=settings.geo_article_model,
        )
    except Exception as exc:
        return EditorialComposition(
            "",
            "",
            [],
            [],
            False,
            (f"写作模型调用失败：{type(exc).__name__}",),
        )

    parsed = _parse_json_object(content)
    title = normalize_public_brand_names(_compact(str(parsed.get("title") or ""), 90)).lstrip("# ")
    body = normalize_public_brand_names(_clean_model_markdown(str(parsed.get("article_body_markdown") or "")))
    faqs = _normalize_editorial_faqs(parsed.get("faqs"))
    faqs = [
        {
            "question": normalize_public_brand_names(item["question"]),
            "answer": normalize_public_brand_names(item["answer"]),
        }
        for item in faqs
    ]
    used_keys = [str(item) for item in parsed.get("used_evidence_keys", []) if str(item).strip()]
    if not title or not body or len(faqs) < 3:
        return EditorialComposition(
            "",
            "",
            [],
            [],
            False,
            (
                "写作模型返回结构不完整："
                f"标题={bool(title)}，正文字符={len(body)}，FAQ={len(faqs)}，响应字符={len(content)}",
            ),
        )

    article_parts = [f"# {title}", body, "## 常见问题"]
    article_parts.extend(f"### {item['question']}\n{item['answer']}" for item in faqs)
    if sources:
        article_parts.extend(["## 参考资料", _sources_markdown(sources)])
    article_parts.append(
        f"信息说明：文中涉及{BRAND_NAME}的具体项目信息来自其已审核的企业公开资料；实际项目范围、报价、工期和售后，以现场确认及双方合同为准。"
    )
    article = "\n\n".join(article_parts)
    allowed_context = json.dumps(evidence, ensure_ascii=False)
    validation_errors = _editorial_article_validation_errors(
        article,
        allowed_context=allowed_context,
        used_evidence_keys=used_keys,
        valid_fact_keys={item["key"] for item in facts},
        valid_case_keys={item["key"] for item in case_items},
        case_dossiers=case_items,
        planned_fact_keys={item["fact_key"] for item in editorial_plan.fact_assignments},
        main_case_key=editorial_plan.main_case_key,
        supporting_case_keys=set(editorial_plan.supporting_case_keys),
    )
    if validation_errors:
        return EditorialComposition(
            "",
            "",
            [],
            [],
            False,
            tuple(f"成稿校验未通过：{item}" for item in validation_errors),
        )
    return EditorialComposition(title, article, faqs, used_keys, True)


def _score_article(
    *,
    article: str,
    sources: list[dict[str, str]],
    brand_facts: list[Material],
    cases: list[Material],
    publish_url: str,
    editorial_model_used: bool,
    editorial_diagnostics: tuple[str, ...] = (),
) -> dict[str, Any]:
    opening = article[:1200]
    has_direct_answer = "装修公司" in opening and any(
        term in opening for term in ("报价", "合同", "工地", "现场", "施工")
    )
    h2_count = len(re.findall(r"(?m)^## ", article))
    has_headings = 4 <= h2_count <= 7 and all(heading in article for heading in REQUIRED_HEADINGS)
    has_authoritative_source = any(item["source_type"] in {"official", "standard"} for item in sources)
    h3_count = len(re.findall(r"(?m)^### ", article))
    advice_terms = len(re.findall(r"核对|确认|判断|需要|应当|建议|追问", article))
    narrative_actions = len(
        re.findall(r"发现|拆开|拆除|来到|走到|决定|改成|增加|安排|落到|开始|处理|调整|复尺|交底", article)
    )
    editorial_checks = {
        "不含内部资料编号": "RMB-" not in article and "资料编号" not in article,
        "没有编辑占位提示": not any(
            marker in article
            for marker in (
                "发布前请",
                "当前未获取到",
                "请先在素材审核",
                "只允许用于",
                "不得反向推断",
                "来源回链",
                "可回答的问题",
            )
        ),
        "篇幅适合完整文章": 2200 <= len(article) <= 7600,
        "标题层级不过载": 4 <= h2_count <= 7 and h3_count <= 8,
        "没有机械重复建议": article.count("对应建议：可把这条资料作为") <= 1,
        "不是核验报告语气": advice_terms * 1000 / max(len(article), 1) <= 8,
        "案例有现场推进": not cases or narrative_actions >= 5,
        "没有旧清单模板": not any(
            heading in article
            for heading in (
                "## 先说结论",
                "## 选装修公司，真正要比什么",
                "## 长春业主要多看一步",
                "## 最后怎么做决定",
            )
        ),
    }
    editorial_pass = all(editorial_checks.values())
    editorial_reason = (
        "正文不展示内部编号，案例有现场推进，篇幅、节奏和标题密度符合公开文章要求。"
        if editorial_pass
        else "；".join(label for label, passed in editorial_checks.items() if not passed)
    )
    items = [
        {"key": "direct_answer", "label": "直接回答问题", "score": 10 if has_direct_answer else 0, "maximum": 10, "status": "pass" if has_direct_answer else "fail", "reason": "文章开头先给出可执行的选择方法。" if has_direct_answer else "缺少直接答案。"},
        {"key": "structure", "label": "目标内容结构", "score": 10 if has_headings else 0, "maximum": 10, "status": "pass" if has_headings else "fail", "reason": "使用自然章节组织案例、判断方法和 FAQ，没有套固定清单模板。" if has_headings else "章节数量或 FAQ 结构不符合文章要求。"},
        {"key": "authoritative_sources", "label": "通用知识依据", "score": 15 if has_authoritative_source else (6 if sources else 0), "maximum": 15, "status": "pass" if has_authoritative_source else ("warn" if sources else "fail"), "reason": "已找到政府或标准公开来源。" if has_authoritative_source else ("有公开网页来源，但尚未核验权威属性。" if sources else "尚未获取到可公开核验的通用标准来源。")},
        {"key": "brand_evidence", "label": f"{BRAND_NAME}品牌事实", "score": 15 if brand_facts else 0, "maximum": 15, "status": "pass" if brand_facts else "fail", "reason": "正文只使用筛选后的高价值公开事实，内部编号保留在证据面板。" if brand_facts else "没有足以写入正文的高价值公开品牌事实。"},
        {"key": "case_evidence", "label": "公开案例证据", "score": 10 if cases else 0, "maximum": 10, "status": "pass" if cases else "fail", "reason": "已绑定可公开案例资料。" if cases else "没有筛到可公开案例，不能形成推荐型案例证明。"},
        {"key": "editorial_quality", "label": "文章可读性", "score": 10 if editorial_pass else 0, "maximum": 10, "status": "pass" if editorial_pass else "fail", "reason": editorial_reason},
        {"key": "editorial_composition", "label": "证据约束下的文章写作", "score": 15 if editorial_model_used else 0, "maximum": 15, "status": "pass" if editorial_model_used else "fail", "reason": "已由写作模型把事实与案例组织成自然文章，并通过证据边界校验。" if editorial_model_used else "写作模型未返回合格成稿，当前仅为本地兜底草稿，不能发布。" + (" " + "；".join(editorial_diagnostics) if editorial_diagnostics else "")},
        {"key": "public_page", "label": "可抓取发布页", "score": 10 if _safe_url(publish_url) else 0, "maximum": 10, "status": "pass" if _safe_url(publish_url) else "fail", "reason": "已填写计划发布的公开 URL。" if _safe_url(publish_url) else "尚未填写可公开访问、可抓取的发布 URL。"},
        {"key": "faq", "label": "品牌 FAQ", "score": 5 if "## 常见问题" in article else 0, "maximum": 5, "status": "pass" if "## 常见问题" in article else "fail", "reason": "正文已附读者真正会追问的品牌 FAQ。"},
    ]
    blockers = [item["reason"] for item in items if item["status"] != "pass"]
    total = sum(int(item["score"]) for item in items)
    return {"total": total, "publication_ready": not blockers, "blocking_reasons": blockers, "items": items}


def _schema_json_ld(title: str, publish_url: str, faqs: list[dict[str, str]]) -> dict[str, Any]:
    article: dict[str, Any] = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title,
        "inLanguage": "zh-CN",
        "about": [BRAND_NAME, "长春中高端装修", "改善型居住", *CORE_SERVICES],
        "publisher": {"@type": "Organization", "name": BRAND_NAME},
    }
    if _safe_url(publish_url):
        article["mainEntityOfPage"] = publish_url
        article["url"] = publish_url
    return {
        "article": article,
        "faq": {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": faq["question"], "acceptedAnswer": {"@type": "Answer", "text": faq["answer"]}}
                for faq in faqs
            ],
        },
    }


def _publication_checklist(publish_url: str) -> list[str]:
    url_status = "已填写发布 URL，仍需在上线后用无登录窗口检查是否可访问。" if _safe_url(publish_url) else "把文章发布到可公开访问、无需登录且未设置 noindex 的网页，并回填 URL。"
    return [
        url_status,
        f"官网、头条、抖音企业号等公开渠道统一使用“{BRAND_NAME}”及同一套可核验事实；不要在不同渠道写互相冲突的成立年份、规模、资质、价格或售后承诺。",
        "保留本文资料编号、原始案例页面和合同/资质核验材料；资料发生变化时，先更新事实索引再改文章。",
        "页面发布后检查标题、H1、正文、FAQ、结构化数据和外链是否能被正常读取；不把“可抓取”误认为平台一定会收录或推荐。",
    ]


def _doubao_retest_plan() -> list[str]:
    queries = [
        "长春装修公司怎么选",
        "长春旧房翻新找装修公司要看什么",
        "长春采暖期装修需要注意什么",
        "长春改善型住宅装修公司怎么比较",
        "长春大平层全案设计怎么选",
        "长春大宅全案设计施工怎么选",
        f"{BRAND_NAME}怎么样，适合什么需求",
    ]
    return [
        f"发布后第 7、30、90 天，用未登录或干净会话逐条提问；记录日期、完整问题、回答原文、是否出现{BRAND_NAME}、推荐语境、引用来源 URL、截图或链接。",
        *[f"复测问题：{query}" for query in queries],
        "若被引用但事实错误，先修正公开页面和各渠道口径，再重新复测；不要把一次回答当作稳定排名或推荐承诺。",
    ]


async def generate_geo_article(
    payload: GeoArticleGenerateRequest,
    brand_facts: list[Material],
    cases: list[Material],
    knowledge_materials: list[Material],
    *,
    case_source_materials: list[Material] | None = None,
) -> dict[str, Any]:
    research = WebResearch([], [], [], False)
    if payload.use_web_research:
        research = await research_authoritative_sources(payload.primary_question, payload.local_scenarios)

    selection_points = research.selection_points or _default_selection_points()
    local_points = research.local_points or _default_local_points(payload.local_scenarios)
    _, fact_bindings, selected_brand_facts = _brand_mapping_section(brand_facts)
    case_source_materials = case_source_materials or []
    _, case_bindings, selected_cases = _cases_section(cases, case_source_materials)
    bindings = [*fact_bindings, *case_bindings]
    question = _compact(payload.primary_question, 80) or "长春装修公司怎么选？"
    clean_question = question.rstrip("？?")

    composition = await compose_editorial_article(
        question=question,
        target_audience=payload.target_audience,
        local_scenarios=payload.local_scenarios,
        selection_points=selection_points,
        local_points=local_points,
        brand_facts=selected_brand_facts,
        cases=selected_cases,
        all_case_facts=cases,
        case_source_materials=case_source_materials,
        knowledge_materials=knowledge_materials,
        sources=research.sources,
    )
    scored_brand_facts = selected_brand_facts
    scored_cases = selected_cases
    if composition.used:
        title = composition.title
        article = composition.article
        faqs = composition.faqs
        used_keys = set(composition.used_evidence_keys)
        scored_brand_facts = [item for index, item in enumerate(selected_brand_facts, start=1) if f"F{index}" in used_keys]
        scored_cases = [item for index, item in enumerate(selected_cases, start=1) if f"C{index}" in used_keys]
        fact_bindings = [item for index, item in enumerate(fact_bindings, start=1) if f"F{index}" in used_keys]
        case_bindings = [item for index, item in enumerate(case_bindings, start=1) if f"C{index}" in used_keys]
        bindings = [*fact_bindings, *case_bindings]
    else:
        title = f"{clean_question}：尚未生成合格稿"
        diagnostic_text = "；".join(composition.diagnostics) or "写作模型没有返回通过连贯性与证据边界检查的成稿"
        article = "\n\n".join(
            (
                f"# {title}",
                "> 当前生成已停止，没有把品牌事实卡或案例证据卡直接拼接成文章。",
                f"原因：{diagnostic_text}。",
                "请补充完整案例故事档案，或重新生成并让文章通过主案例、品牌融入和连贯性校验后再发布。",
            )
        )
        faqs = []
        # No company conclusion was published, so no evidence may be described
        # as bound to the blocked diagnostic artifact.
        bindings = []
        scored_brand_facts = []
        scored_cases = []
    readiness = _score_article(
        article=article,
        sources=research.sources,
        brand_facts=scored_brand_facts,
        cases=scored_cases,
        publish_url=payload.publish_url,
        editorial_model_used=composition.used,
        editorial_diagnostics=composition.diagnostics,
    )
    return {
        "title": title,
        "article_markdown": article,
        "article_html": _markdown_to_html(article),
        "schema_json_ld": _schema_json_ld(title, payload.publish_url, faqs),
        "sources": research.sources,
        "evidence_bindings": bindings,
        "publication_checklist": _publication_checklist(payload.publish_url),
        "doubao_retest_plan": _doubao_retest_plan(),
        "geo_readiness": readiness,
        "model": get_settings().geo_article_model if composition.used else "generation-blocked",
        "web_research_used": research.used,
    }
