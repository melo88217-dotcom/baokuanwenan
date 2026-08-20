"""Formal GEO fact-card review and Obsidian creation workflow.

Derived video evidence remains review-only.  This service is the explicit,
human-confirmed bridge that creates a separate formal Markdown card in the
Obsidian company library.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.brand_profile import BRAND_NAME, normalize_public_brand_names
from app.core.config import get_settings
from app.models import Material
from app.schemas import GeoEvidenceCardOut, GeoFactCandidateOut
from app.services.brand_fact_triage_service import build_brand_fact_triage_report
from app.services.fact_candidate_organizer_service import (
    AI_DECISIONS,
    AI_ORGANIZATION_VERSION,
    HUMAN_REVIEW_DECISIONS,
    CandidateOrganizationSummary,
    candidate_organization_summary,
)
from app.services.material_service import (
    DERIVED_GEO_SOURCE_KEY,
    is_geo_article_brand_fact_material,
    is_geo_article_case_material,
    material_geo_scope,
    material_public_use,
)


FORMAL_FACT_DIRECTORY = Path(f"wiki/domains/zhuangxiu/companies/{BRAND_NAME}/geo-facts")
FACT_CARD_FILE_RE = re.compile(r"^F(\d+)\b", re.IGNORECASE)
FIELD_PATTERNS = {
    "candidate_claim": re.compile(r"\*\*候选表述\*\*[：:]\s*(.*?)(?=\n\s*-\s*\*\*原文证据\*\*|\Z)", re.S),
    "source_evidence": re.compile(r"\*\*原文证据\*\*[：:]\s*(.*?)(?=\n\s*-\s*\*\*(?:页码|风险|是否)|\Z)", re.S),
    "risk_note": re.compile(r"\*\*风险\*\*[：:]\s*(.*?)(?=\n\s*-\s*\*\*是否|\Z)", re.S),
}


class FormalFactCardError(ValueError):
    """Raised when a review action cannot safely create a formal fact card."""


@dataclass(frozen=True)
class CreatedFormalFactCard:
    path: Path
    filename: str


@dataclass(frozen=True)
class UpdatedFormalEvidenceCard:
    path: Path
    filename: str
    original_text: str


def _metadata(material: Material) -> dict[str, object]:
    try:
        parsed = json.loads(material.metadata_json or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _metadata_int(metadata: dict[str, object], key: str) -> int:
    try:
        return int(str(metadata.get(key, "0")))
    except (TypeError, ValueError):
        return 0


def _compact(value: object, limit: int = 500) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _field(content: str, name: str) -> str:
    match = FIELD_PATTERNS[name].search(content or "")
    return _compact(match.group(1), 700) if match else ""


def _card_id(material: Material) -> str:
    return Path(material.path).stem.split("-", 1)[0].upper()


def _card_kind(material: Material, metadata: dict[str, object]) -> str:
    path = material.path.replace("\\", "/").lower()
    if "/cases/" in path or str(metadata.get("type", "")).startswith("geo_case"):
        return "case"
    return "fact"


def _review_action_info(material: Material, metadata: dict[str, object]) -> tuple[bool, str]:
    kind = _card_kind(material, metadata)
    status = _compact(metadata.get("status"), 80).lower()
    if kind not in {"fact", "case"}:
        return False, "这不是正式事实卡或案例卡。"
    if material.is_deleted:
        return False, "这张卡已经从素材库删除。"
    if is_geo_article_brand_fact_material(material) or is_geo_article_case_material(material):
        return False, "这张卡已经通过审核并可公开使用。"
    if status == "withdrawn":
        return False, "该口径已被负责人撤回，不能通过普通复审重新开放。"
    if status == "superseded" or metadata.get("superseded_by"):
        replacement = _compact(metadata.get("superseded_by"), 80)
        return False, f"该卡已被 {replacement or '其他正式卡'} 替代，不能重复开放。"
    return True, "补齐页面标出的资料并逐项确认后，可以重新审核。"


def formal_card_to_out(material: Material) -> GeoEvidenceCardOut:
    metadata = _metadata(material)
    review_action_allowed, review_action_reason = _review_action_info(material, metadata)
    return GeoEvidenceCardOut(
        id=material.id,
        card_id=_card_id(material),
        card_type=_card_kind(material, metadata),
        title=normalize_public_brand_names(material.title),
        status=_compact(metadata.get("status"), 80),
        public_use=(
            is_geo_article_case_material(material)
            if _card_kind(material, metadata) == "case"
            else is_geo_article_brand_fact_material(material)
        ),
        allowed_claim=normalize_public_brand_names(_compact(metadata.get("allowed_claim"), 280)),
        project_reference=normalize_public_brand_names(_compact(metadata.get("project_reference"), 280)),
        source_file=_compact(metadata.get("source_file"), 500),
        source_note=_compact(metadata.get("source_note"), 500),
        source_anchor=_compact(metadata.get("source_anchor"), 280),
        source_excerpt=_compact(metadata.get("source_excerpt"), 700),
        verification_level=_compact(metadata.get("verification_level"), 120),
        conflict_risk=_compact(metadata.get("conflict_risk", "none"), 80),
        review_reason=_compact(metadata.get("review_reason"), 500),
        required_evidence=_compact(metadata.get("required_evidence"), 500),
        required_clarification=_compact(metadata.get("required_clarification"), 500),
        superseded_by=_compact(metadata.get("superseded_by"), 80),
        review_action_allowed=review_action_allowed,
        review_action_reason=review_action_reason,
        updated_at=material.updated_at,
    )


def list_formal_evidence_cards(
    db: Session,
    *,
    kind: str = "all",
    public_status: str = "all",
    query: str = "",
    limit: int = 100,
) -> list[GeoEvidenceCardOut]:
    if kind not in {"all", "fact", "case"}:
        raise FormalFactCardError("卡片类型必须是 all、fact 或 case。")
    if public_status not in {"all", "public", "blocked"}:
        raise FormalFactCardError("公开筛选必须是 all、public 或 blocked。")

    normalized_query = query.strip().lower()
    cards: list[GeoEvidenceCardOut] = []
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        metadata = _metadata(material)
        card_type = str(metadata.get("type", ""))
        normalized_path = material.path.replace("\\", "/").lower()
        is_fact = "/geo-facts/" in normalized_path and card_type in {"geo_brand_fact", "geo_brand_fact_candidate"}
        is_case = "/cases/" in normalized_path and card_type in {"geo_case", "geo_case_candidate"}
        if not (is_fact or is_case):
            continue

        item = formal_card_to_out(material)
        if kind != "all" and item.card_type != kind:
            continue
        if public_status == "public" and not item.public_use:
            continue
        if public_status == "blocked" and item.public_use:
            continue
        searchable = " ".join((item.card_id, item.title, item.allowed_claim, item.review_reason, item.source_file)).lower()
        if normalized_query and normalized_query not in searchable:
            continue
        cards.append(item)

    cards.sort(key=lambda item: (item.card_type, item.card_id))
    return cards[:limit]


def list_formal_fact_candidates(
    db: Session,
    *,
    query: str = "",
    recommendation: str = "all",
    organization: str = "all",
    collapse_ai_groups: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[GeoFactCandidateOut], int, int, dict[str, int], int, CandidateOrganizationSummary]:
    valid_organizations = {"all", "unprocessed", "human_review", *AI_DECISIONS}
    if organization not in valid_organizations:
        raise FormalFactCardError("AI整理筛选条件无效。")
    report = build_brand_fact_triage_report(db)
    triage_by_id = {item.material_id: item for item in report.items}
    duplicate_counts = {
        material_id: len(cluster.material_ids)
        for cluster in report.strict_duplicate_clusters
        for material_id in cluster.material_ids
    }
    ai_group_counts: dict[tuple[str, str], int] = {}
    for material_id in triage_by_id:
        material = db.get(Material, material_id)
        if not material:
            continue
        metadata = _metadata(material)
        if metadata.get("ai_organization_version") != AI_ORGANIZATION_VERSION:
            continue
        decision = str(metadata.get("ai_decision", ""))
        group_key = str(metadata.get("ai_group_key", ""))
        key = (decision, group_key or str(material_id))
        ai_group_counts[key] = ai_group_counts.get(key, 0) + 1
    normalized_query = query.strip().lower()
    candidates: list[GeoFactCandidateOut] = []
    for material_id, triage in triage_by_id.items():
        if recommendation != "all" and triage.recommendation != recommendation:
            continue
        material = db.get(Material, material_id)
        if not material or material.is_deleted:
            continue
        metadata = _metadata(material)
        organized = metadata.get("ai_organization_version") == AI_ORGANIZATION_VERSION
        ai_decision = str(metadata.get("ai_decision", "")) if organized else "unprocessed"
        if organization == "unprocessed" and organized:
            continue
        if organization == "human_review" and ai_decision not in HUMAN_REVIEW_DECISIONS:
            continue
        if organization in AI_DECISIONS and ai_decision != organization:
            continue
        claim = _field(material.content, "candidate_claim") or material.title
        ai_group_key = _compact(metadata.get("ai_group_key"), 40)
        searchable = " ".join(
            (
                material.title,
                claim,
                triage.source_file,
                triage.action_group,
                ai_group_key,
                _compact(metadata.get("ai_draft_claim"), 280),
                _compact(metadata.get("ai_reason"), 240),
            )
        ).lower()
        if normalized_query and normalized_query not in searchable:
            continue
        candidates.append(
            GeoFactCandidateOut(
                id=material.id,
                title=material.title,
                candidate_claim=claim,
                source_evidence=_field(material.content, "source_evidence"),
                risk_note=_field(material.content, "risk_note"),
                source_file=triage.source_file,
                action_group=triage.action_group,
                recommendation=triage.recommendation,
                triage_reasons=list(triage.reasons),
                duplicate_count=duplicate_counts.get(material.id, 1),
                ai_decision=ai_decision,
                ai_group_key=ai_group_key,
                ai_group_count=ai_group_counts.get((ai_decision, ai_group_key or str(material.id)), 1),
                ai_covered_card_id=_compact(metadata.get("ai_covered_card_id"), 20),
                ai_draft_title=_compact(metadata.get("ai_draft_title"), 80),
                ai_draft_claim=_compact(metadata.get("ai_draft_claim"), 280),
                ai_evidence_summary=_compact(metadata.get("ai_evidence_summary"), 300),
                ai_reason=_compact(metadata.get("ai_reason"), 240),
                ai_confidence=_metadata_int(metadata, "ai_confidence"),
                updated_at=material.updated_at,
            )
        )

    candidates.sort(
        key=lambda item: (
            {
                "new_fact_draft": 0,
                "case_draft": 1,
                "manual_sensitive": 2,
                "covered_existing": 3,
                "knowledge": 4,
                "exclude": 5,
                "unprocessed": 6,
            }.get(item.ai_decision, 7),
            item.recommendation != "recommend_brand_review",
            -item.duplicate_count,
            item.ai_group_key,
            item.action_group,
            item.id,
        )
    )
    if collapse_ai_groups:
        collapsed: list[GeoFactCandidateOut] = []
        seen_groups: set[tuple[str, str]] = set()
        for item in candidates:
            if item.ai_decision == "unprocessed":
                collapsed.append(item)
                continue
            key = (item.ai_decision, item.ai_group_key or str(item.id))
            if key in seen_groups:
                continue
            seen_groups.add(key)
            collapsed.append(item)
        candidates = collapsed
    organization_summary = candidate_organization_summary(db)
    return (
        candidates[offset : offset + limit],
        len(candidates),
        report.pending_brand_candidate_total,
        report.recommendation_counts,
        report.strict_duplicate_item_total,
        organization_summary,
    )


def _formal_fact_directory() -> Path:
    vault = get_settings().obsidian_vault_path.resolve()
    if not vault.exists():
        raise FormalFactCardError(f"Obsidian 素材库路径不存在：{vault}")
    directory = (vault / FORMAL_FACT_DIRECTORY).resolve()
    try:
        directory.relative_to(vault)
    except ValueError as exc:  # pragma: no cover - defensive path validation
        raise FormalFactCardError("正式事实卡目录不在已配置的 Obsidian 素材库中。") from exc
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _next_fact_card_number(directory: Path) -> int:
    highest = 0
    for path in directory.glob("F*.md"):
        match = FACT_CARD_FILE_RE.match(path.name)
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


def _yaml_value(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _replace_frontmatter_values(text: str, updates: dict[str, str]) -> str:
    match = re.match(r"\A---\r?\n(.*?)\r?\n---(?=\r?\n|\Z)", text, re.S)
    if not match:
        raise FormalFactCardError("正式卡缺少可更新的 YAML 头信息。")

    lines = match.group(1).splitlines()
    rewritten: list[str] = []
    seen: set[str] = set()
    index = 0
    while index < len(lines):
        line = lines[index]
        key = ""
        if line and not line.startswith((" ", "\t")) and ":" in line:
            key = line.split(":", 1)[0].strip().lower()
        if key in updates:
            rewritten.append(f"{key}: {updates[key]}")
            seen.add(key)
            original_value = line.split(":", 1)[1].strip()
            index += 1
            if original_value in {">", ">-", "|", "|-"}:
                while index < len(lines) and (not lines[index].strip() or lines[index].startswith((" ", "\t"))):
                    index += 1
            continue
        rewritten.append(line)
        index += 1

    for key, value in updates.items():
        if key not in seen:
            rewritten.append(f"{key}: {value}")

    frontmatter = "---\n" + "\n".join(rewritten) + "\n---"
    body = text[match.end() :]
    return frontmatter + body


def _resolve_formal_card_path(material: Material, vault_root: Path | None = None) -> Path:
    root = (vault_root or get_settings().obsidian_vault_path).resolve()
    path = Path(material.path).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise FormalFactCardError("正式卡文件不在已配置的 Obsidian 素材库中。") from exc
    normalized = path.as_posix().lower()
    if "/geo-facts/" not in normalized and "/cases/" not in normalized:
        raise FormalFactCardError("只能复审正式事实卡或案例卡目录中的文件。")
    if path.suffix.lower() != ".md" or not path.exists():
        raise FormalFactCardError("找不到这张正式卡对应的 Obsidian 文件。")
    return path


def approve_formal_evidence_card(
    db: Session,
    *,
    material_id: int,
    public_statement: str,
    resolution_note: str,
    evidence_note: str,
    clarification_note: str,
    evidence_confirmed: bool,
    public_permission_confirmed: bool,
    no_conflict_confirmed: bool,
    vault_root: Path | None = None,
) -> UpdatedFormalEvidenceCard:
    if not (evidence_confirmed and public_permission_confirmed and no_conflict_confirmed):
        raise FormalFactCardError("必须逐项确认原始证据、公开授权和当前无冲突后，才能通过复审。")

    material = db.get(Material, material_id)
    if not material:
        raise FormalFactCardError("找不到要复审的正式卡。")
    metadata = _metadata(material)
    allowed, reason = _review_action_info(material, metadata)
    if not allowed:
        raise FormalFactCardError(reason)

    kind = _card_kind(material, metadata)
    statement = normalize_public_brand_names(_compact(public_statement, 500))
    if len(statement) < (8 if kind == "case" else 12):
        raise FormalFactCardError("请填写完整、可直接用于文章的公开表述。")

    status = _compact(metadata.get("status"), 80).lower()
    resolution = _compact(resolution_note, 1000)
    evidence = _compact(evidence_note, 1000)
    clarification = _compact(clarification_note, 1000)
    needs_evidence = bool(metadata.get("required_evidence")) or kind == "case" or not any(
        _compact(metadata.get(field), 500)
        for field in ("source_file", "source_note", "source_excerpt")
    )
    needs_clarification = bool(metadata.get("required_clarification"))
    permission_only = status == "current_public_permission_pending"
    if not permission_only and len(resolution) < 8:
        raise FormalFactCardError("请说明本次补齐了什么，以及原阻断原因为什么已经解决。")
    if needs_evidence and len(evidence) < 8:
        raise FormalFactCardError("这张卡仍缺证据，请填写新增证据、文件或可核验记录。")
    if needs_clarification and len(clarification) < 8:
        raise FormalFactCardError("这张卡仍缺适用范围，请填写补充后的范围或规则。")

    path = _resolve_formal_card_path(material, vault_root)
    original_text = path.read_text(encoding="utf-8-sig")
    previous_reason = "；".join(
        item
        for item in (
            _compact(metadata.get("review_reason"), 500),
            _compact(metadata.get("required_evidence"), 500),
            _compact(metadata.get("required_clarification"), 500),
        )
        if item
    )
    reviewed_on = datetime.now().date().isoformat()
    updates = {
        "type": "geo_case" if kind == "case" else "geo_brand_fact",
        "geo_scope": "brand_fact",
        "status": "approved",
        "public_use": "true",
        "public_permission": "true",
        "verification_level": "owner_confirmed_and_public_video" if kind == "case" else "owner_confirmed",
        "conflict_risk": "none",
        "privacy_risk": "none",
        "reviewed_on": reviewed_on,
        "review_reason": _yaml_value(""),
        "required_evidence": _yaml_value(""),
        "required_clarification": _yaml_value(""),
        "resolved_from_status": _yaml_value(status),
        "resolved_review_reason": _yaml_value(previous_reason),
        "resolution_note": _yaml_value(resolution or "负责人补充确认允许公开引用。"),
        "review_evidence_note": _yaml_value(evidence),
        "review_clarification_note": _yaml_value(clarification),
    }
    if kind == "case":
        updates["project_reference"] = _yaml_value(statement)
    else:
        updates["allowed_claim"] = _yaml_value(statement)
    if evidence and not any(_compact(metadata.get(field), 500) for field in ("source_file", "source_note", "source_excerpt")):
        updates["source_note"] = _yaml_value(evidence)

    updated_text = _replace_frontmatter_values(original_text, updates)
    review_lines = [
        "",
        "## 复审通过记录",
        f"- 复审日期：{reviewed_on}",
        f"- 通过说明：{resolution or '负责人补充确认允许公开引用。'}",
    ]
    if evidence:
        review_lines.append(f"- 新增证据：{evidence}")
    if clarification:
        review_lines.append(f"- 补充范围：{clarification}")
    review_lines.append("- 审核确认：已核对证据、已获得公开授权、已确认当前无冲突。")
    updated_text = updated_text.rstrip() + "\n" + "\n".join(review_lines) + "\n"
    path.write_text(updated_text, encoding="utf-8", newline="\n")
    return UpdatedFormalEvidenceCard(path=path, filename=path.name, original_text=original_text)


def _safe_filename_part(value: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "-", value).strip(" .-")
    return cleaned[:70] or "未命名事实"


def _candidate_is_creatable(material: Material) -> None:
    metadata = _metadata(material)
    if material.is_deleted or material.source_key != DERIVED_GEO_SOURCE_KEY:
        raise FormalFactCardError("只能从待审核的自动提取品牌候选创建正式事实卡。")
    if metadata.get("derived_geo_evidence") != "true":
        raise FormalFactCardError("该资料不是可追溯的自动提取候选。")
    if material_geo_scope(material) != "brand_candidate" or metadata.get("suggested_scope") != "brand_fact":
        raise FormalFactCardError("该候选不是品牌事实候选，不能创建正式事实卡。")
    if metadata.get("review_status") != "pending":
        raise FormalFactCardError("该候选已被处理；请重新读取审核中心。")


def _candidate_has_existing_formal_card(db: Session, candidate_id: int) -> bool:
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        metadata = _metadata(material)
        if str(metadata.get("source_candidate_id", "")) == str(candidate_id):
            return True
    return False


def create_formal_fact_card(
    db: Session,
    *,
    source_material_id: int,
    source_material_ids: list[int] | None = None,
    title: str,
    allowed_claim: str,
    evidence_confirmed: bool,
    public_permission_confirmed: bool,
    no_conflict_confirmed: bool,
    target_directory: Path | None = None,
) -> CreatedFormalFactCard:
    if not (evidence_confirmed and public_permission_confirmed and no_conflict_confirmed):
        raise FormalFactCardError("必须逐项确认原始证据、公开授权和当前无冲突后，才能创建正式事实卡。")

    candidate = db.get(Material, source_material_id)
    if not candidate:
        raise FormalFactCardError("找不到待审核候选。")
    _candidate_is_creatable(candidate)
    if _candidate_has_existing_formal_card(db, candidate.id):
        raise FormalFactCardError("该候选已经创建过正式事实卡，不能重复建卡。")

    primary_metadata = _metadata(candidate)
    primary_ai_group = str(primary_metadata.get("ai_group_key", ""))
    primary_ai_eligible = (
        primary_metadata.get("ai_organization_version") == AI_ORGANIZATION_VERSION
        and primary_metadata.get("ai_decision") == "new_fact_draft"
        and _metadata_int(primary_metadata, "ai_confidence") >= 80
    )
    requested_ids = list(source_material_ids or [])
    if not requested_ids and primary_ai_eligible and primary_ai_group:
        requested_ids = [
            material.id
            for material in db.query(Material).filter(Material.is_deleted.is_(False)).all()
            if (
                material.source_key == DERIVED_GEO_SOURCE_KEY
                and _metadata(material).get("review_status") == "pending"
                and _metadata(material).get("ai_organization_version") == AI_ORGANIZATION_VERSION
                and _metadata(material).get("ai_decision") == "new_fact_draft"
                and str(_metadata(material).get("ai_group_key", "")) == primary_ai_group
            )
        ]
    candidate_ids = list(dict.fromkeys([source_material_id, *requested_ids]))
    if len(candidate_ids) > 500:
        raise FormalFactCardError("一次合并的同类候选不能超过500条。")
    supporting_candidates: list[Material] = []
    for candidate_id in candidate_ids:
        supporting = db.get(Material, candidate_id)
        if not supporting:
            raise FormalFactCardError(f"找不到同类候选 #{candidate_id}。")
        _candidate_is_creatable(supporting)
        if _candidate_has_existing_formal_card(db, supporting.id):
            raise FormalFactCardError(f"同类候选 #{candidate_id} 已经创建过正式卡。")
        supporting_metadata = _metadata(supporting)
        if len(candidate_ids) > 1 and (
            not primary_ai_group
            or supporting_metadata.get("ai_organization_version") != AI_ORGANIZATION_VERSION
            or supporting_metadata.get("ai_decision") != "new_fact_draft"
            or str(supporting_metadata.get("ai_group_key", "")) != primary_ai_group
        ):
            raise FormalFactCardError("只能合并AI判定为同一组的新事实候选。")
        supporting_candidates.append(supporting)

    report = build_brand_fact_triage_report(db)
    triage = next((item for item in report.items if item.material_id == candidate.id), None)
    if not triage or (triage.recommendation != "recommend_brand_review" and not primary_ai_eligible):
        raise FormalFactCardError("该候选尚未通过基础分类或存在高风险提示，请先补齐资料或转为装修知识。")

    directory = target_directory.resolve() if target_directory else _formal_fact_directory()
    directory.mkdir(parents=True, exist_ok=True)
    number = _next_fact_card_number(directory)
    card_id = f"F{number:03d}"
    filename = f"{card_id}-{_safe_filename_part(title)}.md"
    target = directory / filename
    if target.exists():  # pragma: no cover - protects a concurrent reviewer collision
        raise FormalFactCardError("正式事实卡编号已被占用，请重新提交。")

    metadata = _metadata(candidate)
    source_files = list(
        dict.fromkeys(
            _compact(_metadata(item).get("source_file"), 500)
            for item in supporting_candidates
            if _compact(_metadata(item).get("source_file"), 500)
        )
    )
    source_file = source_files[0] if source_files else ""
    claim = normalize_public_brand_names(_compact(allowed_claim, 280))
    title = normalize_public_brand_names(_compact(title, 80))
    reviewed_on = datetime.now().date().isoformat()
    markdown = "\n".join(
        (
            "---",
            "type: geo_brand_fact",
            "geo_scope: brand_fact",
            f"brand_name: {BRAND_NAME}",
            "status: approved",
            "public_use: true",
            "verification_level: owner_confirmed",
            "conflict_risk: none",
            f"allowed_claim: {_yaml_value(claim)}",
            f"source_candidate_id: {candidate.id}",
            f"source_candidate_ids: {_yaml_value(','.join(str(item.id) for item in supporting_candidates))}",
            f"source_file: {_yaml_value(source_file)}",
            f"source_note: {_yaml_value(f'由审核中心从AI同类组创建，共{len(supporting_candidates)}条候选、{len(source_files)}个来源')}",
            f"reviewed_on: {reviewed_on}",
            "---",
            "",
            f"# {title}",
            "",
            "## 允许公开表述",
            claim,
            "",
            "## 审核来源",
            f"- 候选编号：{', '.join(f'RMB-{item.id}' for item in supporting_candidates)}",
            f"- 原始来源：{'；'.join(source_files[:20]) or '待补充原始来源'}",
            "- 审核结论：已在网页中逐项确认原始证据、公开授权和当前无冲突。",
            "",
        )
    )
    try:
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(markdown)
        for supporting in supporting_candidates:
            candidate_metadata = _metadata(supporting)
            candidate_metadata.update(
                {
                    "review_status": "approved",
                    "reviewed_at": datetime.utcnow().isoformat(timespec="seconds"),
                    "formal_card_id": card_id,
                    "formal_card_path": target.as_posix(),
                    "formal_card_group_representative_id": candidate.id,
                }
            )
            tags = [
                tag
                for tag in json.loads(supporting.tags or "[]")
                if not str(tag).startswith(("geo_scope:", "public_use:", "suggested_scope:", "review_status:"))
            ]
            tags.extend(("geo_scope:brand_candidate", "public_use:false", "suggested_scope:brand_fact", "review_status:approved"))
            supporting.tags = json.dumps(sorted(set(str(tag) for tag in tags)), ensure_ascii=False)
            supporting.metadata_json = json.dumps(candidate_metadata, ensure_ascii=False, sort_keys=True)
            supporting.updated_at = datetime.utcnow()
        db.flush()
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return CreatedFormalFactCard(path=target, filename=filename)
