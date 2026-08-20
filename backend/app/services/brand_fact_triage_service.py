"""Read-only, conservative triage for pending brand-fact candidates.

This is deliberately an advisory tool.  It never changes ``review_status``,
``geo_scope`` or ``public_use``; a human reviewer still makes every brand-fact
approval.  Its job is to make that review queue smaller and more intelligible.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.brand_profile import BRAND_SOURCE_TERMS
from app.models import Material
from app.services.material_service import (
    DERIVED_GEO_SOURCE_KEY,
    OWNED_RUNMEIJU_BRAND_NAME,
    OWNED_RUNMEIJU_DIRECTORY_RULE,
    OWNED_RUNMEIJU_DISPLAY_NAME,
    OWNED_RUNMEIJU_SOURCE_PREFIX,
    is_owned_runmeiju_source_file,
    material_geo_scope,
    material_public_use,
    review_geo_evidence_material,
)


CLAIM_RE = re.compile(r"\*\*候选表述\*\*[：:]\s*(.*?)(?=\n\s*-\s*\*\*原文证据\*\*|\Z)", re.S)
EVIDENCE_RE = re.compile(r"\*\*原文证据\*\*[：:]\s*(.*?)(?=\n\s*-\s*\*\*(?:页码|风险|是否)|\Z)", re.S)
RISK_RE = re.compile(r"\*\*风险\*\*[：:]\s*(.*?)(?=\n\s*-\s*\*\*是否|\Z)", re.S)
SPACE_RE = re.compile(r"\s+")
PUNCTUATION_RE = re.compile(r"[\s，,。.!！?？：:；;、‘’“”\"'`()（）\[\]【】<>《》\-—_]+")

BRAND_TERMS = BRAND_SOURCE_TERMS
OWNED_BRAND_NAME = OWNED_RUNMEIJU_BRAND_NAME
OWNED_TEAM_DISPLAY_NAME = OWNED_RUNMEIJU_DISPLAY_NAME
STRONG_COMPANY_SUBJECT_TERMS = ("我公司", "我们公司", "本公司", "我们团队", "咱们公司")
OWNED_ZHUANGXIU_SOURCE_PREFIX = OWNED_RUNMEIJU_SOURCE_PREFIX
OWNED_SOURCE_ATTRIBUTION_RULE = "owner_confirmed_zhuangxiu_strong_company_subject_v1"
OWNED_SERVICE_ACTION_ATTRIBUTION_RULE = "owner_confirmed_zhuangxiu_service_action_v1"
OWNED_ATTRIBUTION_RULES = frozenset(
    {
        OWNED_RUNMEIJU_DIRECTORY_RULE,
        OWNED_SOURCE_ATTRIBUTION_RULE,
        OWNED_SERVICE_ACTION_ATTRIBUTION_RULE,
    }
)
AUTO_APPROVAL_RULE = "high_confidence_owned_zhuangxiu_brand_fact_v1"
COMPANY_SOURCE_TRIAGE_RULE = "owner_confirmed_zhuangxiu_content_triage_v1"
COMPANY_SOURCE_BRAND_FACT_PROMOTION_RULE = "owner_authorized_zhuangxiu_non_high_risk_brand_facts_v1"
ACTION_GROUPS = {
    "量房": ("量房", "上门测量"),
    "方案设计": ("方案沟通", "设计方案", "方案设计", "平面方案", "设计沟通"),
    "选材": ("选材", "材料选择", "选材料"),
    "施工": ("施工", "开工", "工地", "拆改", "安装"),
    "验收": ("验收", "质检", "交付", "完工"),
    "售后": ("售后", "维修", "保修", "回访"),
    "报价服务": ("报价", "预算", "费用", "价格"),
}
HIGH_RISK_TERMS = ("报价", "预算", "费用", "价格", "万元", "保证", "承诺", "资质", "第一", "最好")
GENERAL_KNOWLEDGE_TERMS = ("应该", "建议", "需要", "可以", "避免", "注意", "做法", "原则", "考虑")
SOURCE_PATH_MARKERS = ("source_file:", "raw/videos/", "来源文件名", "文件路径", "目录命名")


@dataclass(frozen=True)
class BrandFactTriageItem:
    material_id: int
    title: str
    source_file: str
    recommendation: str
    confidence: int
    action_group: str
    reasons: list[str]
    duplicate_key: str
    brand_attribution: str = ""
    attribution_phrase: str = ""
    attribution_rule: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class BrandFactDuplicateCluster:
    duplicate_key: str
    action_group: str
    recommendation: str
    material_ids: list[int]
    representative_id: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class BrandFactTriageReport:
    generated_at: str
    pending_brand_candidate_total: int
    recommendation_counts: dict[str, int]
    action_group_counts: dict[str, int]
    strict_duplicate_clusters: list[BrandFactDuplicateCluster]
    strict_duplicate_item_total: int
    items: list[BrandFactTriageItem]

    def to_dict(self) -> dict[str, object]:
        return {
            "generated_at": self.generated_at,
            "mode": "advisory_only",
            "guarantees": [
                "Does not modify review_status, geo_scope, public_use, tags, metadata_json, or source materials.",
                "A recommendation to review is not an approval and cannot be used as public brand evidence.",
                "Duplicate clusters use exact normalized claim text only; they are not semantic similarity groups.",
            ],
            "pending_brand_candidate_total": self.pending_brand_candidate_total,
            "recommendation_counts": self.recommendation_counts,
            "action_group_counts": self.action_group_counts,
            "strict_duplicate_clusters": [cluster.to_dict() for cluster in self.strict_duplicate_clusters],
            "strict_duplicate_item_total": self.strict_duplicate_item_total,
            "items": [item.to_dict() for item in self.items],
        }


@dataclass(frozen=True)
class StrongCompanyAttributionResult:
    scanned: int = 0
    attributed: int = 0
    unchanged: int = 0


@dataclass(frozen=True)
class OwnedServiceActionAttributionResult:
    scanned: int = 0
    attributed: int = 0
    unchanged: int = 0


@dataclass(frozen=True)
class OwnedDirectoryAttributionResult:
    scanned: int = 0
    attributed: int = 0
    unchanged: int = 0


@dataclass(frozen=True)
class BrandCandidateClassificationResult:
    """Counts from the non-publishing company-source content classifier."""

    scanned: int = 0
    classified: int = 0
    unchanged: int = 0
    brand_review: int = 0
    knowledge_review: int = 0
    rejected: int = 0
    needs_content_classification: int = 0


@dataclass(frozen=True)
class CompanySourceBrandFactPromotionResult:
    """Outcome of the owner's non-high-risk company-source authorization."""

    scanned: int = 0
    promoted: int = 0
    rejected_high_risk: int = 0
    rejected_source_only: int = 0
    service_evidence: int = 0
    content_topic_evidence: int = 0


@dataclass(frozen=True)
class AutoBrandFactApprovalResult:
    scanned: int = 0
    approved: int = 0
    skipped: int = 0


@dataclass(frozen=True)
class BrandFactReviewSampleItem:
    sample_number: int
    material_id: int
    source_file: str
    action_group: str
    brand_attribution: str
    attribution_phrase: str
    confidence: int
    candidate_claim: str
    source_evidence: str
    risk_note: str
    reviewer_decision: str = ""
    reviewer_note: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class BrandFactReviewBatch:
    batch_id: str
    label: str
    action_group: str
    attribution_kind: str
    material_ids: list[int]

    @property
    def item_count(self) -> int:
        return len(self.material_ids)


@dataclass(frozen=True)
class LegacyPromotionDemotionResult:
    scanned: int
    demoted: int


def _metadata(material: Material) -> dict[str, object]:
    try:
        parsed = json.loads(material.metadata_json or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _evidence_tags(material: Material, *, scope: str, suggested_scope: str) -> str:
    """Update only GEO control tags, retaining any unrelated audit tags."""
    try:
        tags = json.loads(material.tags or "[]")
    except json.JSONDecodeError:
        tags = []
    retained = {
        str(tag)
        for tag in tags
        if not str(tag).startswith(("geo_scope:", "public_use:", "suggested_scope:", "review_status:"))
    }
    retained.update(
        {
            f"geo_scope:{scope}",
            "public_use:false",
            f"suggested_scope:{suggested_scope}",
            "review_status:pending",
        }
    )
    return json.dumps(sorted(retained), ensure_ascii=False)


def _field(content: str, pattern: re.Pattern[str]) -> str:
    matched = pattern.search(content or "")
    return SPACE_RE.sub(" ", matched.group(1)).strip() if matched else ""


def _action_group(text: str) -> str:
    for group, terms in ACTION_GROUPS.items():
        if any(term in text for term in terms):
            return group
    return "未识别动作"


def _normalized_claim_key(claim: str, action_group: str) -> str:
    normalized = PUNCTUATION_RE.sub("", claim).lower()
    normalized = normalized.replace(OWNED_BRAND_NAME, "润美居").replace("润美居装饰", "润美居")
    digest = hashlib.sha256(f"{action_group}|{normalized}".encode("utf-8")).hexdigest()[:16]
    return f"{action_group}:{digest}"


def _has_direct_brand(text: str) -> bool:
    return any(term in text for term in BRAND_TERMS)


def _strong_company_subject(text: str) -> str:
    return next((term for term in STRONG_COMPANY_SUBJECT_TERMS if term in text), "")


def _is_owned_zhuangxiu_source(metadata: dict[str, object]) -> bool:
    return is_owned_runmeiju_source_file(str(metadata.get("source_file", "")))


def _has_owned_source_attribution(metadata: dict[str, object]) -> bool:
    return (
        metadata.get("brand_attribution") == OWNED_BRAND_NAME
        and (
            metadata.get("brand_attribution_rule") in OWNED_ATTRIBUTION_RULES
            or metadata.get("brand_company_source_rule") == OWNED_RUNMEIJU_DIRECTORY_RULE
        )
    )


def _is_source_path_only(claim: str, evidence: str, risk: str) -> bool:
    evidence_lower = evidence.lower()
    return (
        any(marker in evidence_lower for marker in SOURCE_PATH_MARKERS[:2])
        or "来源文件名" in claim
        or ("文件路径" in risk and "不能直接" in risk)
    )


def _promotion_assessment(material: Material) -> tuple[str, str, str, str]:
    """Return the retained evidence fields used for the batch safety gate."""
    claim = _field(material.content, CLAIM_RE) or material.title
    evidence = _field(material.content, EVIDENCE_RE)
    risk = _field(material.content, RISK_RE)
    # Most first-level knowledge rows do not carry the structured fields above.
    # Include their text so price/guarantee/qualification wording is still held
    # back under the owner's high-risk exclusion.
    assessment = "\n".join((claim, evidence, risk, material.summary, material.content))
    return claim, evidence, risk, assessment


def _triage_material(material: Material) -> BrandFactTriageItem:
    metadata = _metadata(material)
    claim = _field(material.content, CLAIM_RE) or material.title
    evidence = _field(material.content, EVIDENCE_RE)
    risk = _field(material.content, RISK_RE)
    combined = "\n".join((claim, evidence, risk))
    action_group = _action_group(combined)
    duplicate_key = _normalized_claim_key(claim, action_group)
    attribution_phrase = str(metadata.get("brand_attribution_phrase", ""))

    if _is_source_path_only(claim, evidence, risk):
        recommendation, confidence, reasons = (
            "recommend_reject",
            99,
            ["证据仅来自文件名或路径，不能证明品牌关系或品牌事实。"],
        )
    elif any(term in combined for term in HIGH_RISK_TERMS):
        recommendation, confidence, reasons = (
            "recommend_reject",
            96,
            ["涉及价格、承诺、资质或绝对化表述，不能作为未经核验的品牌事实。"],
        )
    elif _has_owned_source_attribution(metadata):
        attribution_rule = metadata.get("brand_attribution_rule")
        attribution_phrase = attribution_phrase or "公司目录来源"
        attribution_reason = (
            "该素材位于用户确认的 raw/videos/zhuangxiu 公司素材目录，"
            f"对外统一归属为{OWNED_BRAND_NAME}。"
            if attribution_rule == OWNED_RUNMEIJU_DIRECTORY_RULE
            else (
                f"自有 zhuangxiu 视频来源中出现强主体词“{attribution_phrase}”，"
                f"已按用户确认规则归属到{OWNED_BRAND_NAME}。"
                if attribution_rule == OWNED_SOURCE_ATTRIBUTION_RULE
                else f"自有 zhuangxiu 视频来源中识别到“{attribution_phrase}”装修服务动作，"
                f"已按用户确认规则归属到{OWNED_BRAND_NAME}。"
            )
        )
        if action_group != "未识别动作":
            recommendation, confidence, reasons = (
                "recommend_brand_review",
                88,
                [
                    attribution_reason,
                    "已识别到装修服务动作；可进入品牌事实抽样批审，但仍不得自动公开。",
                ],
            )
        elif any(term in claim for term in GENERAL_KNOWLEDGE_TERMS):
            recommendation, confidence, reasons = (
                "recommend_renovation_knowledge",
                82,
                [
                    attribution_reason,
                    "内容缺少可验证的服务动作，按装修专业知识处理，不作为品牌事实。",
                ],
            )
        else:
            recommendation, confidence, reasons = (
                "needs_content_classification",
                80,
                [
                    attribution_reason,
                    "公司来源已确认，但内容没有可识别的服务动作或通用知识结论，需要继续做内容分流。",
                ],
            )
    elif (
        _has_direct_brand(combined)
        and action_group != "未识别动作"
        and "source_file:" not in evidence.lower()
        and ("“" in evidence or "\"" in evidence)
        and not any(term in risk for term in ("无法证明", "不能据此", "不能直接", "关系不明"))
    ):
        recommendation, confidence, reasons = (
            "recommend_brand_review",
            82,
            ["原文直接出现品牌名、可识别服务动作和可定位的转写证据。", "仍须人工核验后才能成为品牌事实。"],
        )
    elif (
        not _has_direct_brand(combined)
        and action_group != "未识别动作"
        and any(term in claim for term in GENERAL_KNOWLEDGE_TERMS)
        and not any(
            phrase in risk
            for phrase in ("公司关系无法证明", "品牌关系无法证明", "任职关系", "主体不明")
        )
    ):
        recommendation, confidence, reasons = (
            "recommend_renovation_knowledge",
            78,
            ["内容是可迁移的装修方法或注意事项，不含可核验的品牌归属。", "转为装修知识前仍应按知识审核规则确认。"],
        )
    else:
        recommendation, confidence, reasons = (
            "needs_source_verification",
            90,
            ["候选含有服务或经历表述，但缺少可核验的品牌主体、授权或直接归属证据。"],
        )

    return BrandFactTriageItem(
        material_id=material.id,
        title=material.title,
        source_file=str(metadata.get("source_file", "")),
        recommendation=recommendation,
        confidence=confidence,
        action_group=action_group,
        reasons=reasons,
        duplicate_key=duplicate_key,
        brand_attribution=str(metadata.get("brand_attribution", "")),
        attribution_phrase=attribution_phrase,
        attribution_rule=str(metadata.get("brand_attribution_rule", "")),
    )


def _is_pending_brand_candidate(material: Material) -> bool:
    metadata = _metadata(material)
    return (
        not material.is_deleted
        and material.source_key == DERIVED_GEO_SOURCE_KEY
        and metadata.get("derived_geo_evidence") == "true"
        and metadata.get("suggested_scope") == "brand_fact"
        and metadata.get("review_status") == "pending"
        and material_geo_scope(material) == "brand_candidate"
        and not material_public_use(material)
    )


def _is_pending_geo_evidence(material: Material) -> bool:
    """Return any non-public derived evidence still awaiting a review lane."""
    metadata = _metadata(material)
    return (
        not material.is_deleted
        and material.source_key == DERIVED_GEO_SOURCE_KEY
        and metadata.get("derived_geo_evidence") == "true"
        and metadata.get("review_status") == "pending"
        and material_geo_scope(material) in {"brand_candidate", "pending"}
        and not material_public_use(material)
    )


def apply_owned_directory_company_attribution(db: Session) -> OwnedDirectoryAttributionResult:
    """Tag every pending GEO row from the user-confirmed company directory.

    This is deliberately classification-only. It never changes review status,
    GEO scope, public-use permission, or the original source material. The
    subsequent triage still separates service facts, general knowledge, and
    high-risk claims.
    """
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    result = OwnedDirectoryAttributionResult(scanned=0, attributed=0, unchanged=0)
    for material in candidates:
        if not _is_pending_geo_evidence(material):
            continue
        result = OwnedDirectoryAttributionResult(
            scanned=result.scanned + 1,
            attributed=result.attributed,
            unchanged=result.unchanged,
        )
        metadata = _metadata(material)
        if not _is_owned_zhuangxiu_source(metadata):
            continue
        already_classified = (
            metadata.get("brand_attribution") == OWNED_BRAND_NAME
            and metadata.get("brand_display_name") == OWNED_TEAM_DISPLAY_NAME
            and metadata.get("brand_company_source_rule") == OWNED_RUNMEIJU_DIRECTORY_RULE
        )
        if already_classified:
            result = OwnedDirectoryAttributionResult(
                scanned=result.scanned,
                attributed=result.attributed,
                unchanged=result.unchanged + 1,
            )
            continue
        existing_rule = metadata.get("brand_attribution_rule")
        metadata.update(
            {
                "brand_attribution": OWNED_BRAND_NAME,
                "brand_display_name": OWNED_TEAM_DISPLAY_NAME,
                "brand_attribution_phrase": str(
                    metadata.get("brand_attribution_phrase") or "公司目录来源"
                ),
                "brand_attribution_rule": (
                    existing_rule
                    if existing_rule in {OWNED_SOURCE_ATTRIBUTION_RULE, OWNED_SERVICE_ACTION_ATTRIBUTION_RULE}
                    else OWNED_RUNMEIJU_DIRECTORY_RULE
                ),
                "brand_company_source_rule": OWNED_RUNMEIJU_DIRECTORY_RULE,
                "brand_attribution_scope": OWNED_ZHUANGXIU_SOURCE_PREFIX,
                "brand_attribution_status": "owner_confirmed_company_source_pending_review",
                "brand_attributed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
        material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        material.updated_at = datetime.now(timezone.utc)
        result = OwnedDirectoryAttributionResult(
            scanned=result.scanned,
            attributed=result.attributed + 1,
            unchanged=result.unchanged,
        )
    return result


def apply_company_source_content_triage(db: Session) -> BrandCandidateClassificationResult:
    """Persist the safe, non-publishing split for company-directory candidates.

    Brand-service statements remain brand candidates for a later human batch
    review. General renovation advice is routed into the pending knowledge lane.
    Rejected and ambiguous material stays pending with an explicit reason; none
    of these paths can make a material public or approved.
    """
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    scanned = classified = unchanged = 0
    brand_review = knowledge_review = rejected = needs_content_classification = 0
    for material in candidates:
        if not _is_pending_brand_candidate(material):
            continue
        metadata = _metadata(material)
        if not _is_owned_zhuangxiu_source(metadata):
            continue
        scanned += 1
        triage = _triage_material(material)
        recommendation = triage.recommendation
        if recommendation == "recommend_renovation_knowledge":
            desired_scope = "pending"
            desired_suggested_scope = "renovation_knowledge"
            knowledge_review += 1
        else:
            desired_scope = "brand_candidate"
            desired_suggested_scope = "brand_fact"
            if recommendation == "recommend_brand_review":
                brand_review += 1
            elif recommendation == "recommend_reject":
                rejected += 1
            else:
                needs_content_classification += 1

        desired_tags = _evidence_tags(
            material,
            scope=desired_scope,
            suggested_scope=desired_suggested_scope,
        )
        desired_values = {
            "triage_rule": COMPANY_SOURCE_TRIAGE_RULE,
            "triage_recommendation": recommendation,
            "triage_confidence": str(triage.confidence),
            "triage_action_group": triage.action_group,
            "triage_reasons": triage.reasons,
            "triage_status": "pending_human_review",
            "suggested_scope": desired_suggested_scope,
            "review_status": "pending",
        }
        if material.tags == desired_tags and all(metadata.get(key) == value for key, value in desired_values.items()):
            unchanged += 1
            continue
        metadata.update(desired_values)
        metadata["triaged_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        material.tags = desired_tags
        material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        material.updated_at = datetime.now(timezone.utc)
        classified += 1

    return BrandCandidateClassificationResult(
        scanned=scanned,
        classified=classified,
        unchanged=unchanged,
        brand_review=brand_review,
        knowledge_review=knowledge_review,
        rejected=rejected,
        needs_content_classification=needs_content_classification,
    )


def promote_owner_authorized_company_source_facts(db: Session) -> CompanySourceBrandFactPromotionResult:
    """Deprecated safety shim: raw video evidence can no longer auto-promote.

    It remains callable for backwards compatibility, but intentionally leaves
    all candidates untouched. Formal Obsidian fact and case cards are now the
    only source permitted to support a public GEO company conclusion.
    """
    return CompanySourceBrandFactPromotionResult(
        scanned=0,
        promoted=0,
        rejected_high_risk=0,
        rejected_source_only=0,
        service_evidence=0,
        content_topic_evidence=0,
    )


def demote_legacy_auto_promoted_company_source_facts(db: Session) -> LegacyPromotionDemotionResult:
    """Return legacy raw-transcript public rows to review-only candidates.

    This preserves the transcript and audit metadata. It only touches rows
    generated from video evidence which still lacks source review approval.
    Formal fact cards and cases supplied from the Obsidian company directory
    use a different source key and are never touched.
    """
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    scanned = demoted = 0
    for material in candidates:
        metadata = _metadata(material)
        if metadata.get("derived_geo_evidence") != "true":
            continue
        if material_geo_scope(material) != "brand_fact" or not material_public_use(material):
            continue
        if metadata.get("source_review_status") == "approved":
            continue
        scanned += 1
        metadata.update(
            {
                "review_status": "pending",
                "legacy_auto_promotion_reversed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "legacy_auto_promotion_rule": COMPANY_SOURCE_BRAND_FACT_PROMOTION_RULE,
                "publication_block_reason": "raw_video_candidate_requires_formal_fact_or_case_card",
            }
        )
        material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        material.tags = _evidence_tags(material, scope="brand_candidate", suggested_scope="brand_fact")
        material.updated_at = datetime.now(timezone.utc)
        demoted += 1
    return LegacyPromotionDemotionResult(scanned=scanned, demoted=demoted)


def apply_strong_company_attribution(db: Session) -> StrongCompanyAttributionResult:
    """Persist the user-approved brand attribution without approving evidence.

    This only applies to pending derived brand candidates whose retained
    ``source_file`` is inside the user-owned zhuangxiu video area and whose
    extracted evidence contains a strong company subject such as ``我公司``.
    It intentionally leaves ``review_status``, ``geo_scope``, ``public_use``
    and tags unchanged.
    """
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    result = StrongCompanyAttributionResult(scanned=0, attributed=0, unchanged=0)
    for material in candidates:
        if not _is_pending_brand_candidate(material):
            continue
        result = StrongCompanyAttributionResult(
            scanned=result.scanned + 1,
            attributed=result.attributed,
            unchanged=result.unchanged,
        )
        metadata = _metadata(material)
        if not _is_owned_zhuangxiu_source(metadata):
            continue
        phrase = _strong_company_subject(material.content)
        if not phrase:
            continue
        if _has_owned_source_attribution(metadata) and metadata.get("brand_attribution_phrase") == phrase:
            result = StrongCompanyAttributionResult(
                scanned=result.scanned,
                attributed=result.attributed,
                unchanged=result.unchanged + 1,
            )
            continue
        metadata.update(
            {
                "brand_attribution": OWNED_BRAND_NAME,
                "brand_attribution_phrase": phrase,
                "brand_attribution_rule": OWNED_SOURCE_ATTRIBUTION_RULE,
                "brand_attribution_scope": OWNED_ZHUANGXIU_SOURCE_PREFIX,
                "brand_attribution_status": "owner_confirmed_pending_review",
                "brand_attributed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
        material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        material.updated_at = datetime.now(timezone.utc)
        result = StrongCompanyAttributionResult(
            scanned=result.scanned,
            attributed=result.attributed + 1,
            unchanged=result.unchanged,
        )
    return result


def apply_owned_service_action_attribution(db: Session) -> OwnedServiceActionAttributionResult:
    """Persist the user-confirmed ownership rule for unbranded service actions.

    A local ``raw/videos/zhuangxiu`` source with a recognized renovation
    service action is treated as belonging to 长春润美居装饰 even when the
    transcript omits the brand name and strong company-subject wording.
    Approval is still delegated to the separate low-risk gate.
    """
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    result = OwnedServiceActionAttributionResult(scanned=0, attributed=0, unchanged=0)
    no_action = _action_group("")
    for material in candidates:
        if not _is_pending_brand_candidate(material):
            continue
        result = OwnedServiceActionAttributionResult(
            scanned=result.scanned + 1,
            attributed=result.attributed,
            unchanged=result.unchanged,
        )
        metadata = _metadata(material)
        claim = _field(material.content, CLAIM_RE) or material.title
        evidence = _field(material.content, EVIDENCE_RE)
        risk = _field(material.content, RISK_RE)
        combined = "\n".join((claim, evidence, risk))
        action_group = _action_group(combined)
        if (
            not _is_owned_zhuangxiu_source(metadata)
            or action_group == no_action
            or _has_owned_source_attribution(metadata)
            or _has_direct_brand(evidence)
            or _strong_company_subject(combined)
        ):
            continue
        metadata.update(
            {
                "brand_attribution": OWNED_BRAND_NAME,
                "brand_attribution_phrase": action_group,
                "brand_attribution_rule": OWNED_SERVICE_ACTION_ATTRIBUTION_RULE,
                "brand_attribution_scope": OWNED_ZHUANGXIU_SOURCE_PREFIX,
                "brand_attribution_status": "owner_confirmed_pending_review",
                "brand_attributed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
        material.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
        material.updated_at = datetime.now(timezone.utc)
        result = OwnedServiceActionAttributionResult(
            scanned=result.scanned,
            attributed=result.attributed + 1,
            unchanged=result.unchanged,
        )
    return result


def build_brand_fact_triage_report(db: Session) -> BrandFactTriageReport:
    """Inspect pending brand candidates without writing to the database."""
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    items = [_triage_material(material) for material in candidates if _is_pending_brand_candidate(material)]
    by_key: dict[str, list[BrandFactTriageItem]] = defaultdict(list)
    for item in items:
        by_key[item.duplicate_key].append(item)

    clusters = [
        BrandFactDuplicateCluster(
            duplicate_key=key,
            action_group=group[0].action_group,
            recommendation=group[0].recommendation,
            material_ids=[item.material_id for item in group],
            representative_id=group[0].material_id,
        )
        for key, group in by_key.items()
        if len(group) > 1
    ]
    clusters.sort(key=lambda cluster: (-len(cluster.material_ids), cluster.representative_id))

    return BrandFactTriageReport(
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        pending_brand_candidate_total=len(items),
        recommendation_counts=dict(sorted(Counter(item.recommendation for item in items).items())),
        action_group_counts=dict(sorted(Counter(item.action_group for item in items).items())),
        strict_duplicate_clusters=clusters,
        strict_duplicate_item_total=sum(len(cluster.material_ids) for cluster in clusters),
        items=items,
    )


def _source_balanced_select(
    candidates: list[tuple[Material, BrandFactTriageItem]],
    size: int,
    seed: int,
) -> list[tuple[Material, BrandFactTriageItem]]:
    grouped: dict[str, list[tuple[Material, BrandFactTriageItem]]] = defaultdict(list)
    for material, triage in candidates:
        grouped[triage.source_file or material.path].append((material, triage))

    rng = random.Random(seed)
    source_keys = list(grouped)
    rng.shuffle(source_keys)
    for source_key in source_keys:
        rng.shuffle(grouped[source_key])

    selected: list[tuple[Material, BrandFactTriageItem]] = []
    while source_keys and len(selected) < size:
        next_round: list[str] = []
        for source_key in source_keys:
            if len(selected) >= size:
                break
            selected.append(grouped[source_key].pop())
            if grouped[source_key]:
                next_round.append(source_key)
        source_keys = next_round
    return selected


def build_brand_fact_review_sample(
    db: Session,
    size: int = 100,
    seed: int = 20260726,
) -> list[BrandFactReviewSampleItem]:
    """Create a deterministic, source-balanced human review sample.

    The result is read-only.  It first includes the owner-confirmed strong
    company-subject candidates so the newly added attribution rule is actually
    validated.  Remaining slots are source-balanced: one random candidate per
    source file before a second candidate from any source, so a prolific
    account cannot dominate the validation sample.
    """
    if size <= 0:
        return []
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    review_candidates: list[tuple[Material, BrandFactTriageItem]] = []
    for material in candidates:
        if not _is_pending_brand_candidate(material):
            continue
        triage = _triage_material(material)
        if triage.recommendation == "recommend_brand_review":
            review_candidates.append((material, triage))

    attributed = [
        candidate
        for candidate in review_candidates
        if candidate[1].brand_attribution == OWNED_BRAND_NAME
    ]
    selected = _source_balanced_select(attributed, size=size, seed=seed)
    selected_ids = {material.id for material, _ in selected}
    remaining = [candidate for candidate in review_candidates if candidate[0].id not in selected_ids]
    selected.extend(_source_balanced_select(remaining, size=size - len(selected), seed=seed + 1))

    result: list[BrandFactReviewSampleItem] = []
    for number, (material, triage) in enumerate(selected, start=1):
        result.append(
            BrandFactReviewSampleItem(
                sample_number=number,
                material_id=material.id,
                source_file=triage.source_file,
                action_group=triage.action_group,
                brand_attribution=triage.brand_attribution,
                attribution_phrase=triage.attribution_phrase,
                confidence=triage.confidence,
                candidate_claim=_field(material.content, CLAIM_RE) or material.title,
                source_evidence=_field(material.content, EVIDENCE_RE),
                risk_note=_field(material.content, RISK_RE),
            )
        )
    return result


def build_brand_fact_review_batches(db: Session, batch_size: int = 10) -> list[BrandFactReviewBatch]:
    """Build stable, human-confirmed batches for brand-fact approval.

    The batches are a presentation of pending recommendations only. Calling
    this function never changes approval or publication state.
    """
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    grouped: dict[tuple[str, str], list[BrandFactTriageItem]] = defaultdict(list)
    for material in candidates:
        if not _is_pending_brand_candidate(material):
            continue
        item = _triage_material(material)
        if item.recommendation != "recommend_brand_review":
            continue
        attribution_kind = (
            "公司目录来源"
            if item.attribution_rule == OWNED_RUNMEIJU_DIRECTORY_RULE
            else "强主体词归属"
            if item.brand_attribution == OWNED_BRAND_NAME
            else "直接品牌证据"
        )
        grouped[(attribution_kind, item.action_group)].append(item)

    batches: list[BrandFactReviewBatch] = []
    for attribution_kind, action_group in sorted(
        grouped,
        key=lambda key: (key[0] not in {"公司目录来源", "强主体词归属"}, key[0], key[1]),
    ):
        items = sorted(grouped[(attribution_kind, action_group)], key=lambda item: (item.source_file, item.material_id))
        for offset in range(0, len(items), batch_size):
            chunk = items[offset : offset + batch_size]
            digest = hashlib.sha256(
                ",".join(str(item.material_id) for item in chunk).encode("utf-8")
            ).hexdigest()[:12]
            batches.append(
                BrandFactReviewBatch(
                    batch_id=f"brand-fact-{digest}",
                    label=f"{attribution_kind} · {action_group} · 第 {offset // batch_size + 1} 批",
                    action_group=action_group,
                    attribution_kind=attribution_kind,
                    material_ids=[item.material_id for item in chunk],
                )
            )
    return batches


def approve_brand_fact_review_batch(db: Session, batch_id: str) -> BrandFactReviewBatch:
    """Approve one displayed batch only after the reviewer explicitly clicks it."""
    batch = next((item for item in build_brand_fact_review_batches(db) if item.batch_id == batch_id), None)
    if not batch:
        raise LookupError("Review batch not found or it is no longer pending.")
    try:
        for material_id in batch.material_ids:
            review_geo_evidence_material(db, material_id, "approve_brand_fact", commit=False)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return batch


def _is_auto_approvable_brand_fact(material: Material) -> bool:
    """Keep automatic approval narrower than the human review recommendation."""
    if not _is_pending_brand_candidate(material):
        return False
    metadata = _metadata(material)
    if not _is_owned_zhuangxiu_source(metadata):
        return False
    claim = _field(material.content, CLAIM_RE) or material.title
    evidence = _field(material.content, EVIDENCE_RE)
    risk = _field(material.content, RISK_RE)
    combined = "\n".join((claim, evidence, risk))
    if any(term in combined for term in HIGH_RISK_TERMS):
        return False
    if _action_group(combined) == "未识别动作":
        return False
    if metadata.get("brand_attribution_rule") == OWNED_SERVICE_ACTION_ATTRIBUTION_RULE:
        return True
    if metadata.get("brand_attribution_rule") == OWNED_SOURCE_ATTRIBUTION_RULE:
        return bool(_strong_company_subject(combined))
    return (
        _has_direct_brand(evidence)
        and ("“" in evidence or "\"" in evidence)
        and not any(term in risk for term in ("无法证明", "不能据此", "不能直接", "关系不明"))
    )


def auto_approve_high_confidence_brand_facts(db: Session) -> AutoBrandFactApprovalResult:
    """Apply the user-authorized low-risk automatic approval rule.

    Every approved row gets an explicit audit rule and timestamp.  This is a
    local database mutation: approved rows become public brand facts.
    """
    candidates = (
        db.query(Material)
        .filter(Material.is_deleted.is_(False), Material.source_key == DERIVED_GEO_SOURCE_KEY)
        .order_by(Material.id)
        .all()
    )
    eligible = [material for material in candidates if _is_pending_brand_candidate(material)]
    approved = 0
    try:
        for material in eligible:
            if not _is_auto_approvable_brand_fact(material):
                continue
            reviewed = review_geo_evidence_material(db, material.id, "approve_brand_fact", commit=False)
            metadata = _metadata(reviewed)
            metadata.update(
                {
                    "auto_approval_rule": AUTO_APPROVAL_RULE,
                    "auto_approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "auto_approval_basis": "owned_zhuangxiu_source + brand_identity + service_action + low_risk",
                }
            )
            reviewed.metadata_json = json.dumps(metadata, ensure_ascii=False, sort_keys=True)
            approved += 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    return AutoBrandFactApprovalResult(
        scanned=len(eligible),
        approved=approved,
        skipped=len(eligible) - approved,
    )
