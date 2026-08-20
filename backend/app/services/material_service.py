from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, literal, or_
from sqlalchemy.orm import Session, selectinload

from app.brand_profile import BRAND_NAME, BRAND_SOURCE_TERMS
from app.core.config import MaterialSource, get_settings
from app.models import Material, MaterialChunk
from app.schemas import MaterialOut, SyncResult


TAG_RE = re.compile(r"#([\w\u4e00-\u9fff-]+)")
HEADING_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
MARKDOWN_NOISE_RE = re.compile(r"[#>*_`\-\[\]\(\)]")
QUERY_SPLIT_RE = re.compile(r"[\s,，、;；。！？!?:：|/]+")
TAG_SPACE_RE = re.compile(r"\s+")
DIRECTORY_INDEX_SLUGS = frozenset({"tools", "sources", "questions", "people"})
DIRECTORY_INDEX_FILENAMES = frozenset({"index.md", "_index.md"})
RUNMEIJU_BRAND_TERMS = BRAND_SOURCE_TERMS
OWNED_RUNMEIJU_SOURCE_PREFIX = "raw/videos/zhuangxiu/"
OWNED_RUNMEIJU_BRAND_NAME = BRAND_NAME
OWNED_RUNMEIJU_DISPLAY_NAME = BRAND_NAME
OWNED_RUNMEIJU_DIRECTORY_RULE = "owner_confirmed_zhuangxiu_directory_company_source_v1"
GEO_SCOPE_TAG = "geo_scope:"
PUBLIC_USE_TAG = "public_use:"
DERIVED_GEO_SOURCE_KEY = "geo_evidence"
DERIVED_GEO_SOURCE_LABEL = "GEO 审核证据"
DERIVED_GEO_SOURCE_TYPE = "geo_evidence"
GEO_REVIEW_ACTIONS = frozenset({"approve_brand_fact", "approve_renovation_knowledge", "reject"})
AI_ORGANIZATION_METADATA_KEYS = (
    "ai_organization_version",
    "ai_organized_at",
    "ai_model",
    "ai_decision",
    "ai_group_key",
    "ai_covered_card_id",
    "ai_draft_title",
    "ai_draft_claim",
    "ai_evidence_summary",
    "ai_reason",
    "ai_confidence",
    "ai_auto_promotion_status",
    "ai_auto_promotion_reason",
    "formal_card_id",
    "formal_card_path",
    "formal_card_group_representative_id",
)
BRAND_CANDIDATE_QUERY_EXPANSIONS = {
    "中高端整装": ("中高端", "整装", "改善型", "品质", "全案"),
    "全案设计": ("全案", "设计", "施工", "落地", "软装"),
    "大平层设计": ("大平层", "大户型", "空间", "动线", "收纳"),
    "大宅别墅": ("大宅", "别墅", "全案", "设计", "施工"),
    "软装设计": ("软装", "家具", "灯具", "窗帘", "搭配"),
    "装修设计": ("设计", "空间", "布局", "动线", "功能"),
    "装修避坑": ("施工", "验收", "工地", "质量", "返工", "增项"),
    "真实工地": ("工地", "施工", "现场", "验收", "交付"),
    "案例展示": ("案例", "实景", "落地", "完工"),
    "设计师人设": ("设计师", "设计", "沟通", "客户"),
    "公司信任": ("公司", "品牌", "服务", "交付", "售后"),
    "旧房翻新": ("旧房", "翻新", "改造", "拆改"),
    "别墅大宅": ("别墅", "大宅", "全案", "空间"),
    "全屋定制": ("全屋定制", "柜体", "收纳", "木作"),
    "施工管理": ("施工", "工地", "管理", "验收"),
    "长期售后": ("售后", "服务", "质保", "交付"),
    "装修报价": ("报价", "预算", "费用", "增项"),
    "客户故事": ("客户", "业主", "案例", "交付"),
}
GEO_QUERY_CONCEPT_EXPANSIONS = {
    "有孩子": ("孩子", "儿童", "亲子", "家庭成员", "家庭需求"),
    "老人": ("老人", "长辈", "适老", "家庭成员", "家庭需求"),
    "宠物": ("宠物", "猫", "狗", "家庭成员", "家庭需求"),
    "收纳": ("收纳", "储物", "柜体"),
    "动线": ("动线", "通行", "布局"),
    "照明": ("照明", "灯光", "采光"),
}
GEO_INTENT_QUERY_EXPANSIONS = {
    "decision": ("判断", "核对", "需求", "预算", "方案", "合同"),
    "risk": ("风险", "验收", "增项", "返工", "施工节点"),
    "company_selection": ("服务", "合同", "报价", "预算", "施工管理", "售后", "沟通"),
    "family_design": ("家庭成员", "家庭需求", "动线", "收纳", "照明"),
}


@dataclass
class ParsedMarkdown:
    title: str
    category: str
    tags: list[str]
    summary: str
    content: str
    metadata: dict[str, str]


@dataclass
class MaterialMatch:
    material: Material
    score: int = 0
    reason: str = ""


@dataclass
class MaterialSearchResult:
    matches: list[MaterialMatch]
    total: int
    catalog_total: int | None = None


@dataclass
class GeoMaterialContext:
    brand_facts: list[Material]
    renovation_knowledge: list[Material]
    blocked: list[Material]


@dataclass
class GeoArticleMaterialContext:
    brand_facts: list[Material]
    cases: list[Material]
    case_source_materials: list[Material]
    renovation_knowledge: list[Material]
    blocked: list[Material]


@dataclass(frozen=True)
class GeoArticleEvidenceInventory:
    fact_cards_total: int
    fact_cards_public: int
    case_cards_total: int
    case_cards_public: int
    legacy_candidate_rows_blocked: int


@dataclass
class GeoEvidenceDraft:
    title: str
    content: str
    suggested_scope: str
    auto_approved: bool
    section_heading: str
    evidence_index: int = 0


@dataclass
class GeoEvidenceRebuildResult:
    created: int = 0
    updated: int = 0
    deleted: int = 0


def _json_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    except json.JSONDecodeError:
        pass
    return []


def _json_dict(value: str) -> dict[str, str]:
    try:
        parsed = json.loads(value or "{}")
        if isinstance(parsed, dict):
            return {str(key): str(item) for key, item in parsed.items()}
    except json.JSONDecodeError:
        pass
    return {}


def material_to_out(material: Material, match_score: int = 0, match_reason: str = "") -> MaterialOut:
    heat_seed = int(material.content_hash[:2], 16) if material.content_hash else 80
    metadata = _json_dict(material.metadata_json)
    return MaterialOut(
        id=material.id,
        title=material.title,
        path=material.path,
        source_key=material.source_key,
        source_label=material.source_label,
        source_type=material.source_type,
        category=material.category,
        tags=_json_list(material.tags),
        summary=material.summary,
        heat=64 + heat_seed % 36,
        updated_at=material.updated_at,
        match_score=match_score,
        match_reason=match_reason,
        geo_scope=(
            material_geo_scope(material)
            if material_geo_scope(material) in {"brand_fact", "brand_candidate", "renovation_knowledge", "pending"}
            else "unclassified"
        ),
        public_use=material_public_use(material),
        suggested_scope=metadata.get("suggested_scope", ""),
        review_status=metadata.get("review_status", ""),
        source_file=metadata.get("source_file", ""),
    )


def _normalized_path(path: str) -> str:
    return "/".join(part.strip().lower() for part in path.replace("\\", "/").split("/") if part.strip())


def _normalized_path_parts(path: str) -> list[str]:
    return _normalized_path(path).split("/")


def is_owned_runmeiju_source_file(source_file: str) -> bool:
    """Return whether a source is inside the user-confirmed company video area.

    The user has confirmed that every account and every file under
    ``raw/videos/zhuangxiu`` belongs to 长春润美居装饰.  This is a source-ownership
    rule, not a claim-approval rule: individual statements still need the
    normal scope and risk checks before becoming public brand facts.
    """
    normalized = _normalized_path(source_file)
    prefix = OWNED_RUNMEIJU_SOURCE_PREFIX.rstrip("/")
    return normalized == prefix or normalized.startswith(f"{prefix}/") or f"/{prefix}/" in normalized


def is_publishable_material(material: Material) -> bool:
    """Hide Obsidian directory index notes that are not useful copywriting inputs."""
    parts = _normalized_path_parts(material.path)
    if parts and parts[-1] in DIRECTORY_INDEX_FILENAMES:
        return False

    tags = {tag.strip().lower() for tag in _json_list(material.tags)}
    title_tokens = {token for token in re.split(r"[\s/_-]+", material.title.lower()) if token}
    looks_like_directory_note = "\u672c\u76ee\u5f55" in (material.summary or material.content or "")
    return not (looks_like_directory_note and bool((tags | title_tokens) & DIRECTORY_INDEX_SLUGS))


def _query_terms(query: str) -> list[str]:
    normalized = query.strip().lower()
    if not normalized:
        return []

    pieces = [part for part in QUERY_SPLIT_RE.split(normalized) if part]
    terms = [normalized] if len(pieces) > 1 else []
    terms.extend(pieces or [normalized])

    unique_terms: list[str] = []
    seen: set[str] = set()
    for term in terms:
        if term not in seen:
            seen.add(term)
            unique_terms.append(term)
    return unique_terms


def _tag_key(value: str) -> str:
    return TAG_SPACE_RE.sub(" ", value.strip().lower())


def _system_tag_keys(material: Material) -> set[str]:
    values = {
        material.source_label,
        material.source_key,
        material.source_type,
        material.category,
    }
    values.update(_normalized_path_parts(material.path))
    values.update(Path(part).stem for part in _normalized_path_parts(material.path))
    return {_tag_key(value) for value in values if value}


def _user_tag_text(material: Material) -> str:
    system_tags = _system_tag_keys(material)
    tags = [tag for tag in _json_list(material.tags) if _tag_key(tag) not in system_tags]
    return " ".join(tags)


def _material_tag_value(material: Material, prefix: str) -> str:
    for tag in _json_list(material.tags):
        normalized = _tag_key(tag)
        if normalized.startswith(prefix):
            return normalized.removeprefix(prefix).strip()
    return ""


def material_geo_scope(material: Material) -> str:
    return _material_tag_value(material, GEO_SCOPE_TAG)


def material_public_use(material: Material) -> bool:
    return _material_tag_value(material, PUBLIC_USE_TAG) == "true"


def _hit_count(text: str, terms: list[str]) -> int:
    haystack = (text or "").lower()
    return sum(haystack.count(term) for term in terms)


def _score_material_relevance(material: Material, query: str) -> tuple[int, str]:
    terms = _query_terms(query)
    return _score_material_relevance_terms(material, terms)


def _score_material_relevance_terms(material: Material, terms: list[str]) -> tuple[int, str]:
    if not terms:
        return 0, ""

    title_hits = _hit_count(material.title, terms)
    summary_hits = _hit_count(material.summary, terms)
    content_hits = _hit_count(material.content, terms)
    tag_hits = _hit_count(_user_tag_text(material), terms)

    score = title_hits * 120 + summary_hits * 80 + min(content_hits, 30) * 35 + tag_hits * 20
    if score <= 0:
        return 0, ""

    reasons: list[str] = []
    if title_hits:
        reasons.append("标题命中")
    if summary_hits:
        reasons.append("摘要命中")
    if content_hits:
        reasons.append(f"正文命中 {content_hits} 处")
    if tag_hits:
        reasons.append("标签命中")

    return score, "、".join(reasons[:3])


def _dedupe_matches(
    matches: list[MaterialMatch],
    key: Callable[[Material], str] | None = None,
) -> list[MaterialMatch]:
    deduped: list[MaterialMatch] = []
    seen: set[str] = set()
    for match in matches:
        match_key = key(match.material) if key else re.sub(r"\s+", "", match.material.title.strip().lower())
        if not match_key:
            match_key = match.material.path.lower()
        if match_key in seen:
            continue
        seen.add(match_key)
        deduped.append(match)
    return deduped


def _strip_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text

    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    meta: dict[str, str] = {}
    lines = parts[1].splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if not line.startswith((" ", "\t")) and ":" in line:
            key, value = line.split(":", 1)
            normalized_key = key.strip().lower()
            normalized_value = value.strip()
            if normalized_value in {">", ">-", "|", "|-"}:
                block: list[str] = []
                index += 1
                while index < len(lines) and (not lines[index].strip() or lines[index].startswith((" ", "\t"))):
                    block.append(lines[index].strip())
                    index += 1
                separator = "\n" if normalized_value.startswith("|") else " "
                meta[normalized_key] = separator.join(part for part in block if part).strip()
                continue
            meta[normalized_key] = normalized_value.strip("'\"")
        index += 1
    return meta, parts[2].strip()


def _is_runmeiju_video_knowledge(meta: dict[str, str]) -> bool:
    return (
        meta.get("type", "").strip().lower() == "machine_generated_knowledge"
        and meta.get("extraction_stage", "").strip().lower() == "second_level"
        and meta.get("domain", "").strip().lower() == "zhuangxiu"
        and is_owned_runmeiju_source_file(meta.get("source_file", ""))
    )


def _parse_tags(meta: dict[str, str], content: str) -> list[str]:
    tags: set[str] = set(TAG_RE.findall(content))
    raw_tags = meta.get("tags", "")
    if raw_tags:
        cleaned = raw_tags.strip().strip("[]")
        for item in re.split(r"[,，\s]+", cleaned):
            tag = item.strip().strip("'\"")
            if tag:
                tags.add(tag)
    for key in ("geo_scope", "public_use"):
        value = meta.get(key, "").strip().lower()
        if value:
            tags.add(f"{key}:{value}")
    if not meta.get("geo_scope", "").strip() and _is_runmeiju_video_knowledge(meta):
        # A second-level extraction can contain brand claims, general knowledge,
        # cases, and copy ideas in the same note. Keep the source note out of
        # publishing scopes; rebuild_geo_evidence_materials splits it into
        # reviewable atomic evidence.
        tags.add("geo_scope:pending")
    return sorted(tags)


def _guess_category(path: Path, meta: dict[str, str]) -> str:
    explicit = meta.get("category") or meta.get("type")
    if explicit:
        return explicit.strip()

    joined = "/".join(path.parts)
    category_hints = {
        "公司资料": ["公司", "品牌", "资料", "profile"],
        "爆款知识点": ["知识", "方法", "趋势", "热点"],
        "框架拆解": ["拆解", "案例", "复盘"],
        "框架库": ["框架", "模板", "结构"],
    }
    for category, hints in category_hints.items():
        if any(hint.lower() in joined.lower() for hint in hints):
            return category
    return "素材"


def _summarize(content: str, max_chars: int = 180) -> str:
    plain = MARKDOWN_NOISE_RE.sub("", content)
    plain = re.sub(r"\s+", " ", plain).strip()
    return plain[:max_chars]


def parse_markdown(path: Path, root: Path) -> ParsedMarkdown:
    content = path.read_text(encoding="utf-8-sig", errors="ignore")
    meta, body = _strip_frontmatter(content)
    heading = HEADING_RE.search(body)
    title = meta.get("title") or (heading.group(1).strip() if heading else path.stem)
    return ParsedMarkdown(
        title=title[:255],
        category=_guess_category(path.relative_to(root), meta),
        tags=_parse_tags(meta, body),
        summary=_summarize(body),
        content=body,
        metadata=meta,
    )


def _chunk_text(text: str, size: int = 900, overlap: int = 120) -> list[str]:
    text = text.strip()
    if not text:
        return []

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(0, end - overlap)
    return chunks


def _default_category_for_source(source: MaterialSource) -> str:
    categories = {
        "framework": "爆款框架库",
        "hot_reference": "爆款文案参考",
        "domain_knowledge": "爆款知识点",
        "cross_domain": "跨领域知识库",
        "reference": "引用资料",
        "raw": "原素材",
    }
    return categories.get(source.source_type, "素材")


def _path_tags(path: Path, root: Path) -> list[str]:
    try:
        relative = path.relative_to(root)
    except ValueError:
        return []

    tags: list[str] = []
    for part in relative.parts[:-1]:
        cleaned = part.strip().strip(".")
        if cleaned and len(cleaned) <= 40:
            tags.append(cleaned)
    return tags


def _tags_with_source(tags: list[str], source: MaterialSource, path: Path) -> str:
    merged = sorted({*tags, *_path_tags(path, source.path), source.label})
    return json.dumps(merged, ensure_ascii=False)


def _heading_sections(content: str, level: int) -> list[tuple[str, str]]:
    marker = "#" * level
    pattern = re.compile(rf"^{re.escape(marker)}\s+(.+?)\s*$", re.MULTILINE)
    matches = list(pattern.finditer(content))
    sections: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
        sections.append((match.group(1).strip(), content[match.end() : end].strip()))
    return sections


def _evidence_title(default_title: str, content: str) -> str:
    candidate = re.search(r"\*\*候选表述\*\*[：:]\s*(.+)", content)
    if candidate:
        return candidate.group(1).strip().rstrip("。")[:255]
    first_line = next((line.strip(" -*") for line in content.splitlines() if line.strip()), "")
    return (default_title or first_line or "待审核证据")[:255]


def _split_evidence_section(
    section_heading: str,
    section_content: str,
    suggested_scope: str,
) -> list[GeoEvidenceDraft]:
    subsections = _heading_sections(section_content, 3)
    drafts: list[GeoEvidenceDraft] = []
    if subsections:
        for heading, content in subsections:
            if not content.strip():
                continue
            drafts.append(
                GeoEvidenceDraft(
                    title=_evidence_title(heading, content),
                    content=content.strip(),
                    suggested_scope=suggested_scope,
                    auto_approved=False,
                    section_heading=section_heading,
                )
            )
        return drafts

    numbered = re.findall(
        r"(?ms)^\s*\d+[.、]\s*(.+?)(?=^\s*\d+[.、]\s*|\Z)",
        section_content,
    )
    for index, content in enumerate(numbered, start=1):
        cleaned = content.strip()
        if not cleaned:
            continue
        drafts.append(
            GeoEvidenceDraft(
                title=_evidence_title(f"{section_heading} {index}", cleaned),
                content=cleaned,
                suggested_scope=suggested_scope,
                auto_approved=False,
                section_heading=section_heading,
            )
        )
    if drafts:
        return drafts

    cleaned = section_content.strip()
    if cleaned:
        drafts.append(
            GeoEvidenceDraft(
                title=_evidence_title(section_heading, cleaned),
                content=cleaned,
                suggested_scope=suggested_scope,
                auto_approved=False,
                section_heading=section_heading,
            )
        )
    return drafts


def _is_high_confidence_renovation_knowledge(material: Material, draft: GeoEvidenceDraft) -> bool:
    metadata = _json_dict(material.metadata_json)
    if metadata.get("prompt_version", "").strip().lower() != "knowledge-extraction-v1":
        return False
    if draft.section_heading.strip() != "装修专业知识":
        return False

    text = f"{draft.title}\n{draft.content}".strip()
    if len(text) < 45:
        return False
    lowered = text.lower()
    if any(alias.lower() in lowered for alias in RUNMEIJU_BRAND_TERMS):
        return False
    risky_context = (
        "本项目",
        "该项目",
        "本案例",
        "视频中",
        "据本素材",
        "客户和团队",
        "保证完美",
        "第一时间解决",
    )
    if any(term in text for term in risky_context):
        return False
    source_bound_context = (
        "\u6765\u6e90",
        "\u89c6\u9891",
        "\u539f\u6587",
        "\u8bc1\u636e",
        "\u951a\u70b9",
        "\u5f53\u524d\u8d44\u6599",
        "\u8f6c\u5199",
        "transcript",
    )
    if any(term in lowered for term in source_bound_context):
        return False
    high_risk_topics = (
        "承重",
        "结构墙",
        "剪力墙",
        "拆墙",
        "砸墙",
        "开洞",
        "燃气",
        "消防",
        "强电",
        "配电",
        "漏电",
        "防水",
        "楼板",
        "地基",
    )
    if any(term in text for term in high_risk_topics):
        return False
    if re.search(
        r"\d+(?:\.\d+)?\s*(?:年|月|天|日|小时|分钟|万元|元|%|平|平方米|㎡|m²|"
        r"米|厘米|毫米|mm|cm|m|次)",
        text,
        flags=re.IGNORECASE,
    ):
        return False
    low_risk_planning_topics = (
        "家庭成员",
        "家庭需求",
        "居住需求",
        "使用习惯",
        "空间",
        "动线",
        "收纳",
        "照明",
        "采光",
        "风格",
        "沟通",
        "预算清单",
    )
    has_planning_topic = any(term in text for term in low_risk_planning_topics)
    has_actionable_wording = any(term in text for term in ("应", "需要", "建议", "可", "宜", "核对", "关注", "判断"))
    return has_planning_topic and has_actionable_wording


def _extract_geo_evidence_drafts(material: Material) -> list[GeoEvidenceDraft]:
    drafts: list[GeoEvidenceDraft] = []
    for heading, section_content in _heading_sections(material.content, 2):
        normalized = re.sub(r"\s+", "", heading)
        if normalized in {"品牌事实候选", "品牌与案例事实"}:
            drafts.extend(_split_evidence_section(heading, section_content, "brand_fact"))
        elif normalized in {"装修专业知识", "可沉淀知识"}:
            drafts.extend(_split_evidence_section(heading, section_content, "renovation_knowledge"))

    scope_indexes: dict[str, int] = {}
    for draft in drafts:
        draft.evidence_index = scope_indexes.get(draft.suggested_scope, 0)
        scope_indexes[draft.suggested_scope] = draft.evidence_index + 1
        if draft.suggested_scope == "renovation_knowledge":
            draft.auto_approved = _is_high_confidence_renovation_knowledge(material, draft)
    return drafts


def _preferred_geo_sources(materials: list[Material]) -> list[Material]:
    grouped: dict[str, list[Material]] = {}
    for material in materials:
        metadata = _json_dict(material.metadata_json)
        source_file = _normalized_path(metadata.get("source_file", ""))
        if not source_file:
            continue
        grouped.setdefault(source_file, []).append(material)

    preferred: list[Material] = []
    for group in grouped.values():
        group.sort(
            key=lambda item: (
                _json_dict(item.metadata_json).get("prompt_version", "") == "knowledge-extraction-v1",
                item.updated_at or datetime.min,
                item.id or 0,
            ),
            reverse=True,
        )
        preferred.append(group[0])
    return preferred


def _derived_evidence_path(source_file: str, draft: GeoEvidenceDraft) -> str:
    source_hash = hashlib.sha256(source_file.encode("utf-8")).hexdigest()[:16]
    return f"generated/geo_evidence/{source_hash}/{draft.suggested_scope}-{draft.evidence_index:04d}.md"


def _evidence_tags(scope: str, public_use: bool, suggested_scope: str, review_status: str) -> str:
    return json.dumps(
        sorted(
            {
                f"geo_scope:{scope}",
                f"public_use:{str(public_use).lower()}",
                f"suggested_scope:{suggested_scope}",
                f"review_status:{review_status}",
            }
        ),
        ensure_ascii=False,
    )


def rebuild_geo_evidence_materials(db: Session) -> GeoEvidenceRebuildResult:
    """Split mixed Runmeiju extraction notes into durable, reviewable evidence rows."""
    source_materials = []
    source_query = db.query(Material).filter(
        Material.is_deleted.is_(False),
        Material.source_key != DERIVED_GEO_SOURCE_KEY,
        func.json_extract(Material.metadata_json, "$.extraction_stage") == "second_level",
        func.json_extract(Material.metadata_json, "$.domain") == "zhuangxiu",
    )
    for material in source_query.all():
        metadata = _json_dict(material.metadata_json)
        if _is_runmeiju_video_knowledge(metadata):
            source_materials.append(material)

    preferred_sources = _preferred_geo_sources(source_materials)
    existing = {
        material.path: material
        for material in (
            db.query(Material)
            .options(selectinload(Material.chunks))
            .filter(Material.source_key == DERIVED_GEO_SOURCE_KEY)
            .all()
        )
    }
    seen_paths: set[str] = set()
    result = GeoEvidenceRebuildResult()

    for source in preferred_sources:
        source_metadata = _json_dict(source.metadata_json)
        source_file = source_metadata.get("source_file", "")
        for draft in _extract_geo_evidence_drafts(source):
            path = _derived_evidence_path(source_file, draft)
            seen_paths.add(path)
            material = existing.get(path)
            previous_metadata = _json_dict(material.metadata_json) if material else {}
            content_hash = hashlib.sha256(draft.content.encode("utf-8")).hexdigest()
            manual_status = previous_metadata.get("review_status") in {"approved", "rejected"}
            content_unchanged = bool(material and material.content_hash == content_hash)
            preserve_manual_review = manual_status and content_unchanged
            preserve_machine_triage = (
                content_unchanged
                and previous_metadata.get("review_status") == "pending"
                and previous_metadata.get("triage_rule")
                == "owner_confirmed_zhuangxiu_content_triage_v1"
            )
            effective_suggested_scope = (
                previous_metadata.get("suggested_scope", draft.suggested_scope)
                if preserve_manual_review or preserve_machine_triage
                else draft.suggested_scope
            )

            if preserve_manual_review and material:
                scope = material_geo_scope(material) or "pending"
                public_use = material_public_use(material)
                review_status = previous_metadata["review_status"]
            elif preserve_machine_triage and material:
                # Keep an earlier automatic *classification* while the source
                # evidence is unchanged. It is still pending and never public.
                scope = material_geo_scope(material) or "pending"
                public_use = False
                review_status = "pending"
            elif draft.suggested_scope == "brand_fact":
                scope = "brand_candidate"
                public_use = False
                review_status = "pending"
            elif draft.auto_approved:
                scope = "renovation_knowledge"
                public_use = False
                review_status = "auto_approved"
            else:
                scope = "pending"
                public_use = False
                review_status = "pending"

            metadata = {
                "derived_geo_evidence": "true",
                "source_material_id": source.id,
                "source_file": source_file,
                "source_prompt_version": source_metadata.get("prompt_version", ""),
                "source_review_status": source_metadata.get("review_status", ""),
                "suggested_scope": effective_suggested_scope,
                "review_status": review_status,
                "auto_approved": str(draft.auto_approved).lower(),
                "section_heading": draft.section_heading,
                "evidence_index": draft.evidence_index,
            }
            if is_owned_runmeiju_source_file(source_file):
                metadata.update(
                    {
                        "brand_attribution": OWNED_RUNMEIJU_BRAND_NAME,
                        "brand_display_name": OWNED_RUNMEIJU_DISPLAY_NAME,
                        "brand_attribution_rule": OWNED_RUNMEIJU_DIRECTORY_RULE,
                        "brand_attribution_scope": OWNED_RUNMEIJU_SOURCE_PREFIX,
                        "brand_attribution_status": "owner_confirmed_company_source_pending_review",
                    }
                )
            for audit_key in ("previous_review_status", "previous_reviewed_at", "review_invalidated_at"):
                if previous_metadata.get(audit_key):
                    metadata[audit_key] = previous_metadata[audit_key]
            if preserve_machine_triage:
                for triage_key in (
                    "triage_rule",
                    "triage_recommendation",
                    "triage_confidence",
                    "triage_action_group",
                    "triage_reasons",
                    "triage_status",
                    "triaged_at",
                ):
                    if triage_key in previous_metadata:
                        metadata[triage_key] = previous_metadata[triage_key]
            if content_unchanged:
                for ai_key in AI_ORGANIZATION_METADATA_KEYS:
                    if ai_key in previous_metadata:
                        metadata[ai_key] = previous_metadata[ai_key]
            if preserve_manual_review and previous_metadata.get("reviewed_at"):
                metadata["reviewed_at"] = previous_metadata["reviewed_at"]
            elif manual_status and not content_unchanged:
                metadata["previous_review_status"] = previous_metadata["review_status"]
                if previous_metadata.get("reviewed_at"):
                    metadata["previous_reviewed_at"] = previous_metadata["reviewed_at"]
                metadata["review_invalidated_at"] = datetime.utcnow().isoformat(timespec="seconds")

            tags = _evidence_tags(scope, public_use, effective_suggested_scope, review_status)
            if not material:
                material = Material(
                    path=path,
                    source_key=DERIVED_GEO_SOURCE_KEY,
                    source_label=DERIVED_GEO_SOURCE_LABEL,
                    source_type=DERIVED_GEO_SOURCE_TYPE,
                    source_priority=110,
                    title=draft.title,
                    category="GEO 证据",
                    tags=tags,
                    summary=_summarize(draft.content),
                    content=draft.content,
                    metadata_json=json.dumps(metadata, ensure_ascii=False, sort_keys=True),
                    content_hash=content_hash,
                    mtime=source.mtime,
                    is_deleted=False,
                )
                db.add(material)
                result.created += 1
            else:
                changed = (
                    material.title != draft.title
                    or material.content != draft.content
                    or material.tags != tags
                    or material.metadata_json != json.dumps(metadata, ensure_ascii=False, sort_keys=True)
                    or material.is_deleted
                )
                material.title = draft.title
                material.category = "GEO 证据"
                material.tags = tags
                material.summary = _summarize(draft.content)
                material.content = draft.content
                material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
                material.content_hash = content_hash
                material.mtime = source.mtime
                material.is_deleted = False
                if changed:
                    material.updated_at = datetime.utcnow()
                    material.chunks.clear()
                    result.updated += 1

            if not material.chunks:
                for index, chunk in enumerate(_chunk_text(draft.content)):
                    material.chunks.append(MaterialChunk(chunk_text=chunk, position=index))

    for path, material in existing.items():
        if path not in seen_paths and not material.is_deleted:
            material.is_deleted = True
            material.updated_at = datetime.utcnow()
            result.deleted += 1

    db.flush()
    return result


def sync_materials(db: Session) -> SyncResult:
    settings = get_settings()
    sources = sorted(settings.material_sources, key=lambda item: item.priority, reverse=True)
    errors: list[str] = []
    seen_paths: set[str] = set()
    scanned_source_keys: set[str] = set()
    created = updated = skipped = 0
    scanned_files = 0

    for source in sources:
        if not source.configured:
            errors.append(f"{source.label}未配置路径: {source.path}")
            continue
        if not source.path.exists():
            errors.append(f"{source.label}路径不存在: {source.path}")
            continue

        scanned_source_keys.add(source.key)
        markdown_files = sorted(source.path.rglob("*.md"))
        scanned_files += len(markdown_files)

        for path in markdown_files:
            try:
                normalized_path = path.resolve().as_posix()
                if normalized_path in seen_paths:
                    skipped += 1
                    continue

                parsed = parse_markdown(path, source.path)
                raw = parsed.content.encode("utf-8")
                content_hash = hashlib.sha256(raw).hexdigest()
                seen_paths.add(normalized_path)
                category = parsed.category if parsed.category != "素材" else _default_category_for_source(source)
                tags_json = _tags_with_source(parsed.tags, source, path)
                metadata_json = json.dumps(parsed.metadata, ensure_ascii=False, sort_keys=True)

                material = db.query(Material).filter(Material.path == normalized_path).first()
                unchanged = (
                    material
                    and material.content_hash == content_hash
                    and material.source_key == source.key
                    and material.source_label == source.label
                    and material.source_type == source.source_type
                    and material.source_priority == source.priority
                    and material.title == parsed.title
                    and material.category == category
                    and material.tags == tags_json
                    and material.summary == parsed.summary
                    and material.metadata_json == metadata_json
                    and not material.is_deleted
                )
                if unchanged:
                    skipped += 1
                    continue

                if not material:
                    material = Material(
                        path=normalized_path,
                        source_key=source.key,
                        source_label=source.label,
                        source_type=source.source_type,
                        source_priority=source.priority,
                        title=parsed.title,
                        category=category,
                        tags=tags_json,
                        summary=parsed.summary,
                        content=parsed.content,
                        metadata_json=metadata_json,
                        content_hash=content_hash,
                        mtime=path.stat().st_mtime,
                    )
                    db.add(material)
                    db.flush()
                    created += 1
                else:
                    material.source_key = source.key
                    material.source_label = source.label
                    material.source_type = source.source_type
                    material.source_priority = source.priority
                    material.title = parsed.title
                    material.category = category
                    material.tags = tags_json
                    material.summary = parsed.summary
                    material.content = parsed.content
                    material.metadata_json = metadata_json
                    material.content_hash = content_hash
                    material.mtime = path.stat().st_mtime
                    material.is_deleted = False
                    material.updated_at = datetime.utcnow()
                    material.chunks.clear()
                    updated += 1

                for index, chunk in enumerate(_chunk_text(parsed.content)):
                    material.chunks.append(MaterialChunk(chunk_text=chunk, position=index))
            except Exception as exc:  # pragma: no cover - surfaced to UI
                errors.append(f"{path}: {exc}")

    deleted = 0
    existing = db.query(Material).filter(Material.is_deleted.is_(False)).all()
    for material in existing:
        if (
            material.source_key in scanned_source_keys
            and material.path not in seen_paths
            and Path(material.path).suffix.lower() == ".md"
        ):
            material.is_deleted = True
            material.updated_at = datetime.utcnow()
            deleted += 1

    db.flush()
    evidence_result = rebuild_geo_evidence_materials(db)
    # Company video material is still attributed and classified, but it is now
    # kept as review-only candidate evidence. A raw transcript cannot promote
    # itself into a public company fact or case.
    from app.services.brand_fact_triage_service import (
        apply_company_source_content_triage,
        apply_owned_directory_company_attribution,
        demote_legacy_auto_promoted_company_source_facts,
    )

    apply_owned_directory_company_attribution(db)
    apply_company_source_content_triage(db)
    demote_legacy_auto_promoted_company_source_facts(db)
    created += evidence_result.created
    updated += evidence_result.updated
    deleted += evidence_result.deleted
    db.commit()
    return SyncResult(
        scanned_files=scanned_files,
        created=created,
        updated=updated,
        skipped=skipped,
        deleted=deleted,
        errors=errors,
    )


def search_materials(
    db: Session,
    query: str = "",
    category: str = "",
    source_type: str = "",
    limit: int = 12,
) -> list[Material]:
    result = search_materials_with_total(db, query=query, category=category, source_type=source_type, limit=limit)
    return [match.material for match in result.matches]


def search_materials_with_total(
    db: Session,
    query: str = "",
    category: str = "",
    source_type: str = "",
    limit: int = 12,
) -> MaterialSearchResult:
    stmt = db.query(Material).filter(Material.is_deleted.is_(False))
    if category:
        stmt = stmt.filter(Material.category == category)
    if source_type:
        stmt = stmt.filter(Material.source_type == source_type)

    terms = _query_terms(query)
    if terms:
        clauses = []
        for term in terms:
            like = f"%{term}%"
            clauses.extend(
                [
                    Material.title.like(like),
                    Material.summary.like(like),
                    Material.content.like(like),
                    Material.tags.like(like),
                ]
            )
        stmt = stmt.filter(or_(*clauses))

    candidates = stmt.all()
    matches: list[MaterialMatch] = []
    for material in candidates:
        if not is_copywriting_eligible_material(material):
            continue

        if terms:
            score, reason = _score_material_relevance(material, query)
            if score <= 0:
                continue
            matches.append(MaterialMatch(material=material, score=score, reason=reason))
        else:
            matches.append(MaterialMatch(material=material))

    if terms:
        matches.sort(
            key=lambda match: (
                match.score,
                match.material.source_priority,
                match.material.updated_at or datetime.min,
            ),
            reverse=True,
        )
    else:
        matches.sort(
            key=lambda match: (
                match.material.source_priority,
                match.material.updated_at or datetime.min,
            ),
            reverse=True,
        )

    matches = _dedupe_matches(matches)
    return MaterialSearchResult(matches=matches[:limit], total=len(matches))


def get_materials_by_ids(db: Session, ids: list[int], limit: int = 8) -> list[Material]:
    if not ids:
        return []
    materials = (
        db.query(Material)
        .filter(Material.id.in_(ids), Material.is_deleted.is_(False))
        .limit(limit)
        .all()
    )
    return [item for item in materials if is_copywriting_eligible_material(item)][:limit]


def _is_runmeiju_material(material: Material, metadata: dict[str, str] | None = None) -> bool:
    if material.is_deleted:
        return False
    # Brand evidence must belong to the file identity, not a passing mention in
    # a knowledge map or a generic article body.
    metadata = metadata if metadata is not None else _json_dict(material.metadata_json)
    identity = " ".join(
        (material.path, Path(material.path).stem, material.title, _user_tag_text(material), metadata.get("source_file", ""))
    ).lower()
    has_brand_evidence = any(term.lower() in identity for term in RUNMEIJU_BRAND_TERMS)
    has_owned_company_source = is_owned_runmeiju_source_file(metadata.get("source_file", ""))
    return (has_brand_evidence or has_owned_company_source) and is_publishable_material(material)


def is_brand_fact_material(material: Material) -> bool:
    """Brand claims require explicit scope, public permission, and brand identity."""
    return (
        _is_runmeiju_material(material)
        and material_geo_scope(material) == "brand_fact"
        and material_public_use(material)
    )


FORMAL_GEO_FACT_TYPES = frozenset({"geo_brand_fact"})
FORMAL_GEO_FACT_STATUSES = frozenset({"approved", "approved_with_narrowed_claim", "approved_time_sensitive"})
FORMAL_GEO_CASE_TYPES = frozenset({"geo_case"})
FORMAL_GEO_CASE_STATUSES = frozenset({"approved"})
FORMAL_GEO_CONFLICT_RISKS = frozenset({"none", "resolved", "time_sensitive"})


def _is_owner_confirmed(metadata: dict[str, str]) -> bool:
    return metadata.get("verification_level", "").startswith("owner_confirmed")


def _has_formal_evidence_reference(metadata: dict[str, str]) -> bool:
    return any(
        str(metadata.get(field, "")).strip()
        for field in ("source_file", "source_note", "source_excerpt")
    )


def is_geo_article_brand_fact_material(material: Material) -> bool:
    """Only formal, owner-confirmed fact cards can support a company conclusion.

    The older ``geo_evidence`` rows are transcript-derived review candidates.
    They may help an editor investigate a source, but they must never be used
    as public GEO article evidence.
    """

    metadata = _json_dict(material.metadata_json)
    return (
        _is_runmeiju_material(material, metadata)
        and material.source_key != DERIVED_GEO_SOURCE_KEY
        and material_geo_scope(material) == "brand_fact"
        and material_public_use(material)
        and metadata.get("type") in FORMAL_GEO_FACT_TYPES
        and metadata.get("status") in FORMAL_GEO_FACT_STATUSES
        and _is_owner_confirmed(metadata)
        and _has_formal_evidence_reference(metadata)
        and metadata.get("conflict_risk", "none") in FORMAL_GEO_CONFLICT_RISKS
        and bool(metadata.get("allowed_claim", "").strip())
    )


def is_geo_article_case_material(material: Material) -> bool:
    """A public case requires an explicit public-video confirmation, not a claim."""

    metadata = _json_dict(material.metadata_json)
    return (
        _is_runmeiju_material(material, metadata)
        and material.source_key != DERIVED_GEO_SOURCE_KEY
        and material_geo_scope(material) == "brand_fact"
        and material_public_use(material)
        and metadata.get("type") in FORMAL_GEO_CASE_TYPES
        and metadata.get("status") in FORMAL_GEO_CASE_STATUSES
        and metadata.get("verification_level") == "owner_confirmed_and_public_video"
        and _has_formal_evidence_reference(metadata)
        and metadata.get("conflict_risk", "none") == "none"
        and bool(metadata.get("project_reference", "").strip())
    )


def is_geo_article_evidence_material(material: Material) -> bool:
    return is_geo_article_brand_fact_material(material) or is_geo_article_case_material(material)


def is_brand_candidate_material(
    material: Material,
    metadata: dict[str, str] | None = None,
) -> bool:
    """Machine-extracted brand material is reviewable, but not publishable evidence."""
    return (
        _is_runmeiju_material(material, metadata)
        and material_geo_scope(material) == "brand_candidate"
        and not material_public_use(material)
    )


def is_renovation_knowledge_material(material: Material) -> bool:
    """General renovation knowledge may explain a topic but never prove a brand claim."""
    return (
        not material.is_deleted
        and is_publishable_material(material)
        and material_geo_scope(material) == "renovation_knowledge"
    )


def is_copywriting_eligible_material(material: Material) -> bool:
    """Keep review-only GEO rows out of generic copy generation."""
    if not is_publishable_material(material):
        return False
    if material.source_key != DERIVED_GEO_SOURCE_KEY:
        return True

    metadata = _json_dict(material.metadata_json)
    if metadata.get("review_status") not in {"approved", "auto_approved"}:
        return False
    return is_brand_fact_material(material) or is_renovation_knowledge_material(material)


def _normalize_relevance_score(raw_score: int) -> int:
    if raw_score <= 0:
        return 0
    return min(100, round(100 * raw_score / (raw_score + 180)))


def search_runmeiju_materials(db: Session, query: str, limit: int = 5) -> MaterialSearchResult:
    """Search only files with explicit Runmeiju brand evidence in the shared vault."""
    stmt = db.query(Material).filter(Material.is_deleted.is_(False))
    terms = _query_terms(query)
    if terms:
        clauses = []
        for term in terms:
            like = f"%{term}%"
            clauses.extend((Material.title.like(like), Material.summary.like(like), Material.content.like(like), Material.tags.like(like)))
        stmt = stmt.filter(or_(*clauses))

    matches: list[MaterialMatch] = []
    for material in stmt.all():
        if not _is_runmeiju_material(material):
            continue
        raw_score, reason = _score_material_relevance(material, query)
        if terms and raw_score <= 0:
            continue
        matches.append(MaterialMatch(material, _normalize_relevance_score(raw_score), reason))
    matches.sort(key=lambda match: (match.score, match.material.updated_at or datetime.min), reverse=True)
    matches = _dedupe_matches(matches)
    return MaterialSearchResult(matches=matches[:limit], total=len(matches))


def _candidate_query_terms(query: str) -> list[str]:
    terms = _query_terms(query)
    normalized = query.strip().lower()
    for label, expansions in BRAND_CANDIDATE_QUERY_EXPANSIONS.items():
        if label in normalized:
            terms.extend(expansions)
    for label, expansions in GEO_QUERY_CONCEPT_EXPANSIONS.items():
        if label in normalized:
            terms.extend(expansions)
    for label, expansions in GEO_INTENT_QUERY_EXPANSIONS.items():
        if label in normalized:
            terms.extend(expansions)
    return list(dict.fromkeys(term.lower() for term in terms if term))


def _specific_geo_query_terms(query: str) -> list[str]:
    generic = {
        "装修",
        "装修设计",
        "装修避坑",
        "设计",
        "施工",
        "知识",
        "长春装修",
        *BRAND_CANDIDATE_QUERY_EXPANSIONS.keys(),
    }
    question_wording = ("怎么", "什么", "哪些", "如何", "为什么", "是否", "应该", "先看")
    terms = [
        term
        for term in _query_terms(query)
        if " " not in term
        and 2 <= len(term) <= 12
        and re.search(r"[\u4e00-\u9fff]", term)
        and term not in generic
        and not any(word in term for word in question_wording)
        and not any(alias.lower() in term for alias in RUNMEIJU_BRAND_TERMS)
    ]
    normalized = query.strip().lower()
    for label, expansions in GEO_QUERY_CONCEPT_EXPANSIONS.items():
        if label in normalized:
            terms.extend(expansions)
    for label, expansions in GEO_INTENT_QUERY_EXPANSIONS.items():
        if label in normalized:
            terms.extend(expansions)
    return list(dict.fromkeys(terms))


def _material_hits_terms(material: Material, terms: list[str]) -> bool:
    if not terms:
        return True
    text = "\n".join((material.title, material.summary, material.content, _user_tag_text(material))).lower()
    return any(term in text for term in terms)


def _sql_terms_clause(terms: list[str]):
    clauses = []
    for term in terms:
        like = f"%{term}%"
        clauses.extend(
            (
                Material.title.like(like),
                Material.summary.like(like),
                Material.content.like(like),
                Material.tags.like(like),
            )
        )
    return or_(*clauses) if clauses else literal(True)


def _brand_candidate_source_key(material: Material, metadata: dict[str, str] | None = None) -> str:
    if material.source_key == DERIVED_GEO_SOURCE_KEY:
        return material.path.lower()
    metadata = metadata if metadata is not None else _json_dict(material.metadata_json)
    source_file = _normalized_path(metadata.get("source_file", ""))
    return source_file or material.path.lower()


def search_brand_candidate_materials(db: Session, query: str, limit: int = 5) -> MaterialSearchResult:
    """Find atomic brand-fact suggestions; legacy whole-note candidates remain deduped."""
    terms = _candidate_query_terms(query)
    specific_terms = _specific_geo_query_terms(query)
    matches: list[MaterialMatch] = []
    source_keys: dict[int, str] = {}
    catalog_sources: set[str] = set()
    candidates = (
        db.query(Material)
        .filter(
            Material.is_deleted.is_(False),
            Material.tags.like(f"%{GEO_SCOPE_TAG}brand_candidate%"),
        )
        .all()
    )
    for material in candidates:
        metadata = _json_dict(material.metadata_json)
        if not is_brand_candidate_material(material, metadata):
            continue
        source_key = _brand_candidate_source_key(material, metadata)
        source_keys[id(material)] = source_key
        catalog_sources.add(source_key)
        if specific_terms and not _material_hits_terms(material, specific_terms):
            continue
        raw_score, reason = _score_material_relevance_terms(material, terms)
        if terms and raw_score <= 0:
            continue
        matches.append(
            MaterialMatch(
                material,
                _normalize_relevance_score(raw_score),
                f"品牌候选：{reason or f'来自{BRAND_NAME}短视频知识'}",
            )
        )

    matches.sort(
        key=lambda match: (match.score, match.material.updated_at or datetime.min, match.material.id or 0),
        reverse=True,
    )
    deduped = _dedupe_matches(matches, key=lambda material: source_keys[id(material)])
    return MaterialSearchResult(
        matches=deduped[:limit],
        total=len(deduped),
        catalog_total=len(catalog_sources),
    )


def is_review_pending_material(material: Material) -> bool:
    if material.is_deleted or material.source_key != DERIVED_GEO_SOURCE_KEY:
        return False
    metadata = _json_dict(material.metadata_json)
    return (
        metadata.get("review_status") == "pending"
        and metadata.get("suggested_scope") in {"brand_fact", "renovation_knowledge"}
        and material_geo_scope(material) in {"brand_candidate", "pending"}
    )


def _search_predicate_materials(
    db: Session,
    query: str,
    predicate: Callable[[Material], bool],
    limit: int,
    reason_prefix: str = "",
    scopes: tuple[str, ...] = (),
) -> MaterialSearchResult:
    stmt = db.query(Material).filter(Material.is_deleted.is_(False))
    if scopes:
        stmt = stmt.filter(
            or_(*(Material.tags.like(f"%{GEO_SCOPE_TAG}{scope}%") for scope in scopes))
        )
    if predicate is is_brand_fact_material:
        stmt = stmt.filter(Material.tags.like(f"%{PUBLIC_USE_TAG}true%"))
        identity_clauses = []
        for alias in RUNMEIJU_BRAND_TERMS:
            like = f"%{alias}%"
            identity_clauses.extend(
                (
                    Material.path.like(like),
                    Material.title.like(like),
                    Material.tags.like(like),
                    Material.metadata_json.like(like),
                )
            )
        stmt = stmt.filter(or_(*identity_clauses))
    elif predicate in {
        is_geo_article_evidence_material,
        is_geo_article_brand_fact_material,
        is_geo_article_case_material,
    }:
        # Filter at SQL level before the scoring window so thousands of legacy
        # transcript candidates cannot crowd formal cards out of search results.
        formal_types = (
            ("geo_brand_fact",)
            if predicate is is_geo_article_brand_fact_material
            else (("geo_case",) if predicate is is_geo_article_case_material else ("geo_brand_fact", "geo_case"))
        )
        stmt = stmt.filter(
            Material.source_key != DERIVED_GEO_SOURCE_KEY,
            Material.tags.like(f"%{PUBLIC_USE_TAG}true%"),
            func.json_extract(Material.metadata_json, "$.type").in_(formal_types),
        )
    elif predicate is is_review_pending_material:
        stmt = stmt.filter(
            Material.source_key == DERIVED_GEO_SOURCE_KEY,
            func.json_extract(Material.metadata_json, "$.review_status") == "pending",
            func.json_extract(Material.metadata_json, "$.suggested_scope").in_(
                ("brand_fact", "renovation_knowledge")
            ),
        )

    catalog_total = stmt.count()
    terms = _candidate_query_terms(query)
    specific_terms = _specific_geo_query_terms(query)
    matched_stmt = stmt
    filter_terms = specific_terms or terms
    # A GEO article needs the complete formal evidence set.  A natural search
    # question such as “装修公司怎么选” need not repeat the wording in each
    # fact card, so filtering it here would incorrectly return no cards.
    strict_evidence_catalog = predicate in {
        is_geo_article_evidence_material,
        is_geo_article_brand_fact_material,
        is_geo_article_case_material,
    }
    if filter_terms and not strict_evidence_catalog:
        matched_stmt = matched_stmt.filter(_sql_terms_clause(filter_terms))
    matched_total = matched_stmt.count()
    matched_stmt = matched_stmt.order_by(Material.updated_at.desc(), Material.id.desc())

    matches: list[MaterialMatch] = []
    scoring_window = max(limit * 100, 200)
    for material in matched_stmt.limit(scoring_window).all():
        if not predicate(material):
            continue
        raw_score, reason = _score_material_relevance_terms(material, terms)
        if terms and raw_score <= 0 and not strict_evidence_catalog:
            continue
        prefix = f"{reason_prefix}：" if reason_prefix else ""
        matches.append(
            MaterialMatch(
                material,
                _normalize_relevance_score(raw_score),
                f"{prefix}{reason or '已按 GEO 分类纳入'}",
            )
        )
    matches.sort(
        key=lambda item: (item.score, item.material.updated_at or datetime.min, item.material.id or 0),
        reverse=True,
    )
    deduped = _dedupe_matches(matches, key=lambda material: material.path.lower())
    return MaterialSearchResult(
        matches=deduped[:limit],
        total=matched_total,
        catalog_total=catalog_total,
    )


def search_geo_scope_materials(
    db: Session,
    query: str,
    predicate: Callable[[Material], bool],
    limit: int = 5,
) -> MaterialSearchResult:
    scopes = {
        is_brand_fact_material: ("brand_fact",),
        is_geo_article_evidence_material: ("brand_fact",),
        is_geo_article_brand_fact_material: ("brand_fact",),
        is_geo_article_case_material: ("brand_fact",),
        is_renovation_knowledge_material: ("renovation_knowledge",),
    }.get(predicate, ())
    return _search_predicate_materials(db, query, predicate, limit, scopes=scopes)


def search_geo_article_evidence_materials(
    db: Session,
    query: str,
    limit: int = 30,
) -> MaterialSearchResult:
    return search_geo_scope_materials(db, query, is_geo_article_evidence_material, limit)


def search_review_materials(db: Session, query: str, limit: int = 8) -> MaterialSearchResult:
    return _search_predicate_materials(
        db,
        query,
        is_review_pending_material,
        limit,
        "待审核",
        ("brand_candidate", "pending"),
    )


def review_geo_evidence_material(
    db: Session,
    material_id: int,
    action: str,
    *,
    commit: bool = True,
) -> Material:
    if action not in GEO_REVIEW_ACTIONS:
        raise ValueError(f"Unsupported review action: {action}")
    material = db.get(Material, material_id)
    if not material or material.is_deleted:
        raise LookupError(f"Evidence material not found: {material_id}")
    metadata = _json_dict(material.metadata_json)
    if material.source_key != DERIVED_GEO_SOURCE_KEY or metadata.get("derived_geo_evidence") != "true":
        raise ValueError("Only derived GEO evidence can be reviewed.")

    suggested_scope = metadata.get("suggested_scope", "")
    if action == "approve_brand_fact":
        if suggested_scope != "brand_fact":
            raise ValueError("Only a brand-fact suggestion can be approved as a brand fact.")
        scope = "brand_fact"
        public_use = True
        review_status = "approved"
    elif action == "approve_renovation_knowledge":
        scope = "renovation_knowledge"
        public_use = False
        review_status = "approved"
        metadata["suggested_scope"] = "renovation_knowledge"
        suggested_scope = "renovation_knowledge"
    else:
        scope = "pending"
        public_use = False
        review_status = "rejected"

    metadata["review_status"] = review_status
    metadata["reviewed_at"] = datetime.utcnow().isoformat(timespec="seconds")
    material.tags = _evidence_tags(scope, public_use, suggested_scope, review_status)
    material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
    material.updated_at = datetime.utcnow()
    if commit:
        db.commit()
        db.refresh(material)
    return material


def get_runmeiju_context_materials(db: Session, query: str, material_ids: list[int], limit: int = 5) -> list[Material]:
    if material_ids:
        selected = (
            db.query(Material)
            .filter(Material.id.in_(material_ids), Material.is_deleted.is_(False))
            .limit(limit)
            .all()
        )
        return [item for item in selected if _is_runmeiju_material(item)][:limit]
    return [match.material for match in search_runmeiju_materials(db, query, limit).matches]


def _search_geo_scope(db: Session, query: str, predicate, limit: int = 5) -> list[Material]:
    result = search_geo_scope_materials(db, query, predicate, limit)
    return [match.material for match in result.matches]


def get_geo_context_materials(
    db: Session,
    query: str,
    brand_ids: list[int],
    knowledge_ids: list[int],
    limit: int = 5,
) -> GeoMaterialContext:
    selected_ids = list(dict.fromkeys([*brand_ids, *knowledge_ids]))
    selected = (
        db.query(Material).filter(Material.id.in_(selected_ids), Material.is_deleted.is_(False)).all()
        if selected_ids
        else []
    )
    selected_by_id = {item.id: item for item in selected}

    brand_facts = [selected_by_id[item_id] for item_id in brand_ids if item_id in selected_by_id and is_brand_fact_material(selected_by_id[item_id])][:limit]
    renovation_knowledge = [selected_by_id[item_id] for item_id in knowledge_ids if item_id in selected_by_id and is_renovation_knowledge_material(selected_by_id[item_id])][:limit]

    if not brand_ids:
        brand_facts = _search_geo_scope(db, query, is_brand_fact_material, limit)
    if not knowledge_ids:
        renovation_knowledge = _search_geo_scope(db, query, is_renovation_knowledge_material, limit)

    used_ids = {item.id for item in [*brand_facts, *renovation_knowledge]}
    blocked = [item for item in selected if item.id not in used_ids][:limit]
    return GeoMaterialContext(brand_facts=brand_facts, renovation_knowledge=renovation_knowledge, blocked=blocked)


def get_geo_article_context_materials(
    db: Session,
    query: str,
    brand_ids: list[int],
    knowledge_ids: list[int],
    limit: int = 30,
) -> GeoArticleMaterialContext:
    selected_ids = list(dict.fromkeys([*brand_ids, *knowledge_ids]))
    selected = (
        db.query(Material).filter(Material.id.in_(selected_ids), Material.is_deleted.is_(False)).all()
        if selected_ids
        else []
    )
    selected_by_id = {item.id: item for item in selected}
    evidence = [
        selected_by_id[item_id]
        for item_id in brand_ids
        if item_id in selected_by_id and is_geo_article_evidence_material(selected_by_id[item_id])
    ]
    if not brand_ids:
        # Search formal facts and formal cases independently. A large fact-card
        # catalog must not consume the shared result limit and starve cases out
        # of the generated article. Pull a wider case-evidence pool because
        # several atomic cards from one source may need to be merged into one
        # article-ready story dossier before the writer sees them.
        brand_facts = _search_geo_scope(db, query, is_geo_article_brand_fact_material, limit)
        case_pool_limit = min(max(limit * 2, 60), 120)
        cases = _search_geo_scope(db, query, is_geo_article_case_material, case_pool_limit)
    else:
        brand_facts = [item for item in evidence if is_geo_article_brand_fact_material(item)][:limit]
        cases = [item for item in evidence if is_geo_article_case_material(item)][:limit]
        # A case card is atomic evidence, not a complete story. If an editor
        # manually selects one card, bring in the other approved cards from the
        # same story/source so the writer still receives the whole dossier.
        selected_case_metadata = [_json_dict(item.metadata_json) for item in cases]
        story_keys = {
            metadata.get("case_story_key", "").strip()
            for metadata in selected_case_metadata
            if metadata.get("case_story_key", "").strip()
        }
        source_files = {
            metadata.get("source_file", "").strip()
            for metadata in selected_case_metadata
            if metadata.get("source_file", "").strip()
        }
        sibling_clauses = []
        if story_keys:
            sibling_clauses.append(func.json_extract(Material.metadata_json, "$.case_story_key").in_(story_keys))
        if source_files:
            sibling_clauses.append(func.json_extract(Material.metadata_json, "$.source_file").in_(source_files))
        if sibling_clauses:
            sibling_candidates = (
                db.query(Material)
                .filter(
                    Material.is_deleted.is_(False),
                    Material.source_key != DERIVED_GEO_SOURCE_KEY,
                    Material.tags.like(f"%{PUBLIC_USE_TAG}true%"),
                    func.json_extract(Material.metadata_json, "$.type") == "geo_case",
                    or_(*sibling_clauses),
                )
                .order_by(Material.updated_at.desc(), Material.id.desc())
                .limit(min(max(limit * 2, 60), 120))
                .all()
            )
            seen_case_ids = {item.id for item in cases}
            cases.extend(
                item
                for item in sibling_candidates
                if item.id not in seen_case_ids and is_geo_article_case_material(item)
            )
    renovation_knowledge = [
        selected_by_id[item_id]
        for item_id in knowledge_ids
        if item_id in selected_by_id and is_renovation_knowledge_material(selected_by_id[item_id])
    ][:limit]
    if not knowledge_ids:
        renovation_knowledge = _search_geo_scope(db, query, is_renovation_knowledge_material, min(limit, 12))
    case_source_files = {
        _json_dict(item.metadata_json).get("source_file", "").strip()
        for item in cases
        if is_owned_runmeiju_source_file(_json_dict(item.metadata_json).get("source_file", ""))
    }
    case_source_files.discard("")
    case_source_materials = (
        db.query(Material)
        .filter(
            Material.is_deleted.is_(False),
            func.json_extract(Material.metadata_json, "$.type") == "source_summary",
            func.json_extract(Material.metadata_json, "$.source_file").in_(case_source_files),
        )
        .order_by(Material.updated_at.desc(), Material.id.desc())
        .all()
        if case_source_files
        else []
    )
    used_ids = {item.id for item in [*brand_facts, *cases, *renovation_knowledge]}
    blocked = [item for item in selected if item.id not in used_ids][:limit]
    return GeoArticleMaterialContext(
        brand_facts=brand_facts,
        cases=cases,
        case_source_materials=case_source_materials,
        renovation_knowledge=renovation_knowledge,
        blocked=blocked,
    )


def get_geo_article_evidence_inventory(db: Session) -> GeoArticleEvidenceInventory:
    fact_cards_total = fact_cards_public = case_cards_total = case_cards_public = legacy_candidate_rows_blocked = 0
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        metadata = _json_dict(material.metadata_json)
        normalized_path = _normalized_path(material.path)
        material_type = metadata.get("type", "")
        if "/geo-facts/" in normalized_path and material_type in {"geo_brand_fact", "geo_brand_fact_candidate"}:
            fact_cards_total += 1
            if is_geo_article_brand_fact_material(material):
                fact_cards_public += 1
        elif "/cases/" in normalized_path and material_type in {"geo_case", "geo_case_candidate"}:
            case_cards_total += 1
            if is_geo_article_case_material(material):
                case_cards_public += 1
        if (
            material.source_key == DERIVED_GEO_SOURCE_KEY
            and material_geo_scope(material) == "brand_fact"
            and material_public_use(material)
            and not is_geo_article_evidence_material(material)
        ):
            legacy_candidate_rows_blocked += 1
    return GeoArticleEvidenceInventory(
        fact_cards_total=fact_cards_total,
        fact_cards_public=fact_cards_public,
        case_cards_total=case_cards_total,
        case_cards_public=case_cards_public,
        legacy_candidate_rows_blocked=legacy_candidate_rows_blocked,
    )


AUTO_CONTEXT_MATERIAL_LIMIT = 5


def get_context_materials(db: Session, topic: str, material_ids: list[int], search_query: str | None = None) -> list[Material]:
    selected = get_materials_by_ids(db, material_ids)
    if selected:
        return selected

    materials = search_materials(db, query=search_query or topic, limit=AUTO_CONTEXT_MATERIAL_LIMIT)
    if materials:
        return materials[:AUTO_CONTEXT_MATERIAL_LIMIT]
    return search_materials(db, limit=AUTO_CONTEXT_MATERIAL_LIMIT)
