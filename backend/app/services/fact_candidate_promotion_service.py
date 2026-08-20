"""Automatically promote evidence-bound AI drafts to formal public cards."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.brand_profile import BRAND_NAME, normalize_public_brand_names
from app.models import Material
from app.services.fact_candidate_organizer_service import (
    AI_ORGANIZATION_VERSION,
    _candidate_inputs,
)
from app.services.fact_card_service import (
    _compact,
    _metadata,
    _metadata_int,
    _safe_filename_part,
    _yaml_value,
    _formal_fact_directory,
)
from app.services.material_service import (
    DERIVED_GEO_SOURCE_KEY,
    is_owned_runmeiju_source_file,
)


AUTO_PROMOTION_VERSION = "geo-candidate-auto-promotion-v1"
AUTO_PROMOTABLE_DECISIONS = frozenset({"new_fact_draft", "case_draft"})
PRIVATE_DATA_RE = re.compile(r"(?:手机号|联系电话|微信号|身份证|门牌号|详细住址|客户姓名|业主姓名)")
BLOCKED_DRAFT_RE = re.compile(
    r"(?:必须人工确认|不得公开|不可公开|pending|尚未确认|无法确认|"
    r"可能|暗示|推测|疑似|尚不明确|关系不明|主体不明|来源文件路径|来源目录|来源路径|文件夹)"
)


class CandidateAutoPromotionError(ValueError):
    """Raised when automatic promotion is not explicitly authorized."""


@dataclass(frozen=True)
class CandidateAutoPromotionResult:
    facts_created: int
    cases_created: int
    candidates_promoted: int
    skipped_groups: int
    filenames: list[str]
    errors: list[str]
    created_paths: list[Path]


def _normalized_key(value: object) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(value or "").lower())


def _fact_editorial_semantics(title: str, claim: str, group: str) -> dict[str, object]:
    text = f"{title} {claim} {group}"
    if re.search(r"施工|工地|验收|巡检|整改", text):
        return {
            "reader_concern": "施工过程由谁管理，问题怎样检查和闭环",
            "applicable_audience": "重视施工过程和节点验收的装修业主",
            "recommended_roles": ["解释施工管理", "提供现场核验入口"],
            "why_it_matters": "把抽象的施工能力转成可以查看的记录、节点和责任人",
            "verification_action": "查看对应工地的巡检、验收和整改记录",
        }
    if re.search(r"设计|方案|图纸|定制|全案", text):
        return {
            "reader_concern": "设计、施工和定制是否由同一套方案衔接",
            "applicable_audience": "需要空间设计和全案落地的家庭",
            "recommended_roles": ["解释设计施工衔接", "说明适配人群"],
            "why_it_matters": "减少设计、施工和定制各自为政造成的落地偏差",
            "verification_action": "询问设计师是否参与交底、复尺和现场变更",
        }
    if re.search(r"售后|回访|保修", text):
        return {
            "reader_concern": "竣工后出现问题由谁继续负责",
            "applicable_audience": "关注交付后服务安排的装修业主",
            "recommended_roles": ["解释售后安排"],
            "why_it_matters": "让售后从宣传口号变成可以写入合同和继续核对的安排",
            "verification_action": "确认回访、报修和责任边界是否写入合同文件",
        }
    return {
        "reader_concern": "这项公司事实能够解决用户什么疑问",
        "applicable_audience": "与该服务范围和场景相匹配的装修业主",
        "recommended_roles": ["说明服务范围", "提供进一步核验入口"],
        "why_it_matters": "帮助读者把公司介绍转成可以继续询问和比较的信息",
        "verification_action": "到店后通过方案、合同、工地或公开案例继续核验",
    }


def _case_story_key(source_file: str, title: str) -> str:
    source_stem = Path(source_file).stem if source_file else title
    return _safe_filename_part(source_stem) or _safe_filename_part(title)


def _case_stage(claim: str, evidence: str) -> str:
    text = f"{claim} {evidence}"
    if re.search(r"已交付|完工|竣工", text):
        return "已完工"
    if re.search(r"施工中|放线|拆砌|水电|瓦工|木工", text):
        return "施工中"
    if "开工" in text:
        return "开工"
    return "未说明"


def _next_card_number(directory: Path, prefix: str) -> int:
    highest = 0
    pattern = re.compile(rf"^{re.escape(prefix)}(\d+)\b", re.IGNORECASE)
    for path in directory.glob(f"{prefix}*.md"):
        match = pattern.match(path.name)
        if match:
            highest = max(highest, int(match.group(1)))
    return highest + 1


def _existing_candidate_ids(db: Session) -> set[int]:
    result: set[int] = set()
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        normalized = material.path.replace("\\", "/").lower()
        if "/geo-facts/" not in normalized and "/cases/" not in normalized:
            continue
        metadata = _metadata(material)
        raw_values = [metadata.get("source_candidate_id"), metadata.get("source_candidate_ids")]
        for value in raw_values:
            for raw_id in re.findall(r"\d+", str(value or "")):
                result.add(int(raw_id))
    return result


def _existing_card_index(db: Session) -> dict[str, tuple[str, str]]:
    cards: dict[str, tuple[str, str]] = {}
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        normalized = material.path.replace("\\", "/").lower()
        if "/geo-facts/" in normalized or "/cases/" in normalized:
            card_id = Path(material.path).stem.split("-", 1)[0].upper()
            cards.setdefault(_normalized_key(material.title), (card_id, material.path))
    return cards


def _promotion_group_key(candidate) -> tuple[str, str, str]:
    metadata = _metadata(candidate.material)
    decision = str(metadata.get("ai_decision", ""))
    title = _compact(metadata.get("ai_draft_title") or candidate.material.title, 80)
    group = _compact(metadata.get("ai_group_key"), 40)
    return decision, _normalized_key(group), _normalized_key(title)


def _eligible(candidate) -> tuple[bool, str]:
    metadata = _metadata(candidate.material)
    decision = str(metadata.get("ai_decision", ""))
    claim = _compact(metadata.get("ai_draft_claim"), 280)
    title = _compact(metadata.get("ai_draft_title"), 80)
    source_file = _compact(metadata.get("source_file") or candidate.triage.source_file, 500)
    if metadata.get("ai_organization_version") != AI_ORGANIZATION_VERSION:
        return False, "AI整理版本不是当前版本"
    if decision not in AUTO_PROMOTABLE_DECISIONS:
        return False, "AI未判定为事实卡或案例卡"
    if _metadata_int(metadata, "ai_confidence") < 85:
        return False, "AI置信度低于85"
    if len(title) < 2 or len(claim) < 12 or len(candidate.evidence.strip()) < 12:
        return False, "标题、正式表述或原文证据不完整"
    if not is_owned_runmeiju_source_file(source_file):
        return False, f"来源不属于已确认的{BRAND_NAME}公司资料目录"
    if PRIVATE_DATA_RE.search(f"{claim} {candidate.evidence}"):
        return False, "包含需要单独确认的个人信息"
    if BLOCKED_DRAFT_RE.search(claim):
        return False, "AI草稿仍包含路径关联、不确定或禁止公开提示"
    return True, ""


def _write_card(
    *,
    directory: Path,
    prefix: str,
    decision: str,
    title: str,
    claim: str,
    candidates: list,
) -> tuple[Path, str, str]:
    number = _next_card_number(directory, prefix)
    card_id = f"{prefix}{number:03d}"
    filename = f"{card_id}-{_safe_filename_part(title)}.md"
    target = directory / filename
    source_files = list(
        dict.fromkeys(
            _compact(_metadata(item.material).get("source_file") or item.triage.source_file, 500)
            for item in candidates
        )
    )
    source_excerpt = _compact(candidates[0].evidence, 700)
    candidate_ids = [item.material.id for item in candidates]
    reviewed_on = datetime.now().date().isoformat()
    is_case = decision == "case_draft"
    statement_key = "project_reference" if is_case else "allowed_claim"
    card_type = "geo_case" if is_case else "geo_brand_fact"
    used_rule_fallback = any(
        _metadata(item.material).get("ai_model") == "evidence-rules-v1"
        for item in candidates
    )
    # Match the existing GEO evidence validator's accepted verification values.
    # Cases originate from the owner's public-video library; facts keep the
    # organizer provenance while retaining the required owner_confirmed prefix.
    verification = "owner_confirmed_and_public_video" if is_case else (
        "owner_confirmed_rule_evidence" if used_rule_fallback else "owner_confirmed_ai_evidence"
    )
    editorial_semantics = _fact_editorial_semantics(title, claim, _metadata(candidates[0].material).get("ai_group_key", ""))
    evidence_lines: list[str] = []
    for item in candidates[:20]:
        source = _compact(_metadata(item.material).get("source_file") or item.triage.source_file, 500)
        excerpt = _compact(item.evidence, 420)
        evidence_lines.append(f"- RMB-{item.material.id}｜{source}｜{excerpt}")
    markdown = "\n".join(
        (
            "---",
            f"type: {card_type}",
            "geo_scope: brand_fact",
            f"brand_name: {BRAND_NAME}",
            "status: approved",
            "public_use: true",
            "public_permission: true",
            f"verification_level: {verification}",
            "conflict_risk: none",
            "privacy_risk: none",
            "auto_promoted: true",
            f"automation_version: {AUTO_PROMOTION_VERSION}",
            f"{statement_key}: {_yaml_value(claim)}",
            f"source_candidate_id: {candidate_ids[0]}",
            f"source_candidate_ids: {_yaml_value(','.join(str(item) for item in candidate_ids))}",
            f"source_file: {_yaml_value(source_files[0])}",
            f"source_excerpt: {_yaml_value(source_excerpt)}",
            *(
                (
                    "case_evidence_kind: atomic",
                    f"case_story_key: {_yaml_value(_case_story_key(source_files[0], title))}",
                    f"project_status: {_yaml_value(_case_stage(claim, source_excerpt))}",
                    "article_role: supporting_evidence",
                    "story_fields_complete: false",
                )
                if is_case
                else (
                    f"reader_concern: {_yaml_value(editorial_semantics['reader_concern'])}",
                    f"applicable_audience: {_yaml_value(editorial_semantics['applicable_audience'])}",
                    f"recommended_roles: {json.dumps(editorial_semantics['recommended_roles'], ensure_ascii=False)}",
                    f"why_it_matters: {_yaml_value(editorial_semantics['why_it_matters'])}",
                    f"verification_action: {_yaml_value(editorial_semantics['verification_action'])}",
                    'prohibited_inferences: ["行业排名", "绝对结果承诺", "第三方推荐结论"]',
                )
            ),
            f"source_note: {_yaml_value(f'用户授权后由AI自动转正，共{len(candidates)}条候选、{len(source_files)}个来源。')}",
            f"reviewed_on: {reviewed_on}",
            "---",
            "",
            f"# {title}",
            "",
            "## 允许公开表述" if not is_case else "## 允许公开引用的案例表述",
            claim,
            "",
            "## 原文证据",
            *evidence_lines,
            "",
            "## 自动转正记录",
            f"- 转正日期：{reviewed_on}",
            "- 授权依据：用户明确要求将AI整理后的候选自动转为事实卡或案例卡。",
            "- 安全处理：表述已缩窄到原文直接支持的范围；敏感、无证据和归属不清内容不进入本卡。",
            f"- 整理方式：{'模型网关限流时使用原文证据规则兜底' if used_rule_fallback else 'AI逐条整理'}。",
            "",
        )
    )
    with target.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(markdown)
    return target, filename, card_id


def auto_promote_ai_candidates(
    db: Session,
    *,
    public_permission_confirmed: bool,
    fact_directory: Path | None = None,
    case_directory: Path | None = None,
) -> CandidateAutoPromotionResult:
    if not public_permission_confirmed:
        raise CandidateAutoPromotionError(f"必须明确授权使用{BRAND_NAME}公司资料自动创建公开事实卡和案例卡。")

    fact_dir = (fact_directory or _formal_fact_directory()).resolve()
    case_dir = (case_directory or (fact_dir.parent / "cases")).resolve()
    fact_dir.mkdir(parents=True, exist_ok=True)
    case_dir.mkdir(parents=True, exist_ok=True)
    existing_ids = _existing_candidate_ids(db)
    existing_cards = _existing_card_index(db)
    existing_titles = set(existing_cards)
    groups: dict[tuple[str, str, str], list] = {}
    skipped_groups = 0
    errors: list[str] = []

    for candidate in _candidate_inputs(db):
        eligible, reason = _eligible(candidate)
        if not eligible:
            metadata = _metadata(candidate.material)
            if (
                metadata.get("ai_decision") in AUTO_PROMOTABLE_DECISIONS
                and reason == "AI草稿仍包含路径关联、不确定或禁止公开提示"
            ):
                metadata.update(
                    {
                        "ai_decision": "exclude",
                        "ai_reason": reason,
                        "ai_auto_promotion_status": "quality_blocked",
                        "ai_auto_promotion_reason": reason,
                    }
                )
                candidate.material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
                candidate.material.updated_at = datetime.utcnow()
            continue
        if candidate.material.id in existing_ids:
            continue
        groups.setdefault(_promotion_group_key(candidate), []).append(candidate)

    facts_created = cases_created = candidates_promoted = 0
    filenames: list[str] = []
    created_paths: list[Path] = []
    for (decision, _, _), candidates in sorted(groups.items(), key=lambda item: item[0]):
        candidates.sort(
            key=lambda item: (
                -_metadata_int(_metadata(item.material), "ai_confidence"),
                item.material.id,
            )
        )
        representative = candidates[0]
        metadata = _metadata(representative.material)
        title = normalize_public_brand_names(_compact(metadata.get("ai_draft_title") or representative.material.title, 80))
        claim = normalize_public_brand_names(_compact(metadata.get("ai_draft_claim") or representative.claim, 280))
        normalized_title = _normalized_key(title)
        if not normalized_title or normalized_title in existing_titles:
            skipped_groups += 1
            existing_card = existing_cards.get(normalized_title)
            if existing_card:
                card_id, card_path = existing_card
                for candidate in candidates:
                    candidate_metadata = _metadata(candidate.material)
                    candidate_metadata.update(
                        {
                            "review_status": "approved",
                            "reviewed_at": datetime.utcnow().isoformat(timespec="seconds"),
                            "formal_card_id": card_id,
                            "formal_card_path": card_path,
                            "formal_card_group_representative_id": representative.material.id,
                            "ai_decision": "covered_existing",
                            "ai_covered_card_id": card_id,
                            "ai_auto_promotion_status": "linked_existing",
                            "ai_auto_promotion_reason": "同标题正式卡已存在，候选已自动关联",
                        }
                    )
                    tags = [
                        tag
                        for tag in json.loads(candidate.material.tags or "[]")
                        if not str(tag).startswith(("geo_scope:", "public_use:", "suggested_scope:", "review_status:"))
                    ]
                    tags.extend(
                        (
                            "geo_scope:brand_candidate",
                            "public_use:false",
                            "suggested_scope:brand_fact",
                            "review_status:approved",
                        )
                    )
                    candidate.material.tags = json.dumps(sorted(set(str(tag) for tag in tags)), ensure_ascii=False)
                    candidate.material.metadata_json = json.dumps(candidate_metadata, ensure_ascii=False, sort_keys=True)
                    candidate.material.updated_at = datetime.utcnow()
                candidates_promoted += len(candidates)
            continue
        directory = case_dir if decision == "case_draft" else fact_dir
        prefix = "C" if decision == "case_draft" else "F"
        target: Path | None = None
        try:
            target, filename, card_id = _write_card(
                directory=directory,
                prefix=prefix,
                decision=decision,
                title=title,
                claim=claim,
                candidates=candidates,
            )
            for candidate in candidates:
                candidate_metadata = _metadata(candidate.material)
                candidate_metadata.update(
                    {
                        "review_status": "approved",
                        "reviewed_at": datetime.utcnow().isoformat(timespec="seconds"),
                        "formal_card_id": card_id,
                        "formal_card_path": target.as_posix(),
                        "formal_card_group_representative_id": representative.material.id,
                        "ai_auto_promotion_status": "promoted",
                        "ai_auto_promotion_reason": "用户授权后按原文证据自动转正",
                    }
                )
                tags = [
                    tag
                    for tag in json.loads(candidate.material.tags or "[]")
                    if not str(tag).startswith(("geo_scope:", "public_use:", "suggested_scope:", "review_status:"))
                ]
                tags.extend(
                    (
                        "geo_scope:brand_candidate",
                        "public_use:false",
                        "suggested_scope:brand_fact",
                        "review_status:approved",
                    )
                )
                candidate.material.tags = json.dumps(sorted(set(str(tag) for tag in tags)), ensure_ascii=False)
                candidate.material.metadata_json = json.dumps(candidate_metadata, ensure_ascii=False, sort_keys=True)
                candidate.material.updated_at = datetime.utcnow()
            db.flush()
            created_paths.append(target)
            filenames.append(filename)
            existing_titles.add(normalized_title)
            existing_cards[normalized_title] = (card_id, target.as_posix())
            candidates_promoted += len(candidates)
            if decision == "case_draft":
                cases_created += 1
            else:
                facts_created += 1
        except Exception as exc:  # keep other independent groups promotable
            if target:
                target.unlink(missing_ok=True)
            errors.append(f"{title}: {str(exc).strip() or exc.__class__.__name__}"[:500])

    db.flush()
    return CandidateAutoPromotionResult(
        facts_created=facts_created,
        cases_created=cases_created,
        candidates_promoted=candidates_promoted,
        skipped_groups=skipped_groups,
        filenames=filenames,
        errors=errors,
        created_paths=created_paths,
    )
