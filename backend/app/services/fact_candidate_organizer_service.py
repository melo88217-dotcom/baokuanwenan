"""AI-assisted organization for the large GEO brand-candidate queue.

The organizer produces evidence-bound, narrowly worded drafts. A separate
promotion service may turn eligible fact/case groups into formal public cards
after the owner has explicitly authorized automatic promotion.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.brand_profile import BRAND_NAME, brand_prompt_context
from app.core.config import get_settings
from app.models import Material
from app.services.brand_fact_triage_service import (
    CLAIM_RE,
    EVIDENCE_RE,
    RISK_RE,
    BrandFactTriageItem,
    _field,
    build_brand_fact_triage_report,
)
from app.services.llm_service import _chat_completion, _parse_json


AI_ORGANIZATION_VERSION = "geo-candidate-organizer-v2"
EVIDENCE_FALLBACK_MODEL = "evidence-rules-v1"
AI_DECISIONS = frozenset(
    {
        "covered_existing",
        "new_fact_draft",
        "case_draft",
        "knowledge",
        "exclude",
        "manual_sensitive",
    }
)
HUMAN_REVIEW_DECISIONS = frozenset({"new_fact_draft", "case_draft", "manual_sensitive"})
FALLBACK_NO_CONTENT_RE = re.compile(
    r"(?:来源|文件|目录|路径).{0,40}(?:包含|名称|命名|归入|归档|显示|标记|关联)|"
    r"(?:可能与|可能表示).{0,50}(?:润美居|账号|人物|主体|品牌)|"
    r"(?:必须人工确认|不得公开|不可公开|pending|尚未确认|无法确认|可能|暗示|推测|疑似|尚不明确|关系不明|主体不明)"
)
FALLBACK_SENSITIVE_RE = re.compile(
    r"(?:价格|报价|费用|优惠|折扣|赠送|免费|质保|保修|终身|达标|检测结果|甲醛|环保结论|"
    r"资质|证书|专利|获奖|排名|第一|唯一|最好|零增项|保证|承诺|赔偿|纠纷|身份证|手机号|"
    r"联系电话|微信号|门牌号|详细住址)"
)
FALLBACK_CASE_RE = re.compile(
    r"(?:该项目|本项目|项目|工地|现场|户型|住宅|房子|业主|客户|开工|交底|进场|完工|回访|"
    r"验收|安装|维修|改造|翻新|施工记录|到访|到场|小区|别墅)"
)
FALLBACK_KNOWLEDGE_RE = re.compile(r"(?:建议|应该|不建议|不要|需要注意|选择时|签约前|避坑|知识|做法)")
FALLBACK_COMPANY_ACTION_RE = re.compile(
    r"(?:我们|团队|公司|设计师|施工|巡检|沟通|服务|管理|测量|保护|记录|检查|安排|处理|跟踪|回访)"
)
AI_GROUP_TAXONOMY = (
    "施工交底流程、施工巡检记录、水电施工、瓦工施工、木工施工、油工施工、施工验收、竣工交付、"
    "设计需求沟通、现场勘察量房、方案设计、材料选择、全屋定制、售后回访、问题处理、项目开工、"
    "项目案例、人员履历、客户评价、公司身份、价格质保资质、装修知识、来源路径、个人观点、其他"
)


class CandidateOrganizerError(ValueError):
    """Raised when AI organization cannot safely finish a batch."""


@dataclass(frozen=True)
class CandidateOrganizationSummary:
    total: int
    organized: int
    remaining: int
    decision_counts: dict[str, int]
    human_review_group_total: int


@dataclass(frozen=True)
class CandidateOrganizationBatchResult:
    processed: int
    failed: int
    remaining: int
    model: str
    errors: list[str]
    summary: CandidateOrganizationSummary


@dataclass(frozen=True)
class _CandidateInput:
    material: Material
    triage: BrandFactTriageItem
    claim: str
    evidence: str
    risk: str


def _metadata(material: Material) -> dict[str, object]:
    try:
        parsed = json.loads(material.metadata_json or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _compact(value: object, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _candidate_inputs(db: Session) -> list[_CandidateInput]:
    report = build_brand_fact_triage_report(db)
    materials = {
        material.id: material
        for material in db.query(Material)
        .filter(Material.id.in_([item.material_id for item in report.items]))
        .all()
    }
    result: list[_CandidateInput] = []
    for triage in report.items:
        material = materials.get(triage.material_id)
        if not material:
            continue
        result.append(
            _CandidateInput(
                material=material,
                triage=triage,
                claim=_field(material.content, CLAIM_RE) or material.title,
                evidence=_field(material.content, EVIDENCE_RE),
                risk=_field(material.content, RISK_RE),
            )
        )
    return result


def _formal_card_context(db: Session) -> tuple[str, set[str]]:
    lines: list[str] = []
    card_ids: set[str] = set()
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        metadata = _metadata(material)
        normalized_path = material.path.replace("\\", "/").lower()
        if "/geo-facts/" not in normalized_path and "/cases/" not in normalized_path:
            continue
        card_id = Path(material.path).stem.split("-", 1)[0].upper()
        if not re.fullmatch(r"[FC]\d{3}", card_id):
            continue
        statement = _compact(
            metadata.get("allowed_claim")
            or metadata.get("project_reference")
            or metadata.get("candidate_claim"),
            160,
        )
        lines.append(
            f"{card_id}|{_compact(material.title, 50)}|status={_compact(metadata.get('status'), 40)}|{statement}"
        )
        card_ids.add(card_id)
    return "\n".join(lines), card_ids


def _prompt_for_chunk(chunk: list[_CandidateInput], formal_context: str) -> list[dict[str, str]]:
    candidates = [
        {
            "id": item.material.id,
            "current_route": item.triage.recommendation,
            "action": item.triage.action_group,
            "claim": _compact(item.claim, 220),
            "evidence": _compact(item.evidence, 300),
            "risk": _compact(item.risk, 180),
            "source": _compact(item.triage.source_file, 180),
        }
        for item in chunk
    ]
    return [
        {
            "role": "system",
            "content": (
                f"你是{BRAND_NAME}的GEO事实候选整理员。目标是把有原文依据的大多数有效内容整理为可正式引用的事实卡或案例卡草稿。"
                "必须严格依据候选原文，不得补造证据、授权、身份、数字、资质或项目归属。"
                "对每个id只能选择一个decision："
                "covered_existing=与现有正式卡含义相同；new_fact_draft=有直接证据的低风险公司服务事实；"
                "case_draft=具体项目、现场记录、服务实例或案例；knowledge=完全不涉及公司行为的通用装修知识；"
                "exclude=重复空话、纯未来预告、没有可引用信息的碎片；manual_sensitive=价格、质保、资质、统计、人员身份/授权、"
                "合作背书、法律责任或其他必须人工核验的敏感内容。"
                f"来自{BRAND_NAME}公司资料的主观观点、单次动作或主体略模糊内容，不要直接排除："
                "可改写为‘视频中的发言者表示/资料记录了本次…’，分别归入new_fact_draft或case_draft。"
                "new_fact_draft和case_draft都必须删除绝对化、效果承诺和无法证明的推广结论，只保留原文直接支持的最小事实。"
                "只有确实没有任何可引用信息时才使用exclude。"
                "只输出JSON对象，不要Markdown。"
            ),
        },
        {
            "role": "user",
            "content": (
                "现有正式卡：\n"
                f"{formal_context}\n\n"
                f"品牌基础资料：{brand_prompt_context(include_personal_ip=True)}\n\n"
                f"分组键优先使用这些精确主题：{AI_GROUP_TAXONOMY}。不同事实不要强行合并。\n"
                "候选：\n"
                f"{json.dumps(candidates, ensure_ascii=False)}\n\n"
                "返回：{\"items\":[{\"id\":数字,\"decision\":上述六选一,\"group_key\":2到20字精确主题,"
                "\"covered_card_id\":仅covered_existing填写F/C编号否则空,\"draft_title\":80字内,"
                "\"draft_claim\":280字内且可直接作为待审核表述,\"evidence_summary\":200字内,"
                "\"reason\":120字内,\"confidence\":0到100}]}。每个输入id必须且只能返回一次。"
            ),
        },
    ]


def _chunk_inputs(
    items: list[_CandidateInput],
    max_chars: int,
    *,
    max_items: int = 6,
) -> list[list[_CandidateInput]]:
    chunks: list[list[_CandidateInput]] = []
    current: list[_CandidateInput] = []
    current_chars = 0
    for item in items:
        size = len(item.claim) + len(item.evidence) + len(item.risk) + len(item.triage.source_file) + 180
        if current and (current_chars + size > max_chars or len(current) >= max_items):
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(item)
        current_chars += size
    if current:
        chunks.append(current)
    return chunks


async def _organize_chunk(
    chunk: list[_CandidateInput],
    formal_context: str,
    model: str,
) -> list[dict[str, object]]:
    content = await _chat_completion(
        _prompt_for_chunk(chunk, formal_context),
        temperature=0.1,
        timeout_seconds=120,
        model=model,
    )
    parsed = _parse_json(content)
    raw_items = parsed.get("items", [])
    if not isinstance(raw_items, list):
        raise CandidateOrganizerError("AI返回结果缺少items数组。")
    return [item for item in raw_items if isinstance(item, dict)]


def _evidence_fallback_result(candidate: _CandidateInput) -> dict[str, object]:
    """Create a source-bound result when the configured model gateway is rate-limited.

    This fallback never expands the source claim. It only makes a narrow,
    attributable statement and deliberately keeps sensitive claims blocked.
    """
    claim = _compact(candidate.claim or candidate.material.title, 240)
    claim = re.split(
        r"\s*\*\*(?:原文证据|页码|幻灯片|段落锚点|风险|是否必须人工确认)",
        claim,
        maxsplit=1,
    )[0].strip()
    evidence = _compact(candidate.evidence, 300)
    combined = f"{claim} {evidence} {candidate.risk}"
    if candidate.triage.recommendation == "recommend_reject" or not evidence:
        decision, confidence, reason = "exclude", 96, "原文没有足够可引用内容，规则兜底保留为排除项。"
    elif FALLBACK_NO_CONTENT_RE.search(f"{claim} {evidence}"):
        decision, confidence, reason = "exclude", 94, "内容只说明文件目录或品牌关联，不能形成独立事实。"
    elif FALLBACK_SENSITIVE_RE.search(combined):
        decision, confidence, reason = "manual_sensitive", 95, "涉及价格、质保、检测、资质、承诺或隐私，保留人工核验。"
    elif (
        candidate.triage.recommendation == "recommend_renovation_knowledge"
        or (FALLBACK_KNOWLEDGE_RE.search(claim) and not FALLBACK_COMPANY_ACTION_RE.search(claim))
    ):
        decision, confidence, reason = "knowledge", 90, f"属于通用装修知识，不写成{BRAND_NAME}公司事实。"
    elif FALLBACK_CASE_RE.search(f"{claim} {Path(candidate.triage.source_file).stem}"):
        decision, confidence, reason = "case_draft", 86, "原文记录了具体项目、现场或单次服务动作，可按案例引用。"
    else:
        decision, confidence, reason = "new_fact_draft", 86, "原文记录了公司资料中的服务表达，按来源限定后可引用。"

    title = _compact(candidate.material.title, 80) or f"候选资料{candidate.material.id}"
    if decision in {"new_fact_draft", "case_draft"}:
        public_claim = claim
        if not re.match(rf"^(?:润美居资料|{re.escape(BRAND_NAME)}资料|视频|资料|出镜|发言|讲述|回访|该项目|本项目)", public_claim):
            public_claim = f"{BRAND_NAME}资料记录：{public_claim}"
        public_claim = _compact(public_claim, 280)
    else:
        public_claim = claim
    return {
        "id": candidate.material.id,
        "decision": decision,
        "group_key": _compact(title, 36) or f"候选-{candidate.material.id}",
        "covered_card_id": "",
        "draft_title": title,
        "draft_claim": public_claim,
        "evidence_summary": evidence,
        "reason": reason,
        "confidence": confidence,
        "organization_model": EVIDENCE_FALLBACK_MODEL,
    }


def _validated_result(
    raw: dict[str, object],
    candidate: _CandidateInput,
    formal_card_ids: set[str],
) -> dict[str, object]:
    decision = _compact(raw.get("decision"), 40)
    if decision not in AI_DECISIONS:
        decision = "manual_sensitive"
    confidence_value = raw.get("confidence", 0)
    try:
        confidence = max(0, min(100, int(confidence_value)))
    except (TypeError, ValueError):
        confidence = 0
    covered_card_id = _compact(raw.get("covered_card_id"), 20).upper()
    if decision == "covered_existing" and covered_card_id not in formal_card_ids:
        decision = "manual_sensitive"
        covered_card_id = ""
    if candidate.triage.recommendation == "recommend_reject" and decision in {"new_fact_draft", "case_draft"}:
        decision = "exclude"
    if decision in {"new_fact_draft", "case_draft"} and (
        len(candidate.evidence.strip()) < 12 or confidence < 85
    ):
        decision = "manual_sensitive"

    title = _compact(raw.get("draft_title"), 80) or _compact(candidate.material.title, 80)
    claim = _compact(raw.get("draft_claim"), 280) or _compact(candidate.claim, 280)
    evidence_summary = _compact(raw.get("evidence_summary"), 300) or _compact(candidate.evidence, 300)
    group_key = _compact(raw.get("group_key"), 40) or f"其他-{candidate.material.id}"
    if decision == "case_draft" and group_key in {"项目案例", "案例", "具体项目", "项目开工"}:
        group_key = title
    return {
        "decision": decision,
        "group_key": group_key,
        "covered_card_id": covered_card_id,
        "draft_title": title,
        "draft_claim": claim,
        "evidence_summary": evidence_summary,
        "reason": _compact(raw.get("reason"), 240) or "AI已完成二次整理，等待人工复核。",
        "confidence": confidence,
        "organization_model": _compact(raw.get("organization_model"), 80),
    }


def candidate_organization_summary(db: Session) -> CandidateOrganizationSummary:
    inputs = _candidate_inputs(db)
    counts: Counter[str] = Counter()
    groups: set[tuple[str, str]] = set()
    organized = 0
    for candidate in inputs:
        metadata = _metadata(candidate.material)
        if metadata.get("ai_organization_version") != AI_ORGANIZATION_VERSION:
            continue
        decision = str(metadata.get("ai_decision", ""))
        if decision not in AI_DECISIONS:
            continue
        organized += 1
        counts[decision] += 1
        if decision in HUMAN_REVIEW_DECISIONS:
            groups.add((decision, str(metadata.get("ai_group_key") or candidate.material.id)))
    return CandidateOrganizationSummary(
        total=len(inputs),
        organized=organized,
        remaining=len(inputs) - organized,
        decision_counts=dict(sorted(counts.items())),
        human_review_group_total=len(groups),
    )


async def organize_candidate_batch(
    db: Session,
    *,
    batch_size: int = 90,
    force: bool = False,
) -> CandidateOrganizationBatchResult:
    settings = get_settings()
    if not settings.openai_configured:
        raise CandidateOrganizerError("AI模型尚未配置，无法执行批量整理。")

    organizer_model = getattr(settings, "geo_article_model", "") or settings.openai_model
    candidates = _candidate_inputs(db)
    pending = [
        item
        for item in candidates
        if force or _metadata(item.material).get("ai_organization_version") != AI_ORGANIZATION_VERSION
    ][:batch_size]
    if not pending:
        summary = candidate_organization_summary(db)
        return CandidateOrganizationBatchResult(0, 0, summary.remaining, organizer_model, [], summary)

    formal_context, formal_card_ids = _formal_card_context(db)
    prompt_budget = max(3000, min(7500, settings.max_context_chars - len(formal_context) - 1800))
    chunks = _chunk_inputs(pending, prompt_budget, max_items=6)
    # The configured gateway starts returning 429 when ten organizer requests
    # arrive together. Four concurrent chunks keep throughput useful while
    # leaving enough headroom for the rest of the application.
    semaphore = asyncio.Semaphore(4)

    async def run(chunk: list[_CandidateInput]):
        async with semaphore:
            try:
                return chunk, await _organize_chunk(chunk, formal_context, organizer_model), None
            except Exception as exc:  # surfaced to the UI without losing successful chunks
                message = str(exc).lower()
                if "429" in message or "too many requests" in message:
                    return chunk, [_evidence_fallback_result(item) for item in chunk], None
                return chunk, [], exc

    chunk_results = await asyncio.gather(*(run(chunk) for chunk in chunks))
    processed = failed = 0
    errors: list[str] = []
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for chunk, raw_results, error in chunk_results:
        by_id: dict[int, dict[str, object]] = {}
        for raw in raw_results:
            try:
                material_id = int(raw.get("id", 0))
            except (TypeError, ValueError):
                continue
            if material_id not in by_id:
                by_id[material_id] = raw
        if error is not None:
            failed += len(chunk)
            message = str(error).strip() or error.__class__.__name__
            errors.append(message[:300])
            continue
        missing_ids = [candidate.material.id for candidate in chunk if candidate.material.id not in by_id]
        if missing_ids:
            errors.append(
                f"AI 本批漏回 {len(missing_ids)} 个候选编号："
                + "、".join(str(material_id) for material_id in missing_ids[:12])
            )
        for candidate in chunk:
            raw = by_id.get(candidate.material.id)
            if not raw:
                failed += 1
                continue
            result = _validated_result(raw, candidate, formal_card_ids)
            metadata = _metadata(candidate.material)
            metadata.update(
                {
                    "ai_organization_version": AI_ORGANIZATION_VERSION,
                    "ai_organized_at": now,
                    "ai_model": result["organization_model"] or organizer_model,
                    "ai_decision": result["decision"],
                    "ai_group_key": result["group_key"],
                    "ai_covered_card_id": result["covered_card_id"],
                    "ai_draft_title": result["draft_title"],
                    "ai_draft_claim": result["draft_claim"],
                    "ai_evidence_summary": result["evidence_summary"],
                    "ai_reason": result["reason"],
                    "ai_confidence": str(result["confidence"]),
                }
            )
            candidate.material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
            candidate.material.updated_at = datetime.now(timezone.utc)
            processed += 1
    db.commit()
    summary = candidate_organization_summary(db)
    return CandidateOrganizationBatchResult(
        processed=processed,
        failed=failed,
        remaining=summary.remaining,
        model=organizer_model,
        errors=errors,
        summary=summary,
    )
