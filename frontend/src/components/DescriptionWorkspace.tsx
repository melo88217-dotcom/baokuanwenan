import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle, Check, CheckCircle2, Copy, Database, FileText,
  RefreshCw, RotateCw, Settings, ShieldCheck, Sparkles, WandSparkles
} from 'lucide-react';
import { apiClient } from '../api/client';
import type {
  BrandFactReviewBatch, ConfigStatus, DescriptionGenerateRequest, DescriptionIntentSuggestion,
  DescriptionPlatform, GeneratedDescription, GeoEvidenceReviewAction, MaterialOut
} from '../types';
import { brandProfile } from '../data/brandProfile';

const platforms: DescriptionPlatform[] = ['抖音', '小红书', '视频号', '快手'];
const contentTypes = [...brandProfile.contentTypes];
const scenarioOptions = [...brandProfile.scenarioOptions];
const reviewActionLabels: Record<GeoEvidenceReviewAction, string> = {
  approve_brand_fact: '已批准为品牌事实',
  approve_renovation_knowledge: '已归入装修知识',
  reject: '已驳回'
};

const initialForm: DescriptionGenerateRequest = {
  platform: '抖音', has_script: true, original_title: '',
  original_script: '这条视频想讲装修设计不是先问客户喜欢什么风格，而是先了解常住人口、孩子年龄、是否和老人同住、是否养宠物，再规划未来几年住得舒服、用得顺手的空间。',
  original_description: '', video_brief: '', content_type: '全案设计',
  primary_search_question: '', search_intent: '', target_audience: brandProfile.defaultAudience, scene: '',
  need_hashtags: true, hashtags: [...brandProfile.defaultHashtags],
  brand_material_ids: [], knowledge_material_ids: [], material_ids: []
};

export function DescriptionWorkspace() {
  const [config, setConfig] = useState<ConfigStatus | null>(null);
  const [brandFacts, setBrandFacts] = useState<MaterialOut[]>([]);
  const [reviewItems, setReviewItems] = useState<MaterialOut[]>([]);
  const [knowledgeMaterials, setKnowledgeMaterials] = useState<MaterialOut[]>([]);
  const [reviewBatches, setReviewBatches] = useState<BrandFactReviewBatch[]>([]);
  const [brandCounts, setBrandCounts] = useState({ matched: 0, catalog: 0 });
  const [reviewCounts, setReviewCounts] = useState({ matched: 0, catalog: 0 });
  const [knowledgeCounts, setKnowledgeCounts] = useState({ matched: 0, catalog: 0 });
  const [intents, setIntents] = useState<DescriptionIntentSuggestion[]>([]);
  const [form, setForm] = useState(initialForm);
  const [result, setResult] = useState<GeneratedDescription | null>(null);
  const [tab, setTab] = useState<'evidence' | 'questions' | 'checks'>('evidence');
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [contextDirty, setContextDirty] = useState(false);
  const [reviewingId, setReviewingId] = useState<number | null>(null);
  const [reviewingBatchIds, setReviewingBatchIds] = useState<string[]>([]);
  const [selectedReviewBatchIds, setSelectedReviewBatchIds] = useState<string[]>([]);
  const [notice, setNotice] = useState('先更新主搜索问题和两类证据，再生成 GEO 长文。');
  const [copied, setCopied] = useState(false);
  const [tagDraft, setTagDraft] = useState('');
  const [refreshingIntents, setRefreshingIntents] = useState(false);
  const evidenceRequestSequence = useRef(0);

  const sourceText = useMemo(() => form.has_script
    ? `${form.original_title}\n${form.original_script}\n${form.original_description}`.trim()
    : form.video_brief.trim(), [form]);

  useEffect(() => { void bootstrap(); }, []);

  async function bootstrap() {
    try {
      const [nextConfig] = await Promise.all([
        apiClient.getConfigStatus(),
        refreshGeoContext(),
        refreshReviewBatches()
      ]);
      setConfig(nextConfig);
    } catch { setNotice('后端未连接，启动后端后即可更新 GEO 问题和证据。'); }
  }

  async function refreshGeoContext(forceNewSuggestions = false) {
    if (forceNewSuggestions) {
      setRefreshingIntents(true);
      setNotice('正在重新理解第二步原文，换一批搜索问题…');
    }
    const requestId = ++evidenceRequestSequence.current;
    let nextIntents: DescriptionIntentSuggestion[];
    try {
      nextIntents = await apiClient.suggestDescriptionIntents({
        source_text: sourceText,
        content_type: form.content_type,
        target_audience: form.target_audience,
        scene: form.scene,
        excluded_questions: forceNewSuggestions ? intents.map(item => item.question) : []
      });
    } catch (error) {
      if (requestId !== evidenceRequestSequence.current) return;
      throw error;
    } finally {
      if (forceNewSuggestions) setRefreshingIntents(false);
    }
    if (requestId !== evidenceRequestSequence.current) return;
    const primaryQuestion = forceNewSuggestions
      ? nextIntents[0]?.question || ''
      : form.primary_search_question || nextIntents[0]?.question || '';
    const searchIntent = forceNewSuggestions
      ? nextIntents[0]?.intent || ''
      : form.search_intent || nextIntents[0]?.intent || '';
    setIntents(nextIntents);
    await refreshEvidence(primaryQuestion, searchIntent, requestId);
  }

  async function refreshReviewBatches() {
    const nextBatches = await apiClient.getBrandFactReviewBatches();
    const nextBatchIds = new Set(nextBatches.map(batch => batch.batch_id));
    setReviewBatches(nextBatches);
    setSelectedReviewBatchIds(current => current.filter(batchId => nextBatchIds.has(batchId)));
  }

  async function refreshEvidence(
    primaryQuestion: string,
    searchIntent: string,
    inheritedRequestId?: number
  ) {
    const requestId = inheritedRequestId ?? ++evidenceRequestSequence.current;
    const query = [
      primaryQuestion,
      searchIntent,
      form.content_type,
      form.target_audience,
      form.scene
    ].filter(Boolean).join(' ').trim();
    let searchResults: Awaited<ReturnType<typeof apiClient.searchDescriptionMaterials>>[];
    try {
      searchResults = await Promise.all([
        apiClient.searchDescriptionMaterials({ q: query, scope: 'brand_fact', limit: 5 }),
        apiClient.searchDescriptionMaterials({ q: query, scope: 'review_pending', limit: 8 }),
        apiClient.searchDescriptionMaterials({ q: query, scope: 'renovation_knowledge', limit: 5 })
      ]);
    } catch (error) {
      if (requestId !== evidenceRequestSequence.current) return;
      throw error;
    }
    if (requestId !== evidenceRequestSequence.current) return;
    const [brandSearch, reviewSearch, knowledgeSearch] = searchResults;
    setBrandFacts(brandSearch.items);
    setReviewItems(reviewSearch.items);
    setKnowledgeMaterials(knowledgeSearch.items);
    setBrandCounts({ matched: brandSearch.total, catalog: brandSearch.catalog_total ?? brandSearch.total });
    setReviewCounts({ matched: reviewSearch.total, catalog: reviewSearch.catalog_total ?? reviewSearch.total });
    setKnowledgeCounts({ matched: knowledgeSearch.total, catalog: knowledgeSearch.catalog_total ?? knowledgeSearch.total });
    setForm(current => ({
      ...current,
      primary_search_question: primaryQuestion,
      search_intent: searchIntent,
      brand_material_ids: brandSearch.items.map(item => item.id),
      knowledge_material_ids: knowledgeSearch.items.map(item => item.id),
      material_ids: []
    }));
    setContextDirty(false);
    setNotice(
      `当前匹配：品牌事实 ${brandSearch.total} 条、待审核 ${reviewSearch.total} 条、装修知识 ${knowledgeSearch.total} 条。`
    );
  }

  async function sync() {
    setSyncing(true);
    try {
      await apiClient.syncMaterials();
      await Promise.all([refreshGeoContext(), refreshReviewBatches()]);
    } catch (error) { setNotice(error instanceof Error ? error.message : '同步失败'); }
    finally { setSyncing(false); }
  }

  function chooseIntent(intent: DescriptionIntentSuggestion) {
    setForm(current => ({ ...current, primary_search_question: intent.question, search_intent: intent.intent }));
    setResult(null);
    setNotice('正在按新的主搜索问题更新证据…');
    void refreshEvidence(intent.question, intent.intent).catch(error => {
      setNotice(error instanceof Error ? error.message : '证据更新失败');
    });
  }

  async function reviewEvidence(id: number, action: GeoEvidenceReviewAction) {
    setReviewingId(id);
    try {
      await apiClient.reviewDescriptionMaterial(id, action);
      setNotice(`${reviewActionLabels[action]}，正在刷新证据…`);
      await Promise.all([
        refreshEvidence(form.primary_search_question, form.search_intent),
        refreshReviewBatches()
      ]);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '审核保存失败');
    } finally {
      setReviewingId(null);
    }
  }

  function toggleReviewBatchSelection(batchId: string) {
    setSelectedReviewBatchIds(current => current.includes(batchId)
      ? current.filter(item => item !== batchId)
      : [...current, batchId]);
  }

  function toggleAllReviewBatches() {
    const batchIds = reviewBatches.map(batch => batch.batch_id);
    setSelectedReviewBatchIds(current => current.length === batchIds.length
      && batchIds.every(batchId => current.includes(batchId))
      ? []
      : batchIds);
  }

  async function approveReviewBatches(batchIds: string[]) {
    const pendingBatchIds = [...new Set(batchIds)].filter(batchId =>
      reviewBatches.some(batch => batch.batch_id === batchId)
    );
    if (!pendingBatchIds.length) return;

    setReviewingBatchIds(pendingBatchIds);
    const approvedBatchIds: string[] = [];
    const failedBatchIds: string[] = [];
    let approvedCount = 0;
    try {
      for (const batchId of pendingBatchIds) {
        try {
          const result = await apiClient.approveBrandFactReviewBatch(batchId);
          approvedBatchIds.push(batchId);
          approvedCount += result.approved_count;
        } catch {
          failedBatchIds.push(batchId);
        }
      }
      await Promise.all([
        refreshEvidence(form.primary_search_question, form.search_intent),
        refreshReviewBatches()
      ]);
      setSelectedReviewBatchIds(current => current.filter(batchId => !approvedBatchIds.includes(batchId)));
      setNotice(failedBatchIds.length
        ? `已确认 ${approvedBatchIds.length} 批，共 ${approvedCount} 条品牌事实；${failedBatchIds.length} 批未完成，请重试。`
        : `已确认 ${approvedBatchIds.length} 批，共 ${approvedCount} 条品牌事实，正在刷新证据…`);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : '批量审核保存失败');
    } finally {
      setReviewingBatchIds([]);
    }
  }

  function toggleEvidence(id: number, kind: 'brand' | 'knowledge') {
    const key = kind === 'brand' ? 'brand_material_ids' : 'knowledge_material_ids';
    setForm(current => ({
      ...current,
      [key]: current[key].includes(id) ? current[key].filter(item => item !== id) : [...current[key], id]
    }));
  }

  async function generate() {
    if (!sourceText) { setNotice('请先填写原始文案或视频内容简述。'); return; }
    if (!form.primary_search_question.trim()) { setNotice('请先选择或填写一个主搜索问题。'); return; }
    if (contextDirty) { setNotice('视频内容、内容类型或家庭场景已经修改，请先更新主搜索问题和 GEO 证据。'); return; }
    setBusy(true);
    try {
      const generated = await apiClient.generateDescription(form);
      setResult(generated);
      setTab(generated.geo_readiness.publication_ready ? 'evidence' : 'checks');
      setNotice(generated.geo_readiness.publication_ready
        ? `GEO 成品已生成，内容准备度 ${generated.geo_readiness.total} 分。`
        : `生成了待修改稿：${generated.geo_readiness.blocking_reasons[0] || '请查看发布检查。'}`);
    } catch (error) { setNotice(error instanceof Error ? error.message : '生成失败'); }
    finally { setBusy(false); }
  }

  async function copyResult() {
    if (!result || !result.geo_readiness.publication_ready) return;
    await navigator.clipboard.writeText(result.description);
    setCopied(true); setTimeout(() => setCopied(false), 1400);
  }

  function addTag() {
    const tag = tagDraft.replace(/#/g, '').replace(/\s+/g, '').slice(0, 24);
    if (!tag) return;
    setForm(current => current.hashtags.includes(tag) || current.hashtags.length >= 12
      ? current
      : { ...current, hashtags: [...current.hashtags, tag] });
    setTagDraft('');
  }

  const readiness = result?.geo_readiness;
  const progress = result ? Math.min(100, (result.char_count / result.max_chars) * 100) : 0;
  const resultText = result?.description || '选择一个用户会搜索的主问题，并确认品牌事实与装修知识后，生成结果显示在这里。';

  return (
    <div className="description-page">
      <header className="description-topbar">
        <div><h1>{brandProfile.brandName}｜豆包 GEO 作品描述生成器</h1><p>{brandProfile.communicationClaim}生成有证据的 500–900 字长春中高端家装内容。</p></div>
        <div className="description-status">
          <span className="status-chip hot"><Database size={14}/>品牌事实 当前 {brandCounts.matched} / 全库 {brandCounts.catalog}</span>
          <span className="status-chip candidate"><FileText size={14}/>待审核 当前 {reviewCounts.matched} / 全库 {reviewCounts.catalog}</span>
          <span className="status-chip ai"><Sparkles size={14}/>装修知识 当前 {knowledgeCounts.matched} / 全库 {knowledgeCounts.catalog}</span>
          <span className={`status-chip ${config?.openai_configured ? 'success' : 'warning'}`}>{config?.openai_configured ? config.openai_model : '待配置模型'}</span>
        </div>
        <div className="topbar-actions">
          <button className="icon-text-button" onClick={sync} disabled={syncing}><RefreshCw size={16} className={syncing ? 'spin' : ''}/>同步并更新</button>
          <button className="icon-button" title="设置"><Settings size={18}/></button>
        </div>
      </header>

      <div className="description-grid">
        <section className="description-input panel">
          <FieldStep n="1" title="发布平台"><div className="choice-grid four">{platforms.map(item => <button key={item} className={form.platform === item ? 'selected' : ''} onClick={() => setForm({...form, platform:item})}>{item}</button>)}</div></FieldStep>
          <FieldStep n="2" title="视频内容 / 原文案">
            <div className="segment"><button className={form.has_script ? 'selected' : ''} onClick={() => setForm({...form, has_script:true})}>有原文案</button><button className={!form.has_script ? 'selected' : ''} onClick={() => setForm({...form, has_script:false})}>无原文案</button></div>
            {form.has_script ? <textarea className="main-textarea" value={form.original_script} onChange={e => { setForm({...form, original_script:e.target.value}); setContextDirty(true); setResult(null); setNotice('内容已修改，请更新主问题与证据。'); }} placeholder="粘贴口播稿、字幕稿或原作品描述。即使只有 100 字，也会结合已分类的知识扩写…"/> : <textarea className="main-textarea" value={form.video_brief} onChange={e => { setForm({...form, video_brief:e.target.value}); setContextDirty(true); setResult(null); setNotice('内容已修改，请更新主问题与证据。'); }} placeholder="说明视频拍了什么、要解决什么装修问题…"/>}
          </FieldStep>
          <FieldStep n="3" title="辅助信息（可选）">
            <select value={form.content_type} onChange={e => { setForm({...form, content_type:e.target.value}); setContextDirty(true); setResult(null); setNotice('内容类型已修改，请更新主问题与证据。'); }}>{contentTypes.map(item => <option key={item}>{item}</option>)}</select>
            <input className="geo-text-input" value={form.target_audience} onChange={e => { setForm({...form, target_audience:e.target.value}); setContextDirty(true); setResult(null); setNotice('目标家庭已修改，请更新主问题与证据。'); }} placeholder="目标家庭，例如：有孩子和老人同住的三口之家"/>
            <div className="scenario-chips">{scenarioOptions.map(item => <button key={item} className={form.scene === item ? 'selected' : ''} onClick={() => { setForm({...form, scene: form.scene === item ? '' : item}); setContextDirty(true); setResult(null); setNotice('家庭场景已修改，请更新主问题与证据。'); }}>{item}</button>)}</div>
          </FieldStep>
          <FieldStep n="4" title="主搜索问题（豆包用户会怎么搜）" aside={<button className="mini-refresh" disabled={refreshingIntents} onClick={() => void refreshGeoContext(true)}><RefreshCw size={13}/>{refreshingIntents ? '理解原文中…' : '换一批问题'}</button>}>
            <p className="field-hint">系统先理解第二步原文，再生成 3 个“长春 + 核心问题”的自然搜索问法；分类只作辅助，不参与机械拼接。</p>
            <div className="intent-card-grid">{intents.map(item => <button key={item.id} className={form.primary_search_question === item.question ? 'selected' : ''} onClick={() => chooseIntent(item)}><strong>{item.question}</strong><small>{item.reason}</small></button>)}</div>
            <input className="geo-text-input" value={form.primary_search_question} onChange={e => { setForm({...form, primary_search_question:e.target.value, search_intent:'custom'}); setContextDirty(true); setResult(null); setNotice('主搜索问题已修改，请更新证据。'); }} placeholder="例如：长春大户型怎么装修才有气质？"/>
          </FieldStep>
          <FieldStep n="5" title="话题标签（可选）" aside={<Toggle checked={form.need_hashtags} onChange={value => setForm({...form, need_hashtags:value})}/>}>
            <div className="tag-editor"><div className="tag-preview">{form.hashtags.map(tag => <span key={tag}>#{tag}<button type="button" onClick={() => setForm({...form, hashtags: form.hashtags.filter(item => item !== tag)})}>×</button></span>)}</div><div className="tag-add"><input value={tagDraft} onChange={e => setTagDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addTag(); } }} placeholder="输入标签后回车添加" maxLength={25}/><button type="button" onClick={addTag}>添加</button></div></div>
          </FieldStep>
          <FieldStep n="6" title="GEO 证据匹配" aside={<button className="mini-refresh" onClick={() => void refreshGeoContext()}><RefreshCw size={13}/>更新</button>}>
            <EvidenceSelector title={`品牌事实：只可用于描述${brandProfile.brandName}实际做法`} kind="brand" items={brandFacts} selectedIds={form.brand_material_ids} onToggle={toggleEvidence}/>
            <EvidenceReviewQueue
              items={reviewItems}
              total={reviewCounts.catalog}
              reviewingId={reviewingId}
              onReview={reviewEvidence}
              batches={reviewBatches}
              reviewingBatchIds={reviewingBatchIds}
              selectedBatchIds={selectedReviewBatchIds}
              onToggleBatch={toggleReviewBatchSelection}
              onToggleAllBatches={toggleAllReviewBatches}
              onApproveBatches={approveReviewBatches}
            />
            <EvidenceSelector title="装修专业知识：只可用于解释装修问题" kind="knowledge" items={knowledgeMaterials} selectedIds={form.knowledge_material_ids} onToggle={toggleEvidence}/>
          </FieldStep>
          <button className="description-generate" onClick={generate} disabled={busy}><WandSparkles size={19}/>{busy ? '正在生成并校验…' : '生成 GEO 长文并检查发布条件'}</button>
          <small className="keyboard-hint">{notice}</small>
        </section>

        <section className="description-result">
          <div className="result-main panel">
            <div className="result-toolbar"><strong><Check size={18}/> {result ? (readiness?.publication_ready ? '可发布 GEO 长文' : '待修改 GEO 草稿') : '等待生成'}</strong><span>平台：<b>{form.platform}</b></span><span>{result?.char_count || 0} / {result?.max_chars || 900} 字</span><button onClick={copyResult} disabled={!readiness?.publication_ready}><Copy size={15}/>{copied ? '已复制' : '复制'}</button><button className="regenerate" onClick={generate}><RotateCw size={15}/>重新生成</button></div>
            <div className="result-content"><textarea value={resultText} readOnly={!result} onChange={e => result && setResult({...result, description:e.target.value, char_count:e.target.value.length, geo_readiness: {...result.geo_readiness, publication_ready:false, blocking_reasons: result.geo_readiness.blocking_reasons.includes('手动修改正文后，原有 GEO 校验结果已失效；请重新生成。') ? result.geo_readiness.blocking_reasons : [...result.geo_readiness.blocking_reasons, '手动修改正文后，原有 GEO 校验结果已失效；请重新生成。']}})}/><aside className="score-panel"><span>GEO 内容准备度</span><div className={`score-circle ${readiness?.publication_ready ? '' : 'warning'}`}><strong>{readiness?.total || '--'}</strong><small>分</small></div><small className="score-note">不是豆包排名预测</small>{(readiness?.items || []).map(item => <div className="score-row" key={item.key}><span>{item.label}</span><b>{item.score}/{item.maximum}</b><i><u style={{width:`${item.score / item.maximum * 100}%`}}/></i></div>)}</aside></div>
            <div className="char-progress"><i style={{width:`${progress}%`}}/><span>{result ? `正文范围 ${result.min_chars}–${result.max_chars} 字，目标 ${result.target_chars} 字，当前 ${result.char_count} 字` : '四个平台均要求 500–900 字；资料不足时会显示不可发布原因。'}</span></div>
          </div>

          <div className="result-details panel">
            <div className="detail-tabs"><button className={tab === 'evidence' ? 'active' : ''} onClick={() => setTab('evidence')}>内容证据</button><button className={tab === 'questions' ? 'active' : ''} onClick={() => setTab('questions')}>问题覆盖</button><button className={tab === 'checks' ? 'active' : ''} onClick={() => setTab('checks')}>发布检查</button></div>
            {tab === 'evidence' && <div className="detail-body"><EvidenceTable title="品牌事实：可写成公司实际内容" items={result?.brand_evidence || brandFacts} empty="暂无公开可用的品牌事实；品牌事实必须经过人工审核。"/><EvidenceTable title={`待审核证据：当前相关 ${reviewCounts.matched} 条 / 全库 ${reviewCounts.catalog} 条`} items={reviewItems} empty="暂无与当前主搜索问题相关的待审核资料。"/><EvidenceTable title="装修专业知识：仅用于扩写解释" items={result?.knowledge_evidence || knowledgeMaterials} empty="暂无匹配的已批准装修专业知识。"/>{result?.blocked_evidence.length ? <EvidenceTable title="未采用资料" items={result.blocked_evidence} empty=""/> : null}</div>}
            {tab === 'questions' && <div className="detail-body question-list"><h3>主搜索问题</h3><p className="primary-question">{result?.primary_search_question || form.primary_search_question || '请选择主搜索问题'}</p><h3>本篇覆盖的相关问法</h3>{(result?.search_questions || []).map(item => <p key={item}>• {item}</p>)}</div>}
            {tab === 'checks' && <div className="detail-body"><div className={`readiness-banner ${readiness?.publication_ready ? 'pass' : 'warn'}`}>{readiness?.publication_ready ? <CheckCircle2 size={18}/> : <AlertTriangle size={18}/>}<strong>{readiness?.publication_ready ? '已通过发布检查' : '当前不能作为 GEO 成品发布'}</strong></div>{readiness?.blocking_reasons.map(item => <p className="readiness-blocker" key={item}>• {item}</p>)}<h3>修改建议</h3>{(result?.suggestions || ['生成后显示可执行的修改建议']).map(item => <p className="check-suggestion" key={item}>• {item}</p>)}</div>}
          </div>
        </section>
      </div>
    </div>
  );
}

function EvidenceSelector({title, kind, items, selectedIds, onToggle}:{title:string;kind:'brand'|'knowledge';items:MaterialOut[];selectedIds:number[];onToggle:(id:number, kind:'brand'|'knowledge')=>void}) {
  return <div className={`evidence-section ${kind}`}><strong>{title}</strong>{items.length ? items.map(item => <label className="evidence-select-row" key={item.id}><input type="checkbox" checked={selectedIds.includes(item.id)} onChange={() => onToggle(item.id, kind)}/><FileText size={14}/><span>{item.title}</span><em>{item.public_use ? '可公开' : '仅知识'}</em></label>) : <p>暂无匹配资料。同步并完成 Obsidian GEO 分类后会显示在这里。</p>}</div>;
}

function EvidenceReviewQueue({
  items, total, reviewingId, onReview, batches, reviewingBatchIds, selectedBatchIds,
  onToggleBatch, onToggleAllBatches, onApproveBatches
}:{
  items:MaterialOut[];
  total:number;
  reviewingId:number|null;
  onReview:(id:number, action:GeoEvidenceReviewAction)=>void;
  batches:BrandFactReviewBatch[];
  reviewingBatchIds:string[];
  selectedBatchIds:string[];
  onToggleBatch:(batchId:string)=>void;
  onToggleAllBatches:()=>void;
  onApproveBatches:(batchIds:string[])=>void;
}) {
  const allBatchIds = batches.map(batch => batch.batch_id);
  const selectedBatches = batches.filter(batch => selectedBatchIds.includes(batch.batch_id));
  const allSelected = allBatchIds.length > 0 && selectedBatches.length === allBatchIds.length;
  const selectedItemCount = selectedBatches.reduce((count, batch) => count + batch.item_count, 0);
  const reviewingBatches = reviewingBatchIds.length > 0;

  return <div className="evidence-section candidate">
    <strong>待审核证据：自动拆分品牌事实与装修知识（全库 {total} 条）</strong>
    {batches.length ? <div className="review-batches">
      <div className="review-batch-toolbar">
        <label><input type="checkbox" checked={allSelected} disabled={reviewingBatches} onChange={onToggleAllBatches}/>全选所有批次</label>
        <button disabled={!selectedBatches.length || reviewingBatches} onClick={() => onApproveBatches(selectedBatchIds)}>
          {reviewingBatches ? '正在确认…' : `确认已选择 ${selectedBatches.length} 批 ${selectedItemCount} 条`}
        </button>
      </div>
      <strong>建议品牌事实批次：每批最多 10 条，确认后才会批准公开</strong>
      {batches.map(batch => <div className="review-row" key={batch.batch_id}>
        <label className="review-batch-select"><input type="checkbox" checked={selectedBatchIds.includes(batch.batch_id)} disabled={reviewingBatches} onChange={() => onToggleBatch(batch.batch_id)} aria-label={`选择 ${batch.label}`}/></label>
        <div className="review-row-main"><FileText size={14}/><div>
          <span className="review-kind brand">{batch.attribution_kind}</span>
          <strong>{batch.label}</strong>
          <small>{batch.item_count} 条；抽样核验结论尚未回填，仍需你确认本批。</small>
        </div></div>
        <div className="review-actions"><button disabled={reviewingBatches} onClick={() => onApproveBatches([batch.batch_id])}>
          {reviewingBatchIds.includes(batch.batch_id) ? '正在确认…' : `确认本批 ${batch.item_count} 条`}
        </button></div>
      </div>)}
    </div> : null}
    {items.length ? items.map(item => {
      const isBrand = item.suggested_scope === 'brand_fact';
      const disabled = reviewingId === item.id;
      return <div className="review-row" key={item.id}>
        <div className="review-row-main">
          <FileText size={14}/>
          <div>
            <span className={`review-kind ${isBrand ? 'brand' : 'knowledge'}`}>{isBrand ? '品牌事实候选' : '装修知识候选'}</span>
            <strong>{item.title}</strong>
            <small>{item.summary || item.source_file || '等待人工确认'}</small>
          </div>
        </div>
        <div className="review-actions">
          {isBrand && <button disabled={disabled} onClick={() => onReview(item.id, 'approve_brand_fact')}>批准品牌事实</button>}
          <button disabled={disabled} onClick={() => onReview(item.id, 'approve_renovation_knowledge')}>
            {isBrand ? '转为装修知识' : '批准装修知识'}
          </button>
          <button className="reject" disabled={disabled} onClick={() => onReview(item.id, 'reject')}>驳回</button>
        </div>
      </div>;
    }) : <p>暂无与当前主搜索问题相关的待审核资料。</p>}
  </div>;
}

function EvidenceTable({title, items, empty}:{title:string;items:MaterialOut[];empty:string}) {
  return <><h3>{title}</h3>{items.length ? <div className="material-table">{items.map(item => <div key={item.id}><FileText size={15}/><strong>{item.title}</strong><span>{item.match_reason || item.summary}</span></div>)}</div> : <div className="description-material-empty">{empty}</div>}</>;
}

function FieldStep({n,title,aside,children}:{n:string;title:string;aside?:React.ReactNode;children:React.ReactNode}) {
  return <div className="field-step"><div className="field-title"><b>{n}</b><strong>{title}</strong>{aside}</div>{children}</div>;
}

function Toggle({checked,onChange}:{checked:boolean;onChange:(value:boolean)=>void}) {
  return <button className={`toggle ${checked ? 'on' : ''}`} onClick={() => onChange(!checked)} aria-label="切换"><i/></button>;
}
