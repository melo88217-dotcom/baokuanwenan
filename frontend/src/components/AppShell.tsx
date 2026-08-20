import { useEffect, useMemo, useState } from 'react';
import { Database, RefreshCw, Settings, Sparkles, Zap } from 'lucide-react';
import { apiClient } from '../api/client';
import {
  fallbackConfig,
  fallbackFinished,
  fallbackGeneratedCopy,
  fallbackMaterials,
  fallbackTopics
} from '../data/demo';
import { brandProfile } from '../data/brandProfile';
import { getVisibleCopywritingMaterials } from '../utils/materialFilters';
import type {
  ComposerState,
  ConfigStatus,
  FinishedPost,
  FrameworkExtractResult,
  GeneratedCopy,
  MaterialSearchResponse,
  MaterialOut,
  Platform,
  SafetyReport,
  TopicSuggestion,
  VideoReferenceOut
} from '../types';
import { FinishedCopyRail } from './FinishedCopyRail';
import { MaterialRadar } from './MaterialRadar';
import { ResultQualityPanel } from './ResultQualityPanel';
import { SettingsDrawer } from './SettingsDrawer';
import { TaskComposer } from './TaskComposer';

const defaultComposer: ComposerState = {
  platform: '小红书',
  topic: brandProfile.defaultTopic,
  wordCount: 450,
  persona: brandProfile.defaultPersona,
  tone: brandProfile.defaultTone,
  forbiddenWords: brandProfile.defaultForbiddenWords.join(', '),
  frameworkMode: 'auto',
  frameworkId: null,
  seed: ''
};

const MATERIAL_SEARCH_LIMIT = 50;
const MATERIAL_SEARCH_LIMIT_STEP = 50;
const MATERIAL_SEARCH_LIMIT_MAX = 200;
const AUTO_CONTEXT_MATERIAL_LIMIT = 5;
const initialMaterials = getVisibleCopywritingMaterials(fallbackMaterials);
const initialSearchMeta: Omit<MaterialSearchResponse, 'items'> = {
  total: initialMaterials.length,
  limit: initialMaterials.length,
  query: '',
  search_query: '',
  search_intent: {
    original_query: '',
    interpreted_as: '',
    expanded_terms: [],
    source: 'none' as const
  }
};

function parseForbiddenWords(value: string) {
  return value
    .split(/[,\n，、]+/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function AppShell() {
  const [config, setConfig] = useState<ConfigStatus>(fallbackConfig);
  const [materials, setMaterials] = useState<MaterialOut[]>(initialMaterials);
  const [frameworks, setFrameworks] = useState<MaterialOut[]>([]);
  const [videos, setVideos] = useState<VideoReferenceOut[]>([]);
  const [topics, setTopics] = useState<TopicSuggestion[]>(fallbackTopics);
  const [finished, setFinished] = useState<FinishedPost[]>(fallbackFinished);
  const [selectedMaterialIds, setSelectedMaterialIds] = useState<number[]>([]);
  const [selectedMaterialLookup, setSelectedMaterialLookup] = useState<Record<number, MaterialOut>>(() =>
    Object.fromEntries(initialMaterials.map((item) => [item.id, item]))
  );
  const [materialSearchMeta, setMaterialSearchMeta] = useState(initialSearchMeta);
  const [composer, setComposer] = useState<ComposerState>(defaultComposer);
  const [result, setResult] = useState<GeneratedCopy | null>(null);
  const [frameworkResult, setFrameworkResult] = useState<FrameworkExtractResult | null>(null);
  const [notice, setNotice] = useState('已加载演示工作台，启动后端后会自动连接真实数据。');
  const [isSyncing, setIsSyncing] = useState(false);
  const [isSuggesting, setIsSuggesting] = useState(false);
  const [isExtractingFramework, setIsExtractingFramework] = useState(false);
  const [isAnalyzingVideo, setIsAnalyzingVideo] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isChecking, setIsChecking] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [backendOnline, setBackendOnline] = useState(false);

  const selectedMaterials = useMemo(
    () => selectedMaterialIds.map((id) => selectedMaterialLookup[id]).filter((item): item is MaterialOut => Boolean(item)),
    [selectedMaterialIds, selectedMaterialLookup]
  );
  const visibleSelectedMaterialIds = useMemo(() => selectedMaterials.map((material) => material.id), [selectedMaterials]);

  useEffect(() => {
    void bootstrap();
  }, []);

  function rememberMaterials(nextMaterials: MaterialOut[]) {
    setSelectedMaterialLookup((current) => {
      const next = { ...current };
      nextMaterials.forEach((material) => {
        next[material.id] = material;
      });
      return next;
    });
  }

  function applyMaterialSearch(response: MaterialSearchResponse) {
    const visibleMaterials = getVisibleCopywritingMaterials(response.items);
    setMaterials(visibleMaterials);
    rememberMaterials(visibleMaterials);
    setMaterialSearchMeta({
      total: response.total,
      limit: response.limit,
      query: response.query,
      search_query: response.search_query,
      search_intent: response.search_intent
    });
    return visibleMaterials;
  }

  async function bootstrap() {
    try {
      await apiClient.health();
      setBackendOnline(true);
      const [status, loadedMaterials, loadedFinished] = await Promise.all([
        apiClient.getConfigStatus(),
        apiClient.searchMaterials({ limit: MATERIAL_SEARCH_LIMIT }),
        apiClient.getFinished()
      ]);
      setConfig(status);
      applyMaterialSearch(loadedMaterials);
      const loadedFrameworks = await apiClient.listFrameworks({ limit: 100 });
      setFrameworks(loadedFrameworks.items);
      const loadedVideos = await apiClient.listVideoReferences();
      setVideos(loadedVideos);
      setSelectedMaterialIds([]);
      if (loadedFinished.length) {
        setFinished(loadedFinished);
      }
      setNotice(status.obsidian_vault_exists ? '后端已连接，可以同步素材库。' : '后端已连接，但素材库路径还不存在。');
    } catch {
      setBackendOnline(false);
      setNotice('后端未连接，当前展示演示数据。启动 FastAPI 后即可接入真实素材和模型。');
    }
  }

  async function handleSearch(query: string, category: string, limit = MATERIAL_SEARCH_LIMIT) {
    if (!backendOnline) {
      const filtered = fallbackMaterials.filter((item) => {
        const text = `${item.title}${item.summary}${item.tags.join('')}`;
        return (!query || text.includes(query)) && (!category || item.category === category);
      });
      const visibleMaterials = getVisibleCopywritingMaterials(filtered.length ? filtered : fallbackMaterials);
      setMaterials(visibleMaterials);
      rememberMaterials(visibleMaterials);
      setMaterialSearchMeta({
        total: visibleMaterials.length,
        limit: visibleMaterials.length,
        query,
        search_query: query,
        search_intent: {
          original_query: query,
          interpreted_as: query,
          expanded_terms: query ? [query] : [],
          source: query ? 'local-fallback' : 'none'
        }
      });
      return;
    }
    const loaded = await apiClient.searchMaterials({ q: query, category, limit });
    applyMaterialSearch(loaded);
  }

  async function handleSync() {
    setIsSyncing(true);
    try {
      const sync = await apiClient.syncMaterials();
      const loaded = await apiClient.searchMaterials({ limit: MATERIAL_SEARCH_LIMIT });
      const loadedFrameworks = await apiClient.listFrameworks({ limit: 100 });
      const loadedVideos = await apiClient.listVideoReferences();
      setFrameworks(loadedFrameworks.items);
      setVideos(loadedVideos);
      const visibleMaterials = loaded.items.length ? applyMaterialSearch(loaded) : getVisibleCopywritingMaterials(fallbackMaterials);
      if (!loaded.items.length) {
        setMaterials(visibleMaterials);
        rememberMaterials(visibleMaterials);
        setMaterialSearchMeta({
          total: visibleMaterials.length,
          limit: visibleMaterials.length,
          query: '',
          search_query: '',
          search_intent: {
            original_query: '',
            interpreted_as: '',
            expanded_terms: [],
            source: 'none'
          }
        });
      }
      setNotice(`素材同步完成：扫描 ${sync.scanned_files}，新增 ${sync.created}，更新 ${sync.updated}。`);
    } catch (error) {
      setNotice(error instanceof Error ? `同步失败：${error.message}` : '同步失败，请检查后端。');
    } finally {
      setIsSyncing(false);
    }
  }

  async function handleSuggest() {
    setIsSuggesting(true);
    try {
      const nextTopics = backendOnline
        ? await apiClient.suggestTopics({ seed: composer.topic, platform: composer.platform, limit: 3 })
        : fallbackTopics;
      setTopics(nextTopics);
      const seedLabel = composer.topic.trim() || '当前选题';
      const usedFallback = nextTopics.some((topic) => topic.source === 'local-fallback');
      setNotice(
        usedFallback
          ? `中转站暂时不可用，已根据「${seedLabel}」用本地兜底生成 ${nextTopics.length} 个选题。`
          : `已根据「${seedLabel}」生成 ${nextTopics.length} 个可用选题。`
      );
    } catch (error) {
      setTopics(fallbackTopics);
      setNotice(error instanceof Error ? `选题推荐失败：${error.message}` : '选题推荐失败。');
    } finally {
      setIsSuggesting(false);
    }
  }

  async function handleGenerate() {
    if (!composer.topic.trim()) {
      setNotice('请先填写选题。');
      return;
    }

    setIsGenerating(true);
    try {
      const payload = {
        platform: composer.platform,
        topic: composer.topic,
        word_count: composer.wordCount,
        persona: composer.persona,
        tone: composer.tone,
        forbidden_words: parseForbiddenWords(composer.forbiddenWords),
        material_ids: visibleSelectedMaterialIds,
        framework_mode: composer.frameworkMode,
        framework_id: composer.frameworkId,
        seed: composer.seed
      };
      const generated = backendOnline ? await apiClient.generateCopy(payload) : fallbackGeneratedCopy;
      setResult(generated);
      setNotice(`文案已生成，质检分 ${generated.quality.score}。`);
    } catch (error) {
      if (!backendOnline) {
        setResult(fallbackGeneratedCopy);
      }
      setNotice(error instanceof Error ? `生成失败：${error.message}` : '生成失败，请检查后端窗口。');
    } finally {
      setIsGenerating(false);
    }
  }

  async function handleExtractFramework() {
    if (!composer.topic.trim()) {
      setNotice('请先填写选题，再提取框架。');
      return;
    }
    if (!backendOnline) {
      setNotice('后端未连接，无法保存框架。启动后端后再提取。');
      return;
    }

    setIsExtractingFramework(true);
    try {
      const extracted = await apiClient.extractFramework({
        platform: composer.platform,
        topic: composer.topic,
        material_ids: visibleSelectedMaterialIds,
        seed: composer.seed,
        save_to_library: true,
        use_reference_library: true
      });
      setFrameworkResult(extracted);
      const loaded = await apiClient.searchMaterials({ limit: MATERIAL_SEARCH_LIMIT });
      const loadedFrameworks = await apiClient.listFrameworks({ limit: 100 });
      applyMaterialSearch(loaded);
      setFrameworks(loadedFrameworks.items);
      const savedFramework = loadedFrameworks.items.find((item) => item.path === extracted.saved_path);
      if (savedFramework) {
        setComposer((current) => ({ ...current, frameworkMode: 'manual', frameworkId: savedFramework.id }));
      }
      setNotice(
        extracted.saved_path
          ? `已提取框架并保存到框架库：${extracted.title}`
          : `已提取框架：${extracted.title}`
      );
    } catch (error) {
      setNotice(error instanceof Error ? `框架提取失败：${error.message}` : '框架提取失败，请检查后端窗口。');
    } finally {
      setIsExtractingFramework(false);
    }
  }

  async function handleAnalyzeVideo(videoPath: string) {
    if (!backendOnline) {
      setNotice('后端未连接，无法分析参考视频。');
      return;
    }

    setIsAnalyzingVideo(true);
    try {
      const analyzed = await apiClient.analyzeVideoReference({
        video_path: videoPath,
        platform: composer.platform,
        topic: '',
        seed: composer.seed
      });
      setFrameworkResult(analyzed.framework);
      const [loadedMaterials, loadedFrameworks, loadedVideos] = await Promise.all([
        apiClient.searchMaterials({ limit: MATERIAL_SEARCH_LIMIT }),
        apiClient.listFrameworks({ limit: 100 }),
        apiClient.listVideoReferences()
      ]);
      applyMaterialSearch(loadedMaterials);
      setFrameworks(loadedFrameworks.items);
      setVideos(loadedVideos);
      const savedFramework = loadedFrameworks.items.find((item) => item.path === analyzed.framework.saved_path);
      if (savedFramework) {
        setComposer((current) => ({ ...current, frameworkMode: 'manual', frameworkId: savedFramework.id }));
      }
      setNotice(`参考视频分析完成，已生成框架：${analyzed.framework.title}`);
    } catch (error) {
      setNotice(error instanceof Error ? `参考视频分析失败：${error.message}` : '参考视频分析失败，请检查后端日志。');
    } finally {
      setIsAnalyzingVideo(false);
    }
  }

  async function handleCheck() {
    if (!result) {
      setNotice('请先生成一篇文案。');
      return;
    }
    setIsChecking(true);
    try {
      const quality: SafetyReport = backendOnline
        ? await apiClient.checkCopy(result.body, result.platform, parseForbiddenWords(composer.forbiddenWords))
        : result.quality;
      setResult({ ...result, quality });
      setNotice(`质检完成：${quality.risk_level}风险，得分 ${quality.score}。`);
    } catch (error) {
      setNotice(error instanceof Error ? `质检失败：${error.message}` : '质检失败。');
    } finally {
      setIsChecking(false);
    }
  }

  async function handleSave() {
    if (!result) {
      setNotice('请先生成一篇文案。');
      return;
    }
    setIsSaving(true);
    try {
      const payload = {
        title: result.title,
        body: result.body,
        platform: result.platform,
        score: result.quality.score,
        risk_level: result.quality.risk_level,
        tags: result.tags,
        source: '结果与质检',
        generation_id: result.id || null
      };
      const saved = backendOnline
        ? await apiClient.saveFinished(payload)
        : { ...payload, id: Date.now(), created_at: new Date().toISOString() };
      setFinished((items) => [saved, ...items.filter((item) => item.id !== saved.id)].slice(0, 20));
      setNotice('已保存到成品文案库。');
    } catch (error) {
      setNotice(error instanceof Error ? `保存失败：${error.message}` : '保存失败。');
    } finally {
      setIsSaving(false);
    }
  }

  function toggleMaterial(material: MaterialOut) {
    rememberMaterials([material]);
    setSelectedMaterialIds((ids) =>
      ids.includes(material.id) ? ids.filter((item) => item !== material.id) : [...ids, material.id]
    );
  }

  function selectTopMaterials(count = 5) {
    const nextMaterials = materials.slice(0, count);
    if (!nextMaterials.length) {
      setNotice('当前没有可引用素材。');
      return;
    }
    rememberMaterials(nextMaterials);
    setSelectedMaterialIds(nextMaterials.map((item) => item.id));
    setNotice(`已引用当前最相关的 ${nextMaterials.length} 条素材。`);
  }

  function applyTopic(topic: TopicSuggestion) {
    setComposer((current) => ({ ...current, topic: topic.title, seed: topic.prompt, platform: topic.platform as Platform }));
    setNotice(`已套用选题：${topic.title}`);
  }

  function handleComposerChange(nextComposer: ComposerState) {
    setComposer(nextComposer);
  }

  function handleFrameworkModeChange(mode: ComposerState['frameworkMode']) {
    setComposer((current) => ({
      ...current,
      frameworkMode: mode,
      frameworkId: mode === 'manual' ? current.frameworkId : null
    }));
  }

  function handleFrameworkChange(id: number | null) {
    setComposer((current) => ({ ...current, frameworkMode: 'manual', frameworkId: id }));
  }

  function handleTopicChange(topic: string) {
    setComposer((current) => ({ ...current, topic, seed: '' }));
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Zap size={20} />
          </div>
          <div>
            <h1>{brandProfile.brandName}内容工作台</h1>
            <p>{brandProfile.personalIpDisplayName} · Obsidian 素材驱动</p>
          </div>
        </div>

        <div className="status-strip">
          <span className="status-chip hot">
            <Database size={15} />
            素材 {materials.length} 条
          </span>
          <span className="status-chip ai">
            <Sparkles size={15} />
            {config.openai_model}
          </span>
          <span className={`status-chip ${backendOnline ? 'success' : 'warning'}`}>
            {backendOnline ? '后端在线' : '演示模式'}
          </span>
        </div>

        <div className="topbar-actions">
          <button className="icon-text-button" onClick={handleSync} disabled={isSyncing}>
            <RefreshCw size={16} className={isSyncing ? 'spin' : ''} />
            同步
          </button>
          <button className="icon-button" onClick={() => setSettingsOpen(true)} aria-label="打开设置">
            <Settings size={18} />
          </button>
        </div>
      </header>

      <main className="workspace">
        <MaterialRadar
          materials={materials}
          selectedIds={visibleSelectedMaterialIds}
          selectedMaterials={selectedMaterials}
          autoSelectLimit={AUTO_CONTEXT_MATERIAL_LIMIT}
          searchMeta={materialSearchMeta}
          searchLimitStep={MATERIAL_SEARCH_LIMIT_STEP}
          maxSearchLimit={MATERIAL_SEARCH_LIMIT_MAX}
          isSyncing={isSyncing}
          onSearch={handleSearch}
          onSelectTop={selectTopMaterials}
          onSync={handleSync}
          onToggle={toggleMaterial}
        />
        <TaskComposer
          composer={composer}
          topics={topics}
          selectedMaterialCount={selectedMaterials.length}
          autoSelectLimit={AUTO_CONTEXT_MATERIAL_LIMIT}
          frameworkResult={frameworkResult}
          frameworks={frameworks}
          videos={videos}
          isSuggesting={isSuggesting}
          isExtracting={isExtractingFramework}
          isAnalyzingVideo={isAnalyzingVideo}
          isGenerating={isGenerating}
          onChange={handleComposerChange}
          onTopicChange={handleTopicChange}
          onSuggest={handleSuggest}
          onApplyTopic={applyTopic}
          onFrameworkModeChange={handleFrameworkModeChange}
          onFrameworkChange={handleFrameworkChange}
          onExtractFramework={handleExtractFramework}
          onAnalyzeVideo={handleAnalyzeVideo}
          onGenerate={handleGenerate}
        />
        {result ? (
          <ResultQualityPanel
            result={result}
            targetWordCount={composer.wordCount}
            isChecking={isChecking}
            isSaving={isSaving}
            onCheck={handleCheck}
            onSave={handleSave}
          />
        ) : (
          <section className="panel result-panel">
            <div className="panel-heading">
              <div>
                <span className="section-kicker">结果与质检</span>
                <h2>等待生成</h2>
              </div>
              <span className="risk-pill low">就绪</span>
            </div>
            <div className="generation-source-card model">
              <div>
                <strong>{config.openai_configured ? `AI 已匹配：${config.openai_model}` : 'AI 尚未配置'}</strong>
                <p>{backendOnline ? '填写选题后点击生成，系统会调用当前后端和大模型生成文案。' : '当前后端未连接，启动后会自动读取真实配置。'}</p>
              </div>
              <div className="generation-source-facts">
                <span>{backendOnline ? '后端在线' : '演示模式'}</span>
                <span>素材 {selectedMaterials.length} 条</span>
              </div>
            </div>
          </section>
        )}
      </main>

      <FinishedCopyRail finished={finished} notice={notice} />
      <SettingsDrawer config={config} open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  );
}
