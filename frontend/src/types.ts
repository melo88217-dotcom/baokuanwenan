export type Platform = '通用' | '抖音' | '小红书' | '视频号' | '快手' | '公众号' | '今日头条';
export type RiskLevel = '低' | '中' | '高';
export type GenerationMode = 'model-only' | 'local-only' | 'local-plus-model';
export type AiConnectionStatus = 'connected' | 'api-error' | 'not-configured';
export type FrameworkMode = 'auto' | 'manual' | 'random' | 'none';

export interface ConfigStatus {
  openai_configured: boolean;
  openai_base_url: string;
  openai_model: string;
  obsidian_vault_path: string;
  obsidian_vault_exists: boolean;
  material_sources: MaterialSourceStatus[];
  local_data_dir: string;
}

export interface MaterialSourceStatus {
  key: string;
  label: string;
  source_type: string;
  path: string;
  configured: boolean;
  exists: boolean;
  priority: number;
}

export interface MaterialOut {
  id: number;
  title: string;
  path: string;
  source_key: string;
  source_label: string;
  source_type: string;
  category: string;
  tags: string[];
  summary: string;
  heat: number;
  updated_at: string;
  match_score?: number;
  match_reason?: string;
  geo_scope?: 'brand_fact' | 'brand_candidate' | 'renovation_knowledge' | 'pending' | 'unclassified';
  public_use?: boolean;
  suggested_scope?: 'brand_fact' | 'renovation_knowledge' | '';
  review_status?: string;
  source_file?: string;
}

export type GeoEvidenceReviewAction = 'approve_brand_fact' | 'approve_renovation_knowledge' | 'reject';

export interface BrandFactReviewBatch {
  batch_id: string;
  label: string;
  action_group: string;
  attribution_kind: string;
  item_count: number;
  requires_sample_validation: boolean;
  items: MaterialOut[];
}

export interface SearchIntent {
  original_query: string;
  interpreted_as: string;
  expanded_terms: string[];
  source: 'model' | 'local-fallback' | 'none';
}

export interface MaterialSearchResponse {
  items: MaterialOut[];
  total: number;
  catalog_total?: number | null;
  limit: number;
  query: string;
  search_query: string;
  search_intent: SearchIntent;
}

export interface SyncResult {
  scanned_files: number;
  created: number;
  updated: number;
  skipped: number;
  deleted: number;
  errors: string[];
}

export interface TopicSuggestion {
  id: string;
  title: string;
  angle: string;
  prompt: string;
  platform: Platform;
  score: number;
  keywords: string[];
  source?: 'model' | 'local-fallback';
}

export interface CopyGenerateRequest {
  platform: Platform;
  topic: string;
  word_count: number;
  persona: string;
  tone: string;
  forbidden_words: string[];
  material_ids: number[];
  framework_mode: FrameworkMode;
  framework_id?: number | null;
  seed: string;
}

export interface FrameworkExtractRequest {
  platform: Platform;
  topic: string;
  material_ids: number[];
  seed: string;
  save_to_library: boolean;
  use_reference_library?: boolean;
}

export interface FrameworkStep {
  name: string;
  purpose: string;
  writing_tip: string;
}

export interface FrameworkExtractResult {
  title: string;
  summary: string;
  opening_hooks: string[];
  structure_steps: FrameworkStep[];
  reusable_rules: string[];
  tags: string[];
  markdown: string;
  model: string;
  source: 'model' | 'local-fallback';
  saved_path: string;
  material_count: number;
  materials: MaterialOut[];
  created_at: string;
}

export type VideoReferenceStatus = 'pending' | 'transcribed' | 'framework_created';

export interface VideoReferenceOut {
  name: string;
  path: string;
  size: number;
  updated_at: string;
  status: VideoReferenceStatus;
  transcript_path: string;
  framework_path: string;
}

export interface VideoAnalyzeRequest {
  video_path: string;
  platform: Platform;
  topic: string;
  seed: string;
}

export interface VideoAnalyzeResult {
  video: VideoReferenceOut;
  transcript_path: string;
  framework: FrameworkExtractResult;
}

export interface SafetyIssue {
  label: string;
  risk: RiskLevel;
  evidence: string;
  suggestion: string;
}

export interface SafetyReport {
  risk_level: RiskLevel;
  score: number;
  issues: SafetyIssue[];
  checked_items: string[];
}

export interface GeneratedCopy {
  id: number;
  title: string;
  body: string;
  titles: string[];
  tags: string[];
  platform: Platform;
  model: string;
  generation_mode?: GenerationMode;
  ai_connection_status?: AiConnectionStatus;
  material_count?: number;
  generation_note?: string;
  quality: SafetyReport;
  materials: MaterialOut[];
  created_at: string;
}

export interface FinishedPost {
  id: number;
  title: string;
  body: string;
  platform: Platform;
  score: number;
  risk_level: RiskLevel;
  tags: string[];
  source: string;
  generation_id?: number | null;
  created_at: string;
}

export interface FinishedPostPayload {
  title: string;
  body: string;
  platform: Platform;
  score: number;
  risk_level: RiskLevel;
  tags: string[];
  source: string;
  generation_id?: number | null;
}

export interface ComposerState {
  platform: Platform;
  topic: string;
  wordCount: number;
  persona: string;
  tone: string;
  forbiddenWords: string;
  frameworkMode: FrameworkMode;
  frameworkId: number | null;
  seed: string;
}

export type DescriptionPlatform = '抖音' | '小红书' | '视频号' | '快手';

export interface DescriptionGenerateRequest {
  platform: DescriptionPlatform;
  has_script: boolean;
  original_title: string;
  original_script: string;
  original_description: string;
  video_brief: string;
  content_type: string;
  primary_search_question: string;
  search_intent: string;
  target_audience: string;
  scene: string;
  need_hashtags: boolean;
  hashtags: string[];
  brand_material_ids: number[];
  knowledge_material_ids: number[];
  material_ids: number[];
}

export interface DescriptionIntentSuggestion {
  id: string;
  question: string;
  intent: string;
  reason: string;
  keywords: string[];
}

export interface GEOReadinessItem {
  key: string;
  label: string;
  score: number;
  maximum: number;
  status: 'pass' | 'warn' | 'fail';
  reason: string;
}

export interface GEOReadiness {
  total: number;
  publication_ready: boolean;
  blocking_reasons: string[];
  items: GEOReadinessItem[];
}

export interface GeneratedDescription {
  description: string;
  char_count: number;
  platform: DescriptionPlatform;
  min_chars: number;
  target_chars: number;
  max_chars: number;
  over_limit: boolean;
  theme: string;
  business_tags: string[];
  search_questions: string[];
  ai_visibility_score: number;
  score_details: Array<{ label: string; score: number }>;
  suggestions: string[];
  materials: MaterialOut[];
  model: string;
  primary_search_question: string;
  search_intent: string;
  target_audience: string;
  brand_evidence: MaterialOut[];
  knowledge_evidence: MaterialOut[];
  blocked_evidence: MaterialOut[];
  geo_readiness: GEOReadiness;
}

export interface GeoArticleGenerateRequest {
  primary_question: string;
  target_audience: string;
  local_scenarios: string[];
  publish_url: string;
  use_web_research: boolean;
  brand_material_ids: number[];
  knowledge_material_ids: number[];
}

export interface GeoArticleSource {
  title: string;
  url: string;
  source_type: 'official' | 'standard' | 'local_material' | 'web';
  note: string;
}

export interface GeoArticleEvidenceBinding {
  material_id: number;
  title: string;
  claim: string;
  evidence_type: 'brand_fact' | 'case' | 'knowledge';
  supporting_material_ids: number[];
  source_file: string;
}

export interface GeoArticleEvidenceStatus {
  fact_cards_total: number;
  fact_cards_public: number;
  case_cards_total: number;
  case_cards_public: number;
  legacy_candidate_rows_blocked: number;
  expected_fact_cards: number;
  expected_case_cards: number;
  database_ready: boolean;
}

export interface GeoEvidenceCard {
  id: number;
  card_id: string;
  card_type: 'fact' | 'case';
  title: string;
  status: string;
  public_use: boolean;
  allowed_claim: string;
  project_reference: string;
  source_file: string;
  source_note: string;
  source_anchor: string;
  source_excerpt: string;
  verification_level: string;
  conflict_risk: string;
  review_reason: string;
  required_evidence: string;
  required_clarification: string;
  superseded_by: string;
  review_action_allowed: boolean;
  review_action_reason: string;
  updated_at: string;
}

export interface GeoEvidenceCardListResponse {
  cards: GeoEvidenceCard[];
  total: number;
}

export interface GeoFactCandidate {
  id: number;
  title: string;
  candidate_claim: string;
  source_evidence: string;
  risk_note: string;
  source_file: string;
  action_group: string;
  recommendation: string;
  triage_reasons: string[];
  duplicate_count: number;
  ai_decision: string;
  ai_group_key: string;
  ai_group_count: number;
  ai_covered_card_id: string;
  ai_draft_title: string;
  ai_draft_claim: string;
  ai_evidence_summary: string;
  ai_reason: string;
  ai_confidence: number;
  updated_at: string;
}

export interface GeoFactCandidateListResponse {
  candidates: GeoFactCandidate[];
  total: number;
  pending_brand_candidate_total: number;
  recommendation_counts: Record<string, number>;
  strict_duplicate_item_total: number;
  ai_organization_counts: Record<string, number>;
  ai_organized_total: number;
  ai_remaining_total: number;
  ai_human_review_group_total: number;
}

export interface AICandidateOrganizationResponse {
  processed: number;
  failed: number;
  remaining: number;
  model: string;
  errors: string[];
  total: number;
  organized: number;
  decision_counts: Record<string, number>;
  human_review_group_total: number;
}

export interface AICandidateAutoPromotionResponse {
  facts_created: number;
  cases_created: number;
  candidates_promoted: number;
  skipped_groups: number;
  filenames: string[];
  errors: string[];
  sync: SyncResult;
}

export interface FormalFactCardCreateRequest {
  source_material_id: number;
  source_material_ids: number[];
  title: string;
  allowed_claim: string;
  evidence_confirmed: boolean;
  public_permission_confirmed: boolean;
  no_conflict_confirmed: boolean;
}

export interface FormalFactCardCreateResponse {
  card: GeoEvidenceCard;
  filename: string;
  sync: SyncResult;
}

export interface FormalEvidenceCardReviewRequest {
  public_statement: string;
  resolution_note: string;
  evidence_note: string;
  clarification_note: string;
  evidence_confirmed: boolean;
  public_permission_confirmed: boolean;
  no_conflict_confirmed: boolean;
}

export interface FormalEvidenceCardReviewResponse {
  card: GeoEvidenceCard;
  filename: string;
  sync: SyncResult;
}

export interface GeoArticleReadiness {
  total: number;
  publication_ready: boolean;
  blocking_reasons: string[];
  items: GEOReadinessItem[];
}

export interface GeneratedGeoArticle {
  title: string;
  article_markdown: string;
  article_html: string;
  schema_json_ld: Record<string, unknown>;
  sources: GeoArticleSource[];
  evidence_bindings: GeoArticleEvidenceBinding[];
  brand_evidence: MaterialOut[];
  knowledge_evidence: MaterialOut[];
  blocked_evidence: MaterialOut[];
  publication_checklist: string[];
  doubao_retest_plan: string[];
  geo_readiness: GeoArticleReadiness;
  model: string;
  web_research_used: boolean;
}
