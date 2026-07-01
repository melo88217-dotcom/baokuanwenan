from __future__ import annotations

import re
import random
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import MaterialSource, get_settings
from app.models import Material
from app.schemas import CopyGenerateRequest, FrameworkExtractRequest, FrameworkExtractResult, FrameworkStep
from app.services.llm_service import extract_framework
from app.services.material_service import (
    get_context_materials,
    get_materials_by_ids,
    is_publishable_material,
    material_to_out,
    search_materials,
    search_materials_with_total,
    sync_materials,
)


ILLEGAL_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
SPACE_RE = re.compile(r"\s+")


def _framework_source() -> MaterialSource:
    settings = get_settings()
    for source in settings.material_sources:
        if source.source_type == "framework":
            return source
    raise RuntimeError("未配置爆款框架库路径")


def _reference_context_materials(db: Session, payload: FrameworkExtractRequest, search_query: str | None) -> list[Material]:
    if payload.material_ids:
        return get_context_materials(db, payload.topic, payload.material_ids, search_query)

    if payload.use_reference_library:
        references = search_materials(
            db,
            query=search_query or payload.topic,
            source_type="hot_reference",
            limit=8,
        )
        if references:
            return references

        references = search_materials(db, source_type="hot_reference", limit=8)
        if references:
            return references

    return get_context_materials(db, payload.topic, payload.material_ids, search_query)


def _dedupe_materials(materials: list[Material]) -> list[Material]:
    deduped: list[Material] = []
    seen: set[int] = set()
    for material in materials:
        if material.id in seen:
            continue
        seen.add(material.id)
        deduped.append(material)
    return deduped


def list_frameworks(db: Session, query: str = "", limit: int = 50):
    return search_materials_with_total(db, query=query, source_type="framework", limit=limit)


def resolve_generation_frameworks(
    db: Session,
    payload: CopyGenerateRequest,
    search_query: str | None = None,
) -> list[Material]:
    mode = payload.framework_mode
    if mode == "none":
        return []

    if mode == "manual":
        if not payload.framework_id:
            return []
        return get_materials_by_ids(db, [payload.framework_id], limit=1)

    if mode == "random":
        candidates = [
            material
            for material in db.query(Material)
            .filter(Material.source_type == "framework", Material.is_deleted.is_(False))
            .all()
            if is_publishable_material(material)
        ]
        return [random.choice(candidates)] if candidates else []

    frameworks = search_materials(
        db,
        query=search_query or payload.topic,
        source_type="framework",
        limit=3,
    )
    if frameworks:
        return frameworks[:1]

    return search_materials(db, source_type="framework", limit=1)


def _safe_filename(title: str) -> str:
    cleaned = ILLEGAL_FILENAME_RE.sub("-", title).strip(" .-")
    cleaned = SPACE_RE.sub("-", cleaned)
    return (cleaned[:72].strip(" .-") or f"framework-{datetime.utcnow():%Y%m%d%H%M%S}")


def _unique_markdown_path(root: Path, title: str) -> Path:
    base_name = _safe_filename(title)
    candidate = root / f"{base_name}.md"
    if not candidate.exists():
        return candidate

    stamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    return root / f"{base_name}-{stamp}.md"


def _frontmatter_list(values: list[str]) -> str:
    cleaned = [value.replace("[", "").replace("]", "").replace(",", "，").strip() for value in values if value.strip()]
    return "[" + ", ".join(cleaned) + "]"


def _format_bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def _format_steps(steps: list[FrameworkStep]) -> str:
    lines: list[str] = []
    for index, step in enumerate(steps, start=1):
        lines.extend(
            [
                f"### {index}. {step.name}",
                "",
                f"- 作用：{step.purpose}",
                f"- 写法：{step.writing_tip}",
                "",
            ]
        )
    return "\n".join(lines).strip()


def _source_material_lines(materials: list[Material]) -> list[str]:
    lines: list[str] = []
    for material in materials[:8]:
        label = material.source_label or material.category
        lines.append(f"{material.title}（{label}）")
    return lines or ["未手动选择素材，本框架由当前选题和本地兜底规则生成。"]


def build_framework_markdown(
    payload: FrameworkExtractRequest,
    result: dict[str, object],
    materials: list[Material],
    created_at: datetime,
) -> str:
    steps = [FrameworkStep(**step) for step in result["structure_steps"]]  # type: ignore[index,arg-type]
    hooks = [str(item) for item in result["opening_hooks"]]  # type: ignore[index]
    rules = [str(item) for item in result["reusable_rules"]]  # type: ignore[index]
    tags = [str(item) for item in result["tags"]]  # type: ignore[index]
    title = str(result["title"])
    summary = str(result["summary"])

    return "\n".join(
        [
            "---",
            f"title: {title}",
            "category: 爆款框架库",
            f"platform: {payload.platform}",
            f"topic: {payload.topic}",
            f"source: framework-extract",
            f"model: {result['model']}",
            f"created: {created_at.isoformat(timespec='seconds')}",
            f"tags: {_frontmatter_list([*tags, '爆款框架库', 'framework'])}",
            "---",
            "",
            f"# {title}",
            "",
            "## 适用场景",
            "",
            summary,
            "",
            "## 开头钩子",
            "",
            _format_bullets(hooks),
            "",
            "## 结构步骤",
            "",
            _format_steps(steps),
            "",
            "## 复用规则",
            "",
            _format_bullets(rules),
            "",
            "## 来源素材",
            "",
            _format_bullets(_source_material_lines(materials)),
            "",
            "## 补充要求",
            "",
            payload.seed.strip() or "无",
            "",
        ]
    )


async def extract_framework_to_library(
    db: Session,
    payload: FrameworkExtractRequest,
    search_query: str | None = None,
) -> FrameworkExtractResult:
    materials = _reference_context_materials(db, payload, search_query)
    extracted = await extract_framework(payload, materials)
    created_at = datetime.utcnow()
    markdown = build_framework_markdown(payload, extracted, materials, created_at)
    saved_path = ""

    if payload.save_to_library:
        source = _framework_source()
        source.path.mkdir(parents=True, exist_ok=True)
        path = _unique_markdown_path(source.path, str(extracted["title"]))
        path.write_text(markdown, encoding="utf-8")
        saved_path = path.resolve().as_posix()
        sync_materials(db)

    return FrameworkExtractResult(
        title=str(extracted["title"]),
        summary=str(extracted["summary"]),
        opening_hooks=[str(item) for item in extracted["opening_hooks"]],  # type: ignore[index]
        structure_steps=[FrameworkStep(**step) for step in extracted["structure_steps"]],  # type: ignore[index,arg-type]
        reusable_rules=[str(item) for item in extracted["reusable_rules"]],  # type: ignore[index]
        tags=[str(item) for item in extracted["tags"]],  # type: ignore[index]
        markdown=markdown,
        model=str(extracted["model"]),
        source=str(extracted["source"]),  # type: ignore[arg-type]
        saved_path=saved_path,
        material_count=len(materials),
        materials=[material_to_out(material) for material in materials],
        created_at=created_at,
    )
