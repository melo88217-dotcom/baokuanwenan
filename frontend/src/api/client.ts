import type {
  AICandidateAutoPromotionResponse,
  AICandidateOrganizationResponse,
  BrandFactReviewBatch,
  ConfigStatus,
  CopyGenerateRequest,
  DescriptionGenerateRequest,
  DescriptionIntentSuggestion,
  FinishedPost,
  FinishedPostPayload,
  FrameworkExtractRequest,
  FrameworkExtractResult,
  GeneratedCopy,
  GeneratedDescription,
  GeneratedGeoArticle,
  FormalEvidenceCardReviewRequest,
  FormalEvidenceCardReviewResponse,
  FormalFactCardCreateRequest,
  FormalFactCardCreateResponse,
  GeoArticleEvidenceStatus,
  GeoArticleGenerateRequest,
  GeoEvidenceCardListResponse,
  GeoEvidenceReviewAction,
  GeoFactCandidateListResponse,
  MaterialOut,
  MaterialSearchResponse,
  SafetyReport,
  SyncResult,
  TopicSuggestion,
  VideoAnalyzeRequest,
  VideoAnalyzeResult,
  VideoReferenceOut
} from '../types';

const rawBaseUrl = import.meta.env.VITE_API_BASE_URL || '/api';
const API_BASE_URL = rawBaseUrl.replace(/\/$/, '');

type QueryValue = string | number | boolean | undefined | null;
type RequestOptions = RequestInit & {
  query?: Record<string, QueryValue>;
};

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function buildUrl(path: string, query?: Record<string, QueryValue>) {
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = new URL(`${API_BASE_URL}${normalizedPath}`, window.location.origin);

  if (query) {
    Object.entries(query).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, String(value));
      }
    });
  }

  return url.toString();
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { query, headers, body, ...init } = options;
  const response = await fetch(buildUrl(path, query), {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(body ? { 'Content-Type': 'application/json' } : {}),
      ...headers
    },
    body
  });

  if (!response.ok) {
    const fallbackText = response.statusText || 'API request failed';
    let message = fallbackText;

    try {
      const errorPayload = await response.json();
      message = errorPayload.message || errorPayload.detail?.message || errorPayload.error || fallbackText;
    } catch {
      message = fallbackText;
    }

    throw new ApiError(message, response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export const apiClient = {
  health() {
    return request<{ status: string; service: string }>('/health');
  },

  getConfigStatus() {
    return request<ConfigStatus>('/config/status');
  },

  syncMaterials() {
    return request<SyncResult>('/materials/sync', { method: 'POST' });
  },

  searchMaterials(params?: { q?: string; category?: string; source_type?: string; limit?: number }) {
    return request<MaterialSearchResponse>('/materials/search', { query: params });
  },

  searchDescriptionMaterials(params?: { q?: string; limit?: number; scope?: 'brand_fact' | 'brand_candidate' | 'renovation_knowledge' | 'review_pending' }) {
    return request<MaterialSearchResponse>('/descriptions/materials/search', { query: params });
  },

  searchGeoArticleMaterials(params?: { q?: string; limit?: number }) {
    return request<MaterialSearchResponse>('/geo-articles/materials/search', { query: params });
  },

  getGeoArticleEvidenceStatus() {
    return request<GeoArticleEvidenceStatus>('/geo-articles/evidence-status');
  },

  listGeoFactCards(params?: { kind?: 'all' | 'fact' | 'case'; public_status?: 'all' | 'public' | 'blocked'; q?: string; limit?: number }) {
    return request<GeoEvidenceCardListResponse>('/geo-articles/fact-cards', { query: params });
  },

  listGeoFactCandidates(params?: { q?: string; recommendation?: string; organization?: string; collapse_ai_groups?: boolean; limit?: number; offset?: number }) {
    return request<GeoFactCandidateListResponse>('/geo-articles/fact-candidates', { query: params });
  },

  organizeGeoFactCandidates(payload: { batch_size?: number; force?: boolean } = {}) {
    return request<AICandidateOrganizationResponse>('/geo-articles/fact-candidates/ai-organize', {
      method: 'POST',
      body: JSON.stringify({ batch_size: payload.batch_size ?? 60, force: payload.force ?? false })
    });
  },

  autoPromoteGeoFactCandidates(payload: { public_permission_confirmed: boolean }) {
    return request<AICandidateAutoPromotionResponse>('/geo-articles/fact-candidates/auto-promote', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  createGeoFactCard(payload: FormalFactCardCreateRequest) {
    return request<FormalFactCardCreateResponse>('/geo-articles/fact-cards', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  approveGeoEvidenceCard(materialId: number, payload: FormalEvidenceCardReviewRequest) {
    return request<FormalEvidenceCardReviewResponse>(`/geo-articles/fact-cards/${materialId}/approve`, {
      method: 'PATCH',
      body: JSON.stringify(payload)
    });
  },

  reviewDescriptionMaterial(materialId: number, action: GeoEvidenceReviewAction) {
    return request<MaterialOut>(`/descriptions/materials/${materialId}/review`, {
      method: 'PATCH',
      body: JSON.stringify({ action })
    });
  },

  getBrandFactReviewBatches() {
    return request<BrandFactReviewBatch[]>('/descriptions/materials/review-batches');
  },

  approveBrandFactReviewBatch(batchId: string) {
    return request<{ batch_id: string; approved_count: number }>(
      `/descriptions/materials/review-batches/${batchId}/approve-brand-facts`,
      { method: 'PATCH' }
    );
  },

  suggestDescriptionIntents(payload: { source_text: string; content_type: string; target_audience?: string; scene?: string; excluded_questions?: string[] }) {
    return request<DescriptionIntentSuggestion[]>('/descriptions/intent-suggestions', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  listFrameworks(params?: { q?: string; limit?: number }) {
    return request<MaterialSearchResponse>('/frameworks', { query: params });
  },

  listVideoReferences() {
    return request<VideoReferenceOut[]>('/video-references');
  },

  analyzeVideoReference(payload: VideoAnalyzeRequest) {
    return request<VideoAnalyzeResult>('/video-references/analyze', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  suggestTopics(payload: { seed: string; platform: string; limit: number }) {
    return request<TopicSuggestion[]>('/topics/suggest', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  generateCopy(payload: CopyGenerateRequest) {
    return request<GeneratedCopy>('/copy/generate', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  generateDescription(payload: DescriptionGenerateRequest) {
    return request<GeneratedDescription>('/descriptions/generate', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  generateGeoArticle(payload: GeoArticleGenerateRequest) {
    return request<GeneratedGeoArticle>('/geo-articles/generate', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  extractFramework(payload: FrameworkExtractRequest) {
    return request<FrameworkExtractResult>('/frameworks/extract', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  checkCopy(copy: string, platform: string, forbiddenWords: string[]) {
    return request<SafetyReport>('/copy/check', {
      method: 'POST',
      body: JSON.stringify({ copy, platform, forbidden_words: forbiddenWords })
    });
  },

  getFinished() {
    return request<FinishedPost[]>('/finished');
  },

  saveFinished(payload: FinishedPostPayload) {
    return request<FinishedPost>('/finished', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  }
};
