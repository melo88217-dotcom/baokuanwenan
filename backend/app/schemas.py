from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.brand_profile import (
    DEFAULT_FORBIDDEN_WORDS,
    DEFAULT_HASHTAGS,
    DEFAULT_LOCAL_SCENARIOS,
    DEFAULT_PERSONA,
    DEFAULT_TARGET_AUDIENCE,
    DEFAULT_TONE,
)


Platform = Literal["通用", "抖音", "小红书", "视频号", "快手", "公众号", "今日头条"]


class ApiError(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class MaterialSourceStatus(BaseModel):
    key: str
    label: str
    source_type: str
    path: str
    configured: bool
    exists: bool
    priority: int


class ConfigStatus(BaseModel):
    openai_configured: bool
    openai_base_url: str
    openai_model: str
    obsidian_vault_path: str
    obsidian_vault_exists: bool
    material_sources: list[MaterialSourceStatus]
    local_data_dir: str


class MaterialOut(BaseModel):
    id: int
    title: str
    path: str
    source_key: str
    source_label: str
    source_type: str
    category: str
    tags: list[str]
    summary: str
    heat: int = 70
    updated_at: datetime
    match_score: int = 0
    match_reason: str = ""
    geo_scope: Literal["brand_fact", "brand_candidate", "renovation_knowledge", "pending", "unclassified"] = "unclassified"
    public_use: bool = False
    suggested_scope: Literal["brand_fact", "renovation_knowledge", ""] = ""
    review_status: str = ""
    source_file: str = ""


class SearchIntentOut(BaseModel):
    original_query: str = ""
    interpreted_as: str = ""
    expanded_terms: list[str] = Field(default_factory=list)
    source: Literal["model", "local-fallback", "none"] = "none"


class MaterialSearchResponse(BaseModel):
    items: list[MaterialOut]
    total: int
    catalog_total: int | None = None
    limit: int
    query: str = ""
    search_query: str = ""
    search_intent: SearchIntentOut = Field(default_factory=SearchIntentOut)


class GeoEvidenceReviewRequest(BaseModel):
    action: Literal["approve_brand_fact", "approve_renovation_knowledge", "reject"]


class BrandFactReviewBatchOut(BaseModel):
    batch_id: str
    label: str
    action_group: str
    attribution_kind: str
    item_count: int
    requires_sample_validation: bool = True
    items: list[MaterialOut]


class BrandFactReviewBatchApprovalOut(BaseModel):
    batch_id: str
    approved_count: int


class SyncResult(BaseModel):
    scanned_files: int
    created: int
    updated: int
    skipped: int
    deleted: int
    errors: list[str]


class TopicSuggestRequest(BaseModel):
    seed: str = ""
    platform: Platform = "小红书"
    limit: int = Field(default=3, ge=1, le=8)


class TopicSuggestion(BaseModel):
    id: str
    title: str
    angle: str
    prompt: str
    platform: Platform
    score: int
    keywords: list[str]
    source: Literal["model", "local-fallback"] = "model"


class CopyGenerateRequest(BaseModel):
    platform: Platform = "小红书"
    topic: str
    word_count: int = Field(default=300, ge=50, le=3000)
    persona: str = DEFAULT_PERSONA
    tone: str = DEFAULT_TONE
    forbidden_words: list[str] = Field(default_factory=lambda: list(DEFAULT_FORBIDDEN_WORDS))
    material_ids: list[int] = Field(default_factory=list)
    framework_mode: Literal["auto", "manual", "random", "none"] = "auto"
    framework_id: int | None = None
    seed: str = ""


class FrameworkExtractRequest(BaseModel):
    platform: Platform = "小红书"
    topic: str
    material_ids: list[int] = Field(default_factory=list)
    seed: str = ""
    save_to_library: bool = True
    use_reference_library: bool = True


class FrameworkStep(BaseModel):
    name: str
    purpose: str
    writing_tip: str


class FrameworkExtractResult(BaseModel):
    title: str
    summary: str
    opening_hooks: list[str]
    structure_steps: list[FrameworkStep]
    reusable_rules: list[str]
    tags: list[str]
    markdown: str
    model: str
    source: Literal["model", "local-fallback"] = "model"
    saved_path: str = ""
    material_count: int = 0
    materials: list[MaterialOut] = Field(default_factory=list)
    created_at: datetime


class VideoReferenceOut(BaseModel):
    name: str
    path: str
    size: int
    updated_at: datetime
    status: Literal["pending", "transcribed", "framework_created"] = "pending"
    transcript_path: str = ""
    framework_path: str = ""


class VideoAnalyzeRequest(BaseModel):
    video_path: str
    platform: Platform = "小红书"
    topic: str = ""
    seed: str = ""


class VideoAnalyzeResult(BaseModel):
    video: VideoReferenceOut
    transcript_path: str
    framework: FrameworkExtractResult


class SafetyIssue(BaseModel):
    label: str
    risk: Literal["低", "中", "高"]
    evidence: str
    suggestion: str


class SafetyReport(BaseModel):
    risk_level: Literal["低", "中", "高"]
    score: int
    issues: list[SafetyIssue]
    checked_items: list[str]


class CopyCheckRequest(BaseModel):
    text: str = Field(alias="copy")
    platform: Platform = "小红书"
    forbidden_words: list[str] = Field(default_factory=list)


class GeneratedCopy(BaseModel):
    id: int
    title: str
    body: str
    titles: list[str]
    tags: list[str]
    platform: Platform
    model: str
    generation_mode: Literal["model-only", "local-only", "local-plus-model"] = "local-only"
    ai_connection_status: Literal["connected", "api-error", "not-configured"] = "not-configured"
    material_count: int = 0
    generation_note: str = ""
    quality: SafetyReport
    materials: list[MaterialOut]
    created_at: datetime


class DescriptionGenerateRequest(BaseModel):
    platform: Literal["抖音", "小红书", "视频号", "快手"] = "抖音"
    has_script: bool = True
    original_title: str = ""
    original_script: str = ""
    original_description: str = ""
    video_brief: str = ""
    content_type: str = "全案设计"
    primary_search_question: str = ""
    search_intent: str = ""
    target_audience: str = DEFAULT_TARGET_AUDIENCE
    scene: str = ""
    need_hashtags: bool = True
    hashtags: list[str] = Field(default_factory=lambda: list(DEFAULT_HASHTAGS), max_length=12)
    brand_material_ids: list[int] = Field(default_factory=list)
    knowledge_material_ids: list[int] = Field(default_factory=list)
    material_ids: list[int] = Field(default_factory=list)


class DescriptionScoreDetail(BaseModel):
    label: str
    score: int


class DescriptionIntentSuggestRequest(BaseModel):
    source_text: str = ""
    content_type: str = "全案设计"
    target_audience: str = DEFAULT_TARGET_AUDIENCE
    scene: str = ""
    excluded_questions: list[str] = Field(default_factory=list, max_length=12)


class DescriptionIntentSuggestion(BaseModel):
    id: str
    question: str
    intent: str
    reason: str
    keywords: list[str] = Field(default_factory=list)


class GEOReadinessItem(BaseModel):
    key: str
    label: str
    score: int
    maximum: int
    status: Literal["pass", "warn", "fail"]
    reason: str


class GEOReadiness(BaseModel):
    total: int
    publication_ready: bool
    blocking_reasons: list[str] = Field(default_factory=list)
    items: list[GEOReadinessItem] = Field(default_factory=list)


class GeneratedDescription(BaseModel):
    description: str
    char_count: int
    platform: Literal["抖音", "小红书", "视频号", "快手"]
    min_chars: int
    target_chars: int
    max_chars: int
    over_limit: bool
    theme: str
    business_tags: list[str]
    search_questions: list[str]
    ai_visibility_score: int
    score_details: list[DescriptionScoreDetail]
    suggestions: list[str]
    materials: list[MaterialOut]
    model: str
    primary_search_question: str = ""
    search_intent: str = ""
    target_audience: str = ""
    brand_evidence: list[MaterialOut] = Field(default_factory=list)
    knowledge_evidence: list[MaterialOut] = Field(default_factory=list)
    blocked_evidence: list[MaterialOut] = Field(default_factory=list)
    geo_readiness: GEOReadiness


class GeoArticleGenerateRequest(BaseModel):
    """Inputs for a crawlable, evidence-bound GEO article draft."""

    primary_question: str = "长春改善型家庭做全案装修要先看什么？"
    target_audience: str = DEFAULT_TARGET_AUDIENCE
    local_scenarios: list[str] = Field(
        default_factory=lambda: list(DEFAULT_LOCAL_SCENARIOS)
    )
    publish_url: str = ""
    use_web_research: bool = True
    brand_material_ids: list[int] = Field(default_factory=list)
    knowledge_material_ids: list[int] = Field(default_factory=list)


class GeoArticleSource(BaseModel):
    title: str
    url: str
    source_type: Literal["official", "standard", "local_material", "web"] = "web"
    note: str = ""


class GeoArticleEvidenceBinding(BaseModel):
    material_id: int
    title: str
    claim: str
    evidence_type: Literal["brand_fact", "case", "knowledge"] = "brand_fact"
    supporting_material_ids: list[int] = Field(default_factory=list)
    source_file: str = ""


class GeoArticleReadiness(BaseModel):
    total: int
    publication_ready: bool
    blocking_reasons: list[str] = Field(default_factory=list)
    items: list[GEOReadinessItem] = Field(default_factory=list)


class GeneratedGeoArticle(BaseModel):
    title: str
    article_markdown: str
    article_html: str
    schema_json_ld: dict[str, Any]
    sources: list[GeoArticleSource] = Field(default_factory=list)
    evidence_bindings: list[GeoArticleEvidenceBinding] = Field(default_factory=list)
    brand_evidence: list[MaterialOut] = Field(default_factory=list)
    knowledge_evidence: list[MaterialOut] = Field(default_factory=list)
    blocked_evidence: list[MaterialOut] = Field(default_factory=list)
    publication_checklist: list[str] = Field(default_factory=list)
    doubao_retest_plan: list[str] = Field(default_factory=list)
    geo_readiness: GeoArticleReadiness
    model: str
    web_research_used: bool = False


class GeoArticleEvidenceStatus(BaseModel):
    fact_cards_total: int
    fact_cards_public: int
    case_cards_total: int
    case_cards_public: int
    legacy_candidate_rows_blocked: int
    expected_fact_cards: int = 30
    expected_case_cards: int = 5
    database_ready: bool


class GeoEvidenceCardOut(BaseModel):
    id: int
    card_id: str
    card_type: Literal["fact", "case"]
    title: str
    status: str
    public_use: bool
    allowed_claim: str = ""
    project_reference: str = ""
    source_file: str = ""
    source_note: str = ""
    source_anchor: str = ""
    source_excerpt: str = ""
    verification_level: str = ""
    conflict_risk: str = ""
    review_reason: str = ""
    required_evidence: str = ""
    required_clarification: str = ""
    superseded_by: str = ""
    review_action_allowed: bool = False
    review_action_reason: str = ""
    updated_at: datetime


class GeoEvidenceCardListResponse(BaseModel):
    cards: list[GeoEvidenceCardOut] = Field(default_factory=list)
    total: int = 0


class GeoFactCandidateOut(BaseModel):
    id: int
    title: str
    candidate_claim: str
    source_evidence: str = ""
    risk_note: str = ""
    source_file: str = ""
    action_group: str = "未识别动作"
    recommendation: str = "recommend_needs_classification"
    triage_reasons: list[str] = Field(default_factory=list)
    duplicate_count: int = 1
    ai_decision: str = "unprocessed"
    ai_group_key: str = ""
    ai_group_count: int = 1
    ai_covered_card_id: str = ""
    ai_draft_title: str = ""
    ai_draft_claim: str = ""
    ai_evidence_summary: str = ""
    ai_reason: str = ""
    ai_confidence: int = 0
    updated_at: datetime


class GeoFactCandidateListResponse(BaseModel):
    candidates: list[GeoFactCandidateOut] = Field(default_factory=list)
    total: int = 0
    pending_brand_candidate_total: int = 0
    recommendation_counts: dict[str, int] = Field(default_factory=dict)
    strict_duplicate_item_total: int = 0
    ai_organization_counts: dict[str, int] = Field(default_factory=dict)
    ai_organized_total: int = 0
    ai_remaining_total: int = 0
    ai_human_review_group_total: int = 0


class AICandidateOrganizationRequest(BaseModel):
    batch_size: int = Field(default=60, ge=1, le=120)
    force: bool = False


class AICandidateOrganizationResponse(BaseModel):
    processed: int
    failed: int
    remaining: int
    model: str
    errors: list[str] = Field(default_factory=list)
    total: int
    organized: int
    decision_counts: dict[str, int] = Field(default_factory=dict)
    human_review_group_total: int = 0


class AICandidateAutoPromotionRequest(BaseModel):
    public_permission_confirmed: bool = False


class AICandidateAutoPromotionResponse(BaseModel):
    facts_created: int
    cases_created: int
    candidates_promoted: int
    skipped_groups: int
    filenames: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    sync: SyncResult


class FormalFactCardCreateRequest(BaseModel):
    source_material_id: int
    source_material_ids: list[int] = Field(default_factory=list, max_length=500)
    title: str = Field(min_length=2, max_length=80)
    allowed_claim: str = Field(min_length=12, max_length=280)
    evidence_confirmed: bool = False
    public_permission_confirmed: bool = False
    no_conflict_confirmed: bool = False


class FormalFactCardCreateResponse(BaseModel):
    card: GeoEvidenceCardOut
    filename: str
    sync: SyncResult


class FormalEvidenceCardReviewRequest(BaseModel):
    public_statement: str = Field(min_length=2, max_length=500)
    resolution_note: str = Field(default="", max_length=1000)
    evidence_note: str = Field(default="", max_length=1000)
    clarification_note: str = Field(default="", max_length=1000)
    evidence_confirmed: bool = False
    public_permission_confirmed: bool = False
    no_conflict_confirmed: bool = False


class FormalEvidenceCardReviewResponse(BaseModel):
    card: GeoEvidenceCardOut
    filename: str
    sync: SyncResult


class FinishedPostIn(BaseModel):
    title: str
    body: str
    platform: Platform = "小红书"
    score: int = 80
    risk_level: Literal["低", "中", "高"] = "低"
    tags: list[str] = Field(default_factory=list)
    source: str = "生成任务"
    generation_id: int | None = None


class FinishedPostOut(FinishedPostIn):
    id: int
    created_at: datetime
