from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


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
    geo_scope: Literal["brand_fact", "renovation_knowledge", "pending", "unclassified"] = "unclassified"
    public_use: bool = False


class SearchIntentOut(BaseModel):
    original_query: str = ""
    interpreted_as: str = ""
    expanded_terms: list[str] = Field(default_factory=list)
    source: Literal["model", "local-fallback", "none"] = "none"


class MaterialSearchResponse(BaseModel):
    items: list[MaterialOut]
    total: int
    limit: int
    query: str = ""
    search_query: str = ""
    search_intent: SearchIntentOut = Field(default_factory=SearchIntentOut)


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
    persona: str = ""
    tone: str = "专业、犀利、种草"
    forbidden_words: list[str] = Field(default_factory=list)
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
    content_type: str = "装修避坑"
    primary_search_question: str = ""
    search_intent: str = ""
    target_audience: str = ""
    scene: str = ""
    need_hashtags: bool = True
    hashtags: list[str] = Field(default_factory=list, max_length=12)
    brand_material_ids: list[int] = Field(default_factory=list)
    knowledge_material_ids: list[int] = Field(default_factory=list)
    material_ids: list[int] = Field(default_factory=list)


class DescriptionScoreDetail(BaseModel):
    label: str
    score: int


class DescriptionIntentSuggestRequest(BaseModel):
    source_text: str = ""
    content_type: str = "装修避坑"
    target_audience: str = ""
    scene: str = ""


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
