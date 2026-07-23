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
  geo_scope?: 'brand_fact' | 'renovation_knowledge' | 'pending' | 'unclassified';
  public_use?: boolean;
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
