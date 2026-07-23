from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import MaterialSource, get_settings
from app.models import Material, MaterialChunk
from app.schemas import MaterialOut, SyncResult


TAG_RE = re.compile(r"#([\w\u4e00-\u9fff-]+)")
HEADING_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
MARKDOWN_NOISE_RE = re.compile(r"[#>*_`\-\[\]\(\)]")
QUERY_SPLIT_RE = re.compile(r"[\s,，、;；|/]+")
TAG_SPACE_RE = re.compile(r"\s+")
DIRECTORY_INDEX_SLUGS = frozenset({"tools", "sources", "questions", "people"})
DIRECTORY_INDEX_FILENAMES = frozenset({"index.md", "_index.md"})
RUNMEIJU_BRAND_TERMS = ("长春润美居装饰", "润美居装饰", "润美居")
GEO_SCOPE_TAG = "geo_scope:"
PUBLIC_USE_TAG = "public_use:"


@dataclass
class ParsedMarkdown:
    title: str
    category: str
    tags: list[str]
    summary: str
    content: str


@dataclass
class MaterialMatch:
    material: Material
    score: int = 0
    reason: str = ""


@dataclass
class MaterialSearchResult:
    matches: list[MaterialMatch]
    total: int


@dataclass
class GeoMaterialContext:
    brand_facts: list[Material]
    renovation_knowledge: list[Material]
    blocked: list[Material]


def _json_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    except json.JSONDecodeError:
        pass
    return []


def material_to_out(material: Material, match_score: int = 0, match_reason: str = "") -> MaterialOut:
    heat_seed = int(material.content_hash[:2], 16) if material.content_hash else 80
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
        geo_scope=(material_geo_scope(material) if material_geo_scope(material) in {"brand_fact", "renovation_knowledge", "pending"} else "unclassified"),
        public_use=material_public_use(material),
    )


def _normalized_path_parts(path: str) -> list[str]:
    return [part.strip().lower() for part in path.replace("\\", "/").split("/") if part.strip()]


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


def _dedupe_matches(matches: list[MaterialMatch]) -> list[MaterialMatch]:
    deduped: list[MaterialMatch] = []
    seen: set[str] = set()
    for match in matches:
        key = re.sub(r"\s+", "", match.material.title.strip().lower())
        if not key:
            key = match.material.path.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(match)
    return deduped


def _strip_frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text

    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    meta: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            meta[key.strip().lower()] = value.strip()
    return meta, parts[2].strip()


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

                material = db.query(Material).filter(Material.path == normalized_path).first()
                unchanged = (
                    material
                    and material.content_hash == content_hash
                    and material.source_key == source.key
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
                        tags=_tags_with_source(parsed.tags, source, path),
                        summary=parsed.summary,
                        content=parsed.content,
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
                    material.tags = _tags_with_source(parsed.tags, source, path)
                    material.summary = parsed.summary
                    material.content = parsed.content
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
        if not is_publishable_material(material):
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
    return [item for item in materials if is_publishable_material(item)][:limit]


def _is_runmeiju_material(material: Material) -> bool:
    if material.is_deleted:
        return False
    # Brand evidence must belong to the file identity, not a passing mention in
    # a knowledge map or a generic article body.
    identity = " ".join((Path(material.path).stem, material.title, _user_tag_text(material))).lower()
    has_brand_evidence = any(term.lower() in identity for term in RUNMEIJU_BRAND_TERMS)
    return has_brand_evidence and is_publishable_material(material)


def is_brand_fact_material(material: Material) -> bool:
    """Brand claims require explicit scope, public permission, and brand identity."""
    return (
        _is_runmeiju_material(material)
        and material_geo_scope(material) == "brand_fact"
        and material_public_use(material)
    )


def is_renovation_knowledge_material(material: Material) -> bool:
    """General renovation knowledge may explain a topic but never prove a brand claim."""
    return (
        not material.is_deleted
        and is_publishable_material(material)
        and material_geo_scope(material) == "renovation_knowledge"
    )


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
    matches: list[MaterialMatch] = []
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        if not predicate(material):
            continue
        raw_score, reason = _score_material_relevance(material, query)
        if query.strip() and raw_score <= 0:
            continue
        matches.append(MaterialMatch(material, _normalize_relevance_score(raw_score), reason or "已按 GEO 分类纳入"))
    matches.sort(key=lambda item: (item.score, item.material.updated_at or datetime.min), reverse=True)
    return [match.material for match in _dedupe_matches(matches)[:limit]]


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


AUTO_CONTEXT_MATERIAL_LIMIT = 5


def get_context_materials(db: Session, topic: str, material_ids: list[int], search_query: str | None = None) -> list[Material]:
    selected = get_materials_by_ids(db, material_ids)
    if selected:
        return selected

    materials = search_materials(db, query=search_query or topic, limit=AUTO_CONTEXT_MATERIAL_LIMIT)
    if materials:
        return materials[:AUTO_CONTEXT_MATERIAL_LIMIT]
    return search_materials(db, limit=AUTO_CONTEXT_MATERIAL_LIMIT)
