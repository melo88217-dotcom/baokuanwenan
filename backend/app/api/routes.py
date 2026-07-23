from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db import get_db
from app.models import FinishedPost, Generation, Material
from app.schemas import (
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
from app.services.framework_service import extract_framework_to_library, list_frameworks, resolve_generation_frameworks
from app.services.llm_service import generate_copy, rewrite_search_intent, suggest_topics
from app.services.description_service import generate_description, suggest_geo_intents
from app.services.material_service import (
    get_context_materials,
    get_geo_context_materials,
    get_runmeiju_context_materials,
    material_to_out,
    search_materials_with_total,
    search_runmeiju_materials,
    is_brand_fact_material,
    is_renovation_knowledge_material,
    sync_materials,
)
from app.services.safety_service import check_copy_safety
from app.services.video_reference_service import analyze_video_reference, list_video_references


router = APIRouter()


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
    predicate = is_brand_fact_material if scope == "brand_fact" else is_renovation_knowledge_material
    matches = []
    for material in db.query(Material).filter(Material.is_deleted.is_(False)).all():
        if predicate(material):
            matches.append(material)
    search_result = search_runmeiju_materials(db, query=q, limit=limit) if scope == "brand_fact" else None
    if search_result is not None:
        items = [material_to_out(match.material, match.score, match.reason) for match in search_result.matches if is_brand_fact_material(match.material)]
        total = len(items)
    else:
        ranked = get_geo_context_materials(db, q, [], [], limit=limit).renovation_knowledge
        items = [material_to_out(item, match_reason="已按装修专业知识分类") for item in ranked]
        total = len([item for item in matches])
    return MaterialSearchResponse(
        items=items,
        total=total,
        limit=limit,
        query=q,
        search_query=q,
    )


@router.post("/descriptions/intent-suggestions", response_model=list[DescriptionIntentSuggestion])
def description_intent_suggestions(payload: DescriptionIntentSuggestRequest) -> list[DescriptionIntentSuggestion]:
    return suggest_geo_intents(payload.source_text, payload.content_type, payload.target_audience, payload.scene)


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
