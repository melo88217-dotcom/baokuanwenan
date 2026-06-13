export type Platform = '通用' | '抖音' | '小红书' | '视频号' | '快手' | '公众号' | '今日头条';
export type RiskLevel = '低' | '中' | '高';
export type GenerationMode = 'model-only' | 'local-only' | 'local-plus-model';
export type AiConnectionStatus = 'connected' | 'api-error' | 'not-configured';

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
  seed: string;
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
  seed: string;
}
