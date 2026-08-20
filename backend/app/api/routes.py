from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.brand_profile import BRAND_NAME
from app.db import get_db
from app.models import FinishedPost, Generation, Material
from app.schemas import (
    AICandidateAutoPromotionRequest,
    AICandidateAutoPromotionResponse,
    AICandidateOrganizationRequest,
    AICandidateOrganizationResponse,
    BrandFactReviewBatchApprovalOut,
    BrandFactReviewBatchOut,
    ConfigStatus,
    CopyCheckRequest,
    CopyGenerateRequest,
    DescriptionGenerateRequest,
    DescriptionIntentSuggestRequest,
    DescriptionIntentSuggestion,
    FrameworkExtractRequest,
    FrameworkExtractResult,
    FinishedPostIn,
    FinishedPostOut,
    GeneratedCopy,
    GeneratedDescription,
    GeneratedGeoArticle,
    FormalFactCardCreateRequest,
    FormalFactCardCreateResponse,
    FormalEvidenceCardReviewRequest,
    FormalEvidenceCardReviewResponse,
    GeoEvidenceCardListResponse,
    GeoArticleGenerateRequest,
    GeoArticleEvidenceStatus,
    GeoEvidenceReviewRequest,
    GeoFactCandidateListResponse,
    MaterialOut,
    MaterialSearchResponse,
    MaterialSourceStatus,
    SafetyReport,
    SyncResult,
    TopicSuggestRequest,
    TopicSuggestion,
    VideoAnalyzeRequest,
    VideoAnalyzeResult,
    VideoReferenceOut,
)
from app.services.brand_fact_triage_service import (
    apply_company_source_content_triage,
    apply_owned_directory_company_attribution,
    approve_brand_fact_review_batch,
    build_brand_fact_review_batches,
    demote_legacy_auto_promoted_company_source_facts,
)
from app.services.framework_service import extract_framework_to_library, list_frameworks, resolve_generation_frameworks
from app.services.fact_card_service import (
    FormalFactCardError,
    approve_formal_evidence_card,
    create_formal_fact_card,
    formal_card_to_out,
    list_formal_evidence_cards,
    list_formal_fact_candidates,
)
from app.services.fact_candidate_organizer_service import (
    CandidateOrganizerError,
    organize_candidate_batch,
)
from app.services.fact_candidate_promotion_service import (
    CandidateAutoPromotionError,
    auto_promote_ai_candidates,
)
from app.services.llm_service import generate_copy, rewrite_search_intent, suggest_topics
from app.services.description_service import generate_description, generate_geo_intents
from app.services.geo_article_service import generate_geo_article
from app.services.material_service import (
    get_context_materials,
    get_geo_article_context_materials,
    get_geo_article_evidence_inventory,
    get_geo_context_materials,
    get_runmeiju_context_materials,
    material_to_out,
    review_geo_evidence_material,
    search_brand_candidate_materials,
    search_geo_scope_materials,
    search_geo_article_evidence_materials,
    search_materials_with_total,
    search_review_materials,
    search_runmeiju_materials,
    is_brand_fact_material,
    is_renovation_knowledge_material,
    sync_materials,
)
from app.services.safety_service import check_copy_safety
from app.services.video_reference_service import analyze_video_reference, list_video_references


router = APIRouter()
DESCRIPTION_MATERIAL_SCOPES = frozenset(
    {"brand_fact", "brand_candidate", "renovation_knowledge", "review_pending"}
)


def _loads_list(value: str) -> list[str]:
    try:
        data = json.loads(value or "[]")
        if isinstance(data, list):
            return [str(item) for item in data]
    except json.JSONDecodeError:
        pass
    return []


def _query_from_intent(original_query: str, expanded_terms: list[str]) -> str:
    terms = expanded_terms or ([original_query] if original_query.strip() else [])
    return " ".join(term for term in terms if term.strip())


def _generation_source_fields(
    *,
    model: str,
    materials: list[MaterialOut],
    openai_configured: bool,
    generation_note: str = "",
) -> dict[str, object]:
    material_count = len(materials)
    uses_model = model != "local-fallback"

    if uses_model and material_count:
        generation_mode = "local-plus-model"
        ai_connection_status = "connected"
        default_note = f"已连接大模型 {model}，并引用 {material_count} 条本地知识库素材。"
    elif uses_model:
        generation_mode = "model-only"
        ai_connection_status = "connected"
        default_note = f"已连接大模型 {model}，本次没有引用本地知识库素材。"
    else:
        generation_mode = "local-only"
        ai_connection_status = "api-error" if openai_configured else "not-configured"
        default_note = (
            "大模型接口调用失败，已使用本地知识库兜底生成。"
            if openai_configured
            else "未配置大模型接口，已使用本地知识库兜底生成。"
        )

    return {
        "generation_mode": generation_mode,
        "ai_connection_status": ai_connection_status,
        "material_count": material_count,
        "generation_note": generation_note or default_note,
    }


def _generation_to_out(
    generation: Generation,
    materials: list[MaterialOut],
    generation_note: str = "",
) -> GeneratedCopy:
    settings = get_settings()
    source_fields = _generation_source_fields(
        model=generation.model,
        materials=materials,
        openai_configured=settings.openai_configured,
        generation_note=generation_note,
    )
    return GeneratedCopy(
        id=generation.id,
        title=generation.title,
        body=generation.body,
        titles=_loads_list(generation.titles_json),
        tags=_loads_list(generation.tags_json),
        platform=generation.platform,  # type: ignore[arg-type]
        model=generation.model,
        **source_fields,
        quality=SafetyReport.model_validate_json(generation.risk_json),
        materials=materials,
        created_at=generation.created_at,
    )


def _finished_to_out(post: FinishedPost) -> FinishedPostOut:
    return FinishedPostOut(
        id=post.id,
        title=post.title,
        body=post.body,
        platform=post.platform,  # type: ignore[arg-type]
        score=post.score,
        risk_level=post.risk_level,  # type: ignore[arg-type]
        tags=_loads_list(post.tags_json),
        source=post.source,
        generation_id=post.generation_id,
        created_at=post.created_at,
    )


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "baokuanwenan-backend"}


@router.get("/config/status", response_model=ConfigStatus)
def config_status() -> ConfigStatus:
    settings = get_settings()
    return ConfigStatus(
        openai_configured=settings.openai_configured,
        openai_base_url=settings.openai_base_url,
        openai_model=settings.openai_model,
        obsidian_vault_path=settings.obsidian_vault_path.as_posix(),
        obsidian_vault_exists=settings.obsidian_vault_path.exists(),
        material_sources=[
            MaterialSourceStatus(
                key=source.key,
                label=source.label,
                source_type=source.source_type,
                path=source.path.as_posix(),
                configured=source.configured,
                exists=source.exists,
                priority=source.priority,
            )
            for source in settings.material_sources
        ],
        local_data_dir=settings.local_data_dir.as_posix(),
    )


@router.post("/materials/sync", response_model=SyncResult)
def sync(db: Session = Depends(get_db)) -> SyncResult:
    return sync_materials(db)


@router.get("/materials/search", response_model=MaterialSearchResponse)
async def search(
    q: str = Query(default=""),
    category: str = Query(default=""),
    source_type: str = Query(default=""),
    limit: int = Query(default=12, ge=1, le=200),
    db: Session = Depends(get_db),
) -> MaterialSearchResponse:
    search_intent = await rewrite_search_intent(q)
    search_query = _query_from_intent(q, search_intent.expanded_terms)
    result = search_materials_with_total(db, query=search_query, category=category, source_type=source_type, limit=limit)
    return MaterialSearchResponse(
        items=[material_to_out(match.material, match.score, match.reason) for match in result.matches],
        total=result.total,
        limit=limit,
        query=q,
        search_query=search_query,
        search_intent=search_intent,
    )


@router.get("/descriptions/materials/search", response_model=MaterialSearchResponse)
def description_material_search(
    q: str = Query(default=""),
    scope: str = Query(default="brand_fact"),
    limit: int = Query(default=5, ge=1, le=20),
    db: Session = Depends(get_db),
) -> MaterialSearchResponse:
    if scope not in DESCRIPTION_MATERIAL_SCOPES:
        raise HTTPException(status_code=400, detail=f"Unsupported material scope: {scope}")

    catalog_total = None
    if scope == "brand_fact":
        search_result = search_geo_scope_materials(db, q, is_brand_fact_material, limit)
    elif scope == "brand_candidate":
        search_result = search_brand_candidate_materials(db, query=q, limit=limit)
    elif scope == "review_pending":
        search_result = search_review_materials(db, query=q, limit=limit)
    else:
        search_result = search_geo_scope_materials(db, q, is_renovation_knowledge_material, limit)
    items = [
        material_to_out(match.material, match.score, match.reason)
        for match in search_result.matches
    ]
    total = search_result.total
    catalog_total = search_result.catalog_total
    return MaterialSearchResponse(
        items=items,
        total=total,
        catalog_total=catalog_total,
        limit=limit,
        query=q,
        search_query=q,
    )


@router.get("/geo-articles/materials/search", response_model=MaterialSearchResponse)
def geo_article_material_search(
    q: str = Query(default=""),
    limit: int = Query(default=30, ge=1, le=60),
    db: Session = Depends(get_db),
) -> MaterialSearchResponse:
    search_result = search_geo_article_evidence_materials(db, q, limit)
    return MaterialSearchResponse(
        items=[material_to_out(match.material, match.score, match.reason) for match in search_result.matches],
        total=search_result.total,
        catalog_total=search_result.catalog_total,
        limit=limit,
        query=q,
        search_query=q,
    )


@router.get("/geo-articles/evidence-status", response_model=GeoArticleEvidenceStatus)
def geo_article_evidence_status(db: Session = Depends(get_db)) -> GeoArticleEvidenceStatus:
    inventory = get_geo_article_evidence_inventory(db)
    return GeoArticleEvidenceStatus(
        fact_cards_total=inventory.fact_cards_total,
        fact_cards_public=inventory.fact_cards_public,
        case_cards_total=inventory.case_cards_total,
        case_cards_public=inventory.case_cards_public,
        legacy_candidate_rows_blocked=inventory.legacy_candidate_rows_blocked,
        database_ready=inventory.fact_cards_total >= 30 and inventory.case_cards_total >= 5,
    )


@router.get("/geo-articles/fact-cards", response_model=GeoEvidenceCardListResponse)
def geo_article_fact_cards(
    kind: str = Query(default="all"),
    public_status: str = Query(default="all"),
    q: str = Query(default=""),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
) -> GeoEvidenceCardListResponse:
    try:
        cards = list_formal_evidence_cards(
            db,
            kind=kind,
            public_status=public_status,
            query=q,
            limit=limit,
        )
    except FormalFactCardError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return GeoEvidenceCardListResponse(cards=cards, total=len(cards))


@router.get("/geo-articles/fact-candidates", response_model=GeoFactCandidateListResponse)
def geo_article_fact_candidates(
    q: str = Query(default=""),
    recommendation: str = Query(default="all"),
    organization: str = Query(default="all"),
    collapse_ai_groups: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> GeoFactCandidateListResponse:
    try:
        candidates, total, pending_total, recommendation_counts, duplicate_total, ai_summary = list_formal_fact_candidates(
            db,
            query=q,
            recommendation=recommendation,
            organization=organization,
            collapse_ai_groups=collapse_ai_groups,
            limit=limit,
            offset=offset,
        )
    except FormalFactCardError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return GeoFactCandidateListResponse(
        candidates=candidates,
        total=total,
        pending_brand_candidate_total=pending_total,
        recommendation_counts=recommendation_counts,
        strict_duplicate_item_total=duplicate_total,
        ai_organization_counts=ai_summary.decision_counts,
        ai_organized_total=ai_summary.organized,
        ai_remaining_total=ai_summary.remaining,
        ai_human_review_group_total=ai_summary.human_review_group_total,
    )


@router.post("/geo-articles/fact-candidates/ai-organize", response_model=AICandidateOrganizationResponse)
async def organize_geo_article_fact_candidates(
    payload: AICandidateOrganizationRequest,
    db: Session = Depends(get_db),
) -> AICandidateOrganizationResponse:
    try:
        result = await organize_candidate_batch(db, batch_size=payload.batch_size, force=payload.force)
    except CandidateOrganizerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AICandidateOrganizationResponse(
        processed=result.processed,
        failed=result.failed,
        remaining=result.remaining,
        model=result.model,
        errors=result.errors,
        total=result.summary.total,
        organized=result.summary.organized,
        decision_counts=result.summary.decision_counts,
        human_review_group_total=result.summary.human_review_group_total,
    )


@router.post(
    "/geo-articles/fact-candidates/auto-promote",
    response_model=AICandidateAutoPromotionResponse,
)
def auto_promote_geo_article_fact_candidates(
    payload: AICandidateAutoPromotionRequest,
    db: Session = Depends(get_db),
) -> AICandidateAutoPromotionResponse:
    result = None
    try:
        result = auto_promote_ai_candidates(
            db,
            public_permission_confirmed=payload.public_permission_confirmed,
        )
        sync = sync_materials(db)
    except CandidateAutoPromotionError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        if result:
            for path in result.created_paths:
                path.unlink(missing_ok=True)
        raise
    return AICandidateAutoPromotionResponse(
        facts_created=result.facts_created,
        cases_created=result.cases_created,
        candidates_promoted=result.candidates_promoted,
        skipped_groups=result.skipped_groups,
        filenames=result.filenames,
        errors=result.errors,
        sync=sync,
    )


@router.post("/geo-articles/fact-cards", response_model=FormalFactCardCreateResponse)
def create_geo_article_fact_card(
    payload: FormalFactCardCreateRequest,
    db: Session = Depends(get_db),
) -> FormalFactCardCreateResponse:
    created = None
    try:
        created = create_formal_fact_card(
            db,
            source_material_id=payload.source_material_id,
            source_material_ids=payload.source_material_ids,
            title=payload.title,
            allowed_claim=payload.allowed_claim,
            evidence_confirmed=payload.evidence_confirmed,
            public_permission_confirmed=payload.public_permission_confirmed,
            no_conflict_confirmed=payload.no_conflict_confirmed,
        )
        sync = sync_materials(db)
        card = db.query(Material).filter(Material.path == created.path.resolve().as_posix()).first()
        if not card:
            raise FormalFactCardError("正式事实卡已写入，但同步后未找到该卡；已撤回本次创建，请检查素材库配置。")
    except FormalFactCardError as exc:
        db.rollback()
        if created:
            created.path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        if created:
            created.path.unlink(missing_ok=True)
        raise
    return FormalFactCardCreateResponse(card=formal_card_to_out(card), filename=created.filename, sync=sync)


@router.patch("/geo-articles/fact-cards/{material_id}/approve", response_model=FormalEvidenceCardReviewResponse)
def approve_geo_article_evidence_card(
    material_id: int,
    payload: FormalEvidenceCardReviewRequest,
    db: Session = Depends(get_db),
) -> FormalEvidenceCardReviewResponse:
    updated = None
    try:
        updated = approve_formal_evidence_card(
            db,
            material_id=material_id,
            public_statement=payload.public_statement,
            resolution_note=payload.resolution_note,
            evidence_note=payload.evidence_note,
            clarification_note=payload.clarification_note,
            evidence_confirmed=payload.evidence_confirmed,
            public_permission_confirmed=payload.public_permission_confirmed,
            no_conflict_confirmed=payload.no_conflict_confirmed,
        )
        sync = sync_materials(db)
        card = db.query(Material).filter(Material.path == updated.path.resolve().as_posix()).first()
        if not card or not formal_card_to_out(card).public_use:
            raise FormalFactCardError("复审内容已写入，但同步后该卡仍未达到公开条件；已撤回复审修改。")
    except FormalFactCardError as exc:
        db.rollback()
        if updated:
            updated.path.write_text(updated.original_text, encoding="utf-8", newline="\n")
            sync_materials(db)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception:
        db.rollback()
        if updated:
            updated.path.write_text(updated.original_text, encoding="utf-8", newline="\n")
            sync_materials(db)
        raise
    return FormalEvidenceCardReviewResponse(card=formal_card_to_out(card), filename=updated.filename, sync=sync)


@router.get("/descriptions/materials/review-batches", response_model=list[BrandFactReviewBatchOut])
def description_material_review_batches(db: Session = Depends(get_db)) -> list[BrandFactReviewBatchOut]:
    batches = build_brand_fact_review_batches(db)
    return [
        BrandFactReviewBatchOut(
            batch_id=batch.batch_id,
            label=batch.label,
            action_group=batch.action_group,
            attribution_kind=batch.attribution_kind,
            item_count=batch.item_count,
            items=[
                material_to_out(material, match_reason=f"批量审核：{batch.label}")
                for material_id in batch.material_ids
                if (material := db.get(Material, material_id)) is not None
            ],
        )
        for batch in batches
    ]


@router.post("/descriptions/materials/apply-company-source-rule")
def description_material_apply_company_source_rule(db: Session = Depends(get_db)) -> dict[str, int | str]:
    """Apply attribution and triage without promoting transcript candidates."""
    try:
        attribution = apply_owned_directory_company_attribution(db)
        triage = apply_company_source_content_triage(db)
        demotion = demote_legacy_auto_promoted_company_source_facts(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "rule": f"raw/videos/zhuangxiu/** -> {BRAND_NAME}",
        "attribution_scanned": attribution.scanned,
        "attributed": attribution.attributed,
        "attribution_unchanged": attribution.unchanged,
        "triage_scanned": triage.scanned,
        "triage_classified": triage.classified,
        "triage_unchanged": triage.unchanged,
        "brand_review": triage.brand_review,
        "knowledge_review": triage.knowledge_review,
        "rejected": triage.rejected,
        "needs_content_classification": triage.needs_content_classification,
        "automatic_promotion": "disabled",
        "legacy_promotion_scanned": demotion.scanned,
        "legacy_promotion_demoted": demotion.demoted,
    }


@router.patch(
    "/descriptions/materials/review-batches/{batch_id}/approve-brand-facts",
    response_model=BrandFactReviewBatchApprovalOut,
)
def approve_description_material_review_batch(
    batch_id: str,
    db: Session = Depends(get_db),
) -> BrandFactReviewBatchApprovalOut:
    try:
        batch = approve_brand_fact_review_batch(db, batch_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BrandFactReviewBatchApprovalOut(batch_id=batch.batch_id, approved_count=batch.item_count)


@router.patch("/descriptions/materials/{material_id}/review", response_model=MaterialOut)
def review_description_material(
    material_id: int,
    payload: GeoEvidenceReviewRequest,
    db: Session = Depends(get_db),
) -> MaterialOut:
    try:
        material = review_geo_evidence_material(db, material_id, payload.action)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return material_to_out(material, match_reason="审核结果已保存")


@router.post("/descriptions/intent-suggestions", response_model=list[DescriptionIntentSuggestion])
async def description_intent_suggestions(payload: DescriptionIntentSuggestRequest) -> list[DescriptionIntentSuggestion]:
    return await generate_geo_intents(
        payload.source_text,
        payload.content_type,
        payload.target_audience,
        payload.scene,
        payload.excluded_questions,
    )


@router.post("/topics/suggest", response_model=list[TopicSuggestion])
async def topics(payload: TopicSuggestRequest) -> list[TopicSuggestion]:
    return await suggest_topics(payload.seed, payload.platform, payload.limit)


@router.post("/frameworks/extract", response_model=FrameworkExtractResult)
async def frameworks_extract(payload: FrameworkExtractRequest, db: Session = Depends(get_db)) -> FrameworkExtractResult:
    if not payload.topic.strip():
        raise HTTPException(status_code=400, detail={"code": "topic_required", "message": "请先填写选题。"})

    search_intent = await rewrite_search_intent(payload.topic)
    search_query = _query_from_intent(payload.topic, search_intent.expanded_terms)
    return await extract_framework_to_library(db, payload, search_query)


@router.get("/frameworks", response_model=MaterialSearchResponse)
async def frameworks(
    q: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> MaterialSearchResponse:
    search_intent = await rewrite_search_intent(q)
    search_query = _query_from_intent(q, search_intent.expanded_terms)
    result = list_frameworks(db, query=search_query, limit=limit)
    return MaterialSearchResponse(
        items=[material_to_out(match.material, match.score, match.reason) for match in result.matches],
        total=result.total,
        limit=limit,
        query=q,
        search_query=search_query,
        search_intent=search_intent,
    )


@router.get("/video-references", response_model=list[VideoReferenceOut])
def video_references() -> list[VideoReferenceOut]:
    return list_video_references()


@router.post("/video-references/analyze", response_model=VideoAnalyzeResult)
async def video_references_analyze(payload: VideoAnalyzeRequest, db: Session = Depends(get_db)) -> VideoAnalyzeResult:
    if not payload.video_path.strip():
        raise HTTPException(status_code=400, detail={"code": "video_required", "message": "请选择一个参考视频。"})
    try:
        return await analyze_video_reference(db, payload)
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail={"code": "video_analyze_failed", "message": str(exc)}) from exc


@router.post("/copy/check", response_model=SafetyReport)
def check_copy(payload: CopyCheckRequest) -> SafetyReport:
    return check_copy_safety(payload.text, payload.forbidden_words)


@router.post("/copy/generate", response_model=GeneratedCopy)
async def generate(payload: CopyGenerateRequest, db: Session = Depends(get_db)) -> GeneratedCopy:
    if not payload.topic.strip():
        raise HTTPException(status_code=400, detail={"code": "topic_required", "message": "请先填写选题。"})

    search_intent = await rewrite_search_intent(payload.topic)
    search_query = _query_from_intent(payload.topic, search_intent.expanded_terms)
    content_materials = get_context_materials(db, payload.topic, payload.material_ids, search_query)
    framework_materials = resolve_generation_frameworks(db, payload, search_query)
    materials = []
    seen_material_ids: set[int] = set()
    for material in [*framework_materials, *content_materials]:
        if material.id in seen_material_ids:
            continue
        seen_material_ids.add(material.id)
        materials.append(material)
    result = await generate_copy(payload, materials)
    body = str(result.get("copy", "")).strip()
    titles = [str(item) for item in result.get("titles", []) if str(item).strip()]
    tags = [str(item) for item in result.get("tags", []) if str(item).strip()]
    quality = check_copy_safety(body, payload.forbidden_words)
    settings = get_settings()
    result_model = str(result.get("model") or (settings.openai_model if settings.openai_configured else "local-fallback"))

    generation = Generation(
        topic=payload.topic,
        platform=payload.platform,
        word_count=payload.word_count,
        persona=payload.persona,
        tone=payload.tone,
        forbidden_words=json.dumps(payload.forbidden_words, ensure_ascii=False),
        prompt=payload.seed,
        title=(titles[0] if titles else payload.topic)[:255],
        body=body,
        titles_json=json.dumps(titles, ensure_ascii=False),
        tags_json=json.dumps(tags, ensure_ascii=False),
        risk_json=quality.model_dump_json(),
        model=result_model,
        status="completed",
        created_at=datetime.utcnow(),
    )
    db.add(generation)
    db.commit()
    db.refresh(generation)

    risk_notes = [str(item) for item in result.get("risk_notes", []) if str(item).strip()]
    return _generation_to_out(generation, [material_to_out(item) for item in materials], risk_notes[0] if risk_notes else "")


@router.post("/descriptions/generate", response_model=GeneratedDescription)
async def descriptions_generate(payload: DescriptionGenerateRequest, db: Session = Depends(get_db)) -> GeneratedDescription:
    source_text = " ".join(
        part.strip()
        for part in (payload.original_title, payload.original_script, payload.original_description, payload.video_brief)
        if part.strip()
    )
    if not source_text:
        raise HTTPException(status_code=400, detail={"code": "content_required", "message": "请填写原始文案或视频内容简述。"})

    search_query = " ".join(part for part in [payload.primary_search_question, payload.content_type, payload.target_audience, payload.scene, source_text[:200]] if part.strip())
    context = get_geo_context_materials(
        db,
        search_query,
        brand_ids=payload.brand_material_ids or payload.material_ids,
        knowledge_ids=payload.knowledge_material_ids,
    )
    result = await generate_description(payload, context.brand_facts, context.renovation_knowledge)
    return GeneratedDescription(
        **result,
        platform=payload.platform,
        materials=[material_to_out(item) for item in [*context.brand_facts, *context.renovation_knowledge]],
        primary_search_question=payload.primary_search_question,
        search_intent=payload.search_intent,
        target_audience=payload.target_audience,
        brand_evidence=[material_to_out(item, match_reason="可用于品牌事实") for item in context.brand_facts],
        knowledge_evidence=[material_to_out(item, match_reason="仅用于装修知识扩写") for item in context.renovation_knowledge],
        blocked_evidence=[material_to_out(item, match_reason="分类或公开性不符合 GEO 品牌事实要求") for item in context.blocked],
    )


@router.post("/geo-articles/generate", response_model=GeneratedGeoArticle)
async def geo_articles_generate(payload: GeoArticleGenerateRequest, db: Session = Depends(get_db)) -> GeneratedGeoArticle:
    """Generate a publishable GEO article package without guessing brand facts."""
    if not payload.primary_question.strip():
        raise HTTPException(
            status_code=400,
            detail={"code": "question_required", "message": "请先填写业主会自然搜索的问题。"},
        )

    search_query = " ".join(
        part.strip()
        for part in [
            payload.primary_question,
            payload.target_audience,
            *payload.local_scenarios,
            "长春 装修公司 采暖 旧房",
        ]
        if part and part.strip()
    )
    context = get_geo_article_context_materials(
        db,
        search_query,
        brand_ids=payload.brand_material_ids,
        knowledge_ids=payload.knowledge_material_ids,
    )
    result = await generate_geo_article(
        payload,
        context.brand_facts,
        context.cases,
        context.renovation_knowledge,
        case_source_materials=context.case_source_materials,
    )
    bound_brand_ids = {
        int(material_id)
        for binding in result.get("evidence_bindings", [])
        for material_id in [binding.get("material_id"), *binding.get("supporting_material_ids", [])]
        if material_id is not None
    }
    bound_brand_evidence = [
        item
        for item in [*context.brand_facts, *context.cases]
        if int(item.id or 0) in bound_brand_ids
    ]
    return GeneratedGeoArticle(
        **result,
        brand_evidence=[material_to_out(item, match_reason="已被正文结论采用的正式事实卡或案例证据") for item in bound_brand_evidence],
        knowledge_evidence=[material_to_out(item, match_reason="仅用于解释通用装修知识") for item in context.renovation_knowledge],
        blocked_evidence=[material_to_out(item, match_reason="未通过公开性或事实分类核验，未写入文章") for item in context.blocked],
    )


@router.post("/finished", response_model=FinishedPostOut)
def save_finished(payload: FinishedPostIn, db: Session = Depends(get_db)) -> FinishedPostOut:
    post = FinishedPost(
        title=payload.title,
        body=payload.body,
        platform=payload.platform,
        score=payload.score,
        risk_level=payload.risk_level,
        tags_json=json.dumps(payload.tags, ensure_ascii=False),
        source=payload.source,
        generation_id=payload.generation_id,
    )
    db.add(post)
    db.commit()
    db.refresh(post)
    return _finished_to_out(post)


@router.get("/finished", response_model=list[FinishedPostOut])
def list_finished(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[FinishedPostOut]:
    posts = db.query(FinishedPost).order_by(FinishedPost.created_at.desc()).limit(limit).all()
    return [_finished_to_out(post) for post in posts]
