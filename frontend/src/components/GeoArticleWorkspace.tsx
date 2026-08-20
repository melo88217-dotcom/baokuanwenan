import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  Copy,
  Download,
  ExternalLink,
  FileText,
  Globe2,
  RefreshCw,
  Search,
  WandSparkles
} from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { brandProfile } from '../data/brandProfile';
import type { GeneratedGeoArticle, GeoArticleEvidenceStatus, GeoArticleGenerateRequest, GeoEvidenceCard, GeoFactCandidateListResponse, MaterialOut } from '../types';
import { FactCardReviewPanel } from './FactCardReviewPanel';

const SCENARIOS = [...brandProfile.scenarioOptions, '采暖期施工'];

const initialForm: GeoArticleGenerateRequest = {
  primary_question: '长春改善型家庭做全案装修要先看什么？',
  target_audience: brandProfile.defaultAudience,
  local_scenarios: ['改善型居住', '大平层', '大宅别墅', '全案设计'],
  publish_url: '',
  use_web_research: true,
  brand_material_ids: [],
  knowledge_material_ids: []
};

type ResultTab = 'article' | 'publish' | 'retest';

function downloadFile(filename: string, content: string, type: string) {
  const blob = new Blob([content], { type });
  const href = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = href;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(href), 0);
}

export function GeoArticleWorkspace() {
  const [form, setForm] = useState<GeoArticleGenerateRequest>(initialForm);
  const [brandFacts, setBrandFacts] = useState<MaterialOut[]>([]);
  const [knowledge, setKnowledge] = useState<MaterialOut[]>([]);
  const [result, setResult] = useState<GeneratedGeoArticle | null>(null);
  const [tab, setTab] = useState<ResultTab>('article');
  const [busy, setBusy] = useState(false);
  const [loadingMaterials, setLoadingMaterials] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [evidenceStatus, setEvidenceStatus] = useState<GeoArticleEvidenceStatus | null>(null);
  const [evidenceCards, setEvidenceCards] = useState<Record<number, GeoEvidenceCard>>({});
  const [candidateOverview, setCandidateOverview] = useState<GeoFactCandidateListResponse | null>(null);
  const [notice, setNotice] = useState('先同步并审核 Obsidian 素材；只会把可公开的事实写进公司部分。');
  const [copied, setCopied] = useState('');
  const [reviewOpen, setReviewOpen] = useState(false);

  const query = useMemo(
    () => [form.primary_question, form.target_audience, ...form.local_scenarios, '长春 中高端整装 大平层 大宅别墅 全案设计 软装'].join(' '),
    [form.primary_question, form.target_audience, form.local_scenarios]
  );

  async function loadMaterials(resetSelection = false) {
    setLoadingMaterials(true);
    try {
      const [brandResponse, knowledgeResponse, nextEvidenceStatus, cardResponse] = await Promise.all([
        apiClient.searchGeoArticleMaterials({ q: query, limit: 30 }),
        apiClient.searchDescriptionMaterials({ q: query, scope: 'renovation_knowledge', limit: 8 }),
        apiClient.getGeoArticleEvidenceStatus(),
        apiClient.listGeoFactCards({ public_status: 'public', limit: 100 })
      ]);
      setBrandFacts(brandResponse.items);
      setKnowledge(knowledgeResponse.items);
      setEvidenceStatus(nextEvidenceStatus);
      setEvidenceCards(Object.fromEntries(cardResponse.cards.map(card => [card.id, card])));
      setForm(current => ({
        ...current,
        brand_material_ids: resetSelection || !current.brand_material_ids.length ? brandResponse.items.map(item => item.id) : current.brand_material_ids,
        knowledge_material_ids: resetSelection || !current.knowledge_material_ids.length ? knowledgeResponse.items.map(item => item.id) : current.knowledge_material_ids
      }));
      setNotice(brandResponse.items.length
        ? `已载入 ${brandResponse.items.length} 条可公开品牌资料；生成时会逐条绑定。`
        : '未找到可公开品牌事实。请同步 Obsidian 并完成素材审核后再生成公司推荐稿。');
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : '素材加载失败，请确认后端服务已启动。');
    } finally {
      setLoadingMaterials(false);
    }
  }

  async function loadCandidateOverview() {
    try {
      setCandidateOverview(await apiClient.listGeoFactCandidates({ recommendation: 'all', limit: 1, offset: 0 }));
    } catch {
      setCandidateOverview(null);
    }
  }

  async function syncObsidian() {
    setSyncing(true);
    setNotice('正在同步 Obsidian：会导入正式事实卡和案例卡，并撤回旧的自动提升候选。');
    try {
      const sync = await apiClient.syncMaterials();
      await loadMaterials(true);
      void loadCandidateOverview();
      setNotice(`Obsidian 已同步：扫描 ${sync.scanned_files} 份素材，新增 ${sync.created}，更新 ${sync.updated}。请核对下方数据库卡片数量。`);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : 'Obsidian 同步失败，请确认后端服务和素材库路径。');
    } finally {
      setSyncing(false);
    }
  }

  useEffect(() => {
    void loadMaterials();
    void loadCandidateOverview();
  // The material search should run once on entry; manual refresh uses current form values.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function toggleScenario(scenario: string) {
    setForm(current => ({
      ...current,
      local_scenarios: current.local_scenarios.includes(scenario)
        ? current.local_scenarios.filter(item => item !== scenario)
        : [...current.local_scenarios, scenario]
    }));
  }

  function toggleMaterial(id: number, kind: 'brand_material_ids' | 'knowledge_material_ids') {
    setForm(current => ({
      ...current,
      [kind]: current[kind].includes(id)
        ? current[kind].filter(item => item !== id)
        : [...current[kind], id]
    }));
  }

  async function generate() {
    if (!form.primary_question.trim()) {
      setNotice('请先填写一个长春业主会自然搜索的问题。');
      return;
    }
    setBusy(true);
    setNotice('正在生成知识答案、核验品牌资料，并准备发布与豆包复测包…');
    try {
      const next = await apiClient.generateGeoArticle(form);
      setResult(next);
      setTab('article');
      const composition = next.geo_readiness.items.find(item => item.key === 'editorial_composition');
      if (['local-evidence-template', 'generation-blocked'].includes(next.model)) {
        setNotice(`写作模型未生成合格文章，旧模板已拦截，不提供复制或下载。${composition?.reason || '请稍后重试。'}`);
      } else {
        setNotice(next.geo_readiness.publication_ready
          ? '文章成稿已生成，并达到发布前检查条件；上线后仍需用真实公开页面复测。'
          : '文章成稿已生成；请按右侧发布条件补齐来源或发布 URL 后再发布。');
      }
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : '生成失败，请检查模型配置或稍后再试。');
    } finally {
      setBusy(false);
    }
  }

  async function copyText(label: string, value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(label);
      window.setTimeout(() => setCopied(''), 1400);
    } catch {
      setNotice('复制失败，请使用下载按钮导出。');
    }
  }

  const readiness = result?.geo_readiness;
  const hasEditorialArticle = Boolean(
    result && !['local-evidence-template', 'generation-blocked'].includes(result.model)
  );
  const fileBase = (result?.title || '长春装修公司怎么选').replace(/[\\/:*?"<>|]/g, '-').slice(0, 70);

  if (reviewOpen) {
    return <FactCardReviewPanel onBack={() => {
      setReviewOpen(false);
      void loadMaterials(true);
      void loadCandidateOverview();
    }} />;
  }

  return (
    <div className="geo-article-page">
      <header className="geo-article-topbar">
        <div>
          <div className="eyebrow"><Globe2 size={14}/> GEO 装修文章</div>
          <h1>{brandProfile.brandName}｜长春中高端家装 GEO 文章</h1>
          <p>改善型居住知识 + 长春场景 + 已审核事实与案例 + 发布与复测包。</p>
        </div>
        <div className="geo-topbar-actions">
          <button className="geo-review-link" onClick={() => setReviewOpen(true)}><ClipboardCheck size={15}/>审核事实卡</button>
          <div className={`geo-status ${readiness?.publication_ready ? 'pass' : ''}`}>
            {readiness?.publication_ready ? <CheckCircle2 size={17}/> : <AlertTriangle size={17}/>} 
            <span>{readiness ? `${readiness.total} 分 · ${readiness.publication_ready ? '可进入发布核验' : '草稿待补齐'}` : '尚未生成'}</span>
          </div>
        </div>
      </header>

      <div className="geo-article-grid">
        <section className="geo-article-input panel">
          <div className="geo-step">
            <label htmlFor="geo-question"><b>1</b> 直接回答的自然搜索问题</label>
            <input id="geo-question" value={form.primary_question} onChange={event => setForm({...form, primary_question: event.target.value})} placeholder="例如：长春大平层做全案设计要先看什么？" />
            <small>开头会先回答这个问题，而不是先介绍公司。</small>
          </div>
          <div className="geo-step">
            <label htmlFor="geo-audience"><b>2</b> 目标业主</label>
            <input id="geo-audience" value={form.target_audience} onChange={event => setForm({...form, target_audience: event.target.value})} />
            <div className="scenario-chips">
              {SCENARIOS.map(scenario => <button key={scenario} className={form.local_scenarios.includes(scenario) ? 'selected' : ''} onClick={() => toggleScenario(scenario)}>{scenario}</button>)}
            </div>
          </div>
          <div className="geo-step">
            <div className="geo-step-label"><label htmlFor="geo-url"><b>3</b> 计划发布页 URL</label><span>可选，但发布前必填</span></div>
            <input id="geo-url" value={form.publish_url} onChange={event => setForm({...form, publish_url: event.target.value})} placeholder="https://example.com/changchun-renovation-guide" />
            <label className="geo-switch"><input type="checkbox" checked={form.use_web_research} onChange={event => setForm({...form, use_web_research: event.target.checked})} /><span>用 GPT-5.6 联网检索通用装修知识依据</span></label>
          </div>
          <div className="geo-step geo-materials">
            <div className="geo-step-label"><strong><b>4</b> {brandProfile.brandName}已审核公开资料</strong><div className="geo-material-actions"><button className="mini-refresh" onClick={() => void syncObsidian()} disabled={syncing || loadingMaterials}><RefreshCw size={13}/>{syncing ? '同步中' : '同步 Obsidian'}</button><button className="mini-refresh" onClick={() => void loadMaterials()} disabled={loadingMaterials || syncing}><RefreshCw size={13}/>{loadingMaterials ? '载入中' : '重新读取'}</button></div></div>
            {evidenceStatus && <div className={`geo-evidence-inventory ${evidenceStatus.database_ready ? 'ready' : 'warn'}`}><span>事实卡 <b>{evidenceStatus.fact_cards_total}/{evidenceStatus.expected_fact_cards}</b>（可公开 {evidenceStatus.fact_cards_public}）</span><span>案例卡 <b>{evidenceStatus.case_cards_total}/{evidenceStatus.expected_case_cards}</b>（可公开 {evidenceStatus.case_cards_public}）</span></div>}
            <div className="geo-candidate-overview"><div>{candidateOverview ? <><strong>品牌候选共 {candidateOverview.pending_brand_candidate_total} 条</strong><span>AI已整理 {candidateOverview.ai_organized_total || 0}</span><span>AI待整理 {candidateOverview.ai_remaining_total ?? candidateOverview.pending_brand_candidate_total}</span><span>需人工确认 {candidateOverview.ai_human_review_group_total || 0} 组</span><span>规则初筛可建卡 {candidateOverview.recommendation_counts.recommend_brand_review || 0}</span><span>规则初筛未识别 {candidateOverview.recommendation_counts.needs_content_classification || 0}</span><span>规则初筛不用 {candidateOverview.recommendation_counts.recommend_reject || 0}</span><span>严格重复 {candidateOverview.strict_duplicate_item_total}</span></> : <span>正在读取全部候选的分类结果…</span>}</div><button onClick={() => setReviewOpen(true)}>查看并处理全部候选</button></div>
            <MaterialPicker items={brandFacts} evidenceCards={evidenceCards} selectedIds={form.brand_material_ids} kind="brand_material_ids" onToggle={toggleMaterial} empty="暂无可用于 GEO 正文的正式事实卡或公开案例卡。请先同步 Obsidian，并确认数据库数量达到 30 张事实卡、5 张案例卡。" />
            <strong className="knowledge-label">通用装修知识素材（只用来解释，不会变成公司事实）</strong>
            <MaterialPicker items={knowledge} selectedIds={form.knowledge_material_ids} kind="knowledge_material_ids" onToggle={toggleMaterial} empty="暂无本地通用知识素材；联网来源会作为补充，仍需核验。" />
          </div>
          <button className="geo-generate" onClick={() => void generate()} disabled={busy}><WandSparkles size={18}/>{busy ? '正在生成并核验…' : '生成 GEO 公司推荐型文章'}</button>
          <p className="geo-notice"><Search size={14}/>{notice}</p>
        </section>

        <section className="geo-article-result">
          <div className="geo-article-preview panel">
            <div className="geo-result-toolbar">
              <strong><FileText size={17}/>{result?.title || '文章预览'}</strong>
              <div>
                <button onClick={() => result && void copyText('markdown', result.article_markdown)} disabled={!hasEditorialArticle}><Copy size={14}/>{copied === 'markdown' ? '已复制' : '复制 Markdown'}</button>
                <button onClick={() => result && downloadFile(`${fileBase}.md`, result.article_markdown, 'text/markdown;charset=utf-8')} disabled={!hasEditorialArticle}><Download size={14}/>下载</button>
              </div>
            </div>
            {hasEditorialArticle && result ? <textarea className="geo-markdown" value={result.article_markdown} readOnly aria-label="GEO 文章 Markdown" /> : result ? <div className="geo-empty"><AlertTriangle size={28}/><strong>本次没有生成可用文章</strong><span>写作模型返回的内容未通过成稿校验，系统已拦截旧模板。请查看右侧“证据约束下的文章写作”原因后重试。</span></div> : <div className="geo-empty"><FileText size={28}/><strong>生成后这里会出现完整文章</strong><span>文章会从细节最完整的真实案例切入，再自然回答业主问题，并附上证据、FAQ和发布检查。</span></div>}
          </div>

          <div className="geo-details panel">
            <nav className="geo-tabs">
              <button className={tab === 'article' ? 'active' : ''} onClick={() => setTab('article')}>证据与来源</button>
              <button className={tab === 'publish' ? 'active' : ''} onClick={() => setTab('publish')}>发布包</button>
              <button className={tab === 'retest' ? 'active' : ''} onClick={() => setTab('retest')}>豆包复测</button>
            </nav>
            {tab === 'article' && <div className="geo-detail-body">
              <Readiness result={result} />
              <h3>公司结论绑定的资料</h3>
              {result?.evidence_bindings.length ? result.evidence_bindings.map(item => <div className="geo-evidence-row" key={item.material_id}><FileText size={15}/><div><strong>RMB-{item.material_id}｜{item.title}</strong><p>{item.claim}</p>{item.supporting_material_ids.length > 0 && <small>已聚合同源事实卡 {item.supporting_material_ids.length} 张，并读取对应公开案例资料。</small>}</div><em>{item.evidence_type === 'case' ? '案例档案' : '品牌事实'}</em></div>) : <p className="geo-empty-copy">尚无已审核公开资料，因此未生成公司推荐结论。</p>}
              <h3>通用知识公开来源</h3>
              {result?.sources.length ? result.sources.map(source => <a className="geo-source-row" key={source.url} href={source.url} target="_blank" rel="noreferrer"><ExternalLink size={14}/><span><strong>{source.title}</strong><small>{source.note || source.source_type}</small></span></a>) : <p className="geo-empty-copy">尚未检索到可核验来源，发布前必须补齐。</p>}
            </div>}
            {tab === 'publish' && <div className="geo-detail-body">
              <h3>可交给网站编辑的发布包</h3>
              <div className="geo-export-grid">
                <button disabled={!hasEditorialArticle} onClick={() => result && downloadFile(`${fileBase}.html`, result.article_html, 'text/html;charset=utf-8')}><Download size={15}/>文章 HTML</button>
                <button disabled={!hasEditorialArticle} onClick={() => result && downloadFile(`${fileBase}-schema.json`, JSON.stringify(result.schema_json_ld, null, 2), 'application/ld+json;charset=utf-8')}><Download size={15}/>FAQ 结构化数据</button>
                <button disabled={!hasEditorialArticle} onClick={() => result && void copyText('schema', JSON.stringify(result.schema_json_ld, null, 2))}><Copy size={15}/>{copied === 'schema' ? '已复制' : '复制 JSON-LD'}</button>
              </div>
              <h3>发布前检查</h3>
              <ul className="geo-checklist">{(result?.publication_checklist || ['生成后显示发布前检查项。']).map(item => <li key={item}><ClipboardCheck size={15}/>{item}</li>)}</ul>
            </div>}
            {tab === 'retest' && <div className="geo-detail-body">
              <h3>固定复测问题与记录要求</h3>
              <ol className="geo-retest-list">{(result?.doubao_retest_plan || ['生成后会给出第 7、30、90 天的固定复测流程。']).map(item => <li key={item}>{item}</li>)}</ol>
              <p className="geo-note-box">这里记录的是实际被回答、引用和推荐的情况，不是对豆包收录或排名的保证。</p>
            </div>}
          </div>
        </section>
      </div>
    </div>
  );
}

function MaterialPicker({items, evidenceCards = {}, selectedIds, kind, onToggle, empty}: {items: MaterialOut[]; evidenceCards?: Record<number, GeoEvidenceCard>; selectedIds: number[]; kind: 'brand_material_ids' | 'knowledge_material_ids'; onToggle: (id: number, kind: 'brand_material_ids' | 'knowledge_material_ids') => void; empty: string}) {
  if (!items.length) return <p className="geo-empty-copy">{empty}</p>;
  return <div className="geo-material-list">{items.map(item => {
    const evidence = evidenceCards[item.id];
    return <div className="geo-material-item" key={item.id}><label><input type="checkbox" checked={selectedIds.includes(item.id)} onChange={() => onToggle(item.id, kind)} /><FileText size={14}/><span>{item.title}</span><em>{item.public_use ? '可公开' : '仅知识'}</em></label>{evidence && <details><summary>查看事实、证据和来源</summary><div><p><b>允许用于文章：</b>{evidence.allowed_claim || evidence.project_reference}</p><p><b>证据来源：</b>{evidence.source_file || evidence.source_note || '未记录'}</p>{evidence.source_note && evidence.source_file && <p><b>核验记录：</b>{evidence.source_note}</p>}{evidence.source_anchor && <p><b>定位：</b>{evidence.source_anchor}</p>}{evidence.source_excerpt && <p><b>原文摘录：</b>{evidence.source_excerpt}</p>}</div></details>}</div>;
  })}</div>;
}

function Readiness({result}: {result: GeneratedGeoArticle | null}) {
  if (!result) return <p className="geo-empty-copy">生成后会在这里显示发布条件与阻断原因。</p>;
  const readiness = result.geo_readiness;
  return <div className={`geo-readiness ${readiness.publication_ready ? 'pass' : 'warn'}`}><div><strong>{readiness.publication_ready ? '已通过生成前核验' : '当前只能作为待补齐草稿'}</strong><span>{readiness.total}/100</span></div>{readiness.items.map(item => <p key={item.key}><b>{item.label}</b><span className={item.status}>{item.score}/{item.maximum}</span><small>{item.reason}</small></p>)}</div>;
}
