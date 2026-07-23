import type {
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

  searchDescriptionMaterials(params?: { q?: string; limit?: number; scope?: 'brand_fact' | 'renovation_knowledge' }) {
    return request<MaterialSearchResponse>('/descriptions/materials/search', { query: params });
  },

  suggestDescriptionIntents(payload: { source_text: string; content_type: string; target_audience?: string; scene?: string }) {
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
