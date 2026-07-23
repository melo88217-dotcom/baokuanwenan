import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle, Check, CheckCircle2, Copy, Database, FileText, Lightbulb,
  RefreshCw, RotateCw, Settings, ShieldCheck, Sparkles, WandSparkles
} from 'lucide-react';
import { apiClient } from '../api/client';
import type {
  ConfigStatus, DescriptionGenerateRequest, DescriptionIntentSuggestion,
  DescriptionPlatform, GeneratedDescription, MaterialOut
} from '../types';

const platforms: DescriptionPlatform[] = ['抖音', '小红书', '视频号', '快手'];
const contentTypes = ['装修避坑', '真实工地', '案例展示', '设计师人设', '公司信任', '旧房翻新', '别墅大宅', '全屋定制', '施工管理', '长期售后', '装修报价', '客户故事', '其他'];
const scenarioOptions = ['旧房翻新', '有孩子', '老人同住', '养宠物', '采暖期', '婚房设计', '收纳不足'];

const initialForm: DescriptionGenerateRequest = {
  platform: '抖音', has_script: true, original_title: '',
  original_script: '这条视频想讲装修设计不是先问客户喜欢什么风格，而是先了解常住人口、孩子年龄、是否和老人同住、是否养宠物，再规划未来几年住得舒服、用得顺手的空间。',
  original_description: '', video_brief: '', content_type: '装修设计',
  primary_search_question: '', search_intent: '', target_audience: '', scene: '',
  need_hashtags: true, hashtags: ['长春装修', '长春装修设计', '长春润美居装饰'],
  brand_material_ids: [], knowledge_material_ids: [], material_ids: []
};

export function DescriptionWorkspace() {
  const [config, setConfig] = useState<ConfigStatus | null>(null);
  const [brandFacts, setBrandFacts] = useState<MaterialOut[]>([]);
  const [knowledgeMaterials, setKnowledgeMaterials] = useState<MaterialOut[]>([]);
  const [intents, setIntents] = useState<DescriptionIntentSuggestion[]>([]);
  const [form, setForm] = useState(initialForm);
  const [result, setResult] = useState<GeneratedDescription | null>(null);
  const [tab, setTab] = useState<'evidence' | 'questions' | 'checks'>('evidence');
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [contextDirty, setContextDirty] = useState(false);
  const [notice, setNotice] = useState('先更新主搜索问题和两类证据，再生成 GEO 长文。');
  const [copied, setCopied] = useState(false);
  const [tagDraft, setTagDraft] = useState('');

  const sourceText = useMemo(() => form.has_script
    ? `${form.original_title}\n${form.original_script}\n${form.original_description}`.trim()
    : form.video_brief.trim(), [form]);

  useEffect(() => { void bootstrap(); }, []);

  async function bootstrap() {
    try {
      const nextConfig = await apiClient.getConfigStatus();
      setConfig(nextConfig);
      await refreshGeoContext();
    } catch { setNotice('后端未连接，启动后端后即可更新 GEO 问题和证据。'); }
  }

  async function refreshGeoContext() {
    const query = `${form.content_type} ${form.target_audience} ${form.scene} ${sourceText.slice(0, 220)}`.trim();
    const [nextIntents, brandSearch, knowledgeSearch] = await Promise.all([
      apiClient.suggestDescriptionIntents({ source_text: sourceText, content_type: form.content_type, target_audience: form.target_audience, scene: form.scene }),
      apiClient.searchDescriptionMaterials({ q: query, scope: 'brand_fact', limit: 5 }),
      apiClient.searchDescriptionMaterials({ q: query, scope: 'renovation_knowledge', limit: 5 })
    ]);
    setIntents(nextIntents);
    setBrandFacts(brandSearch.items);
    setKnowledgeMaterials(knowledgeSearch.items);
    setForm(current => ({
      ...current,
      primary_search_question: current.primary_search_question || nextIntents[0]?.question || '',
      search_intent: current.search_intent || nextIntents[0]?.intent || '',
      brand_material_ids: brandSearch.items.map(item => item.id),
      knowledge_material_ids: knowledgeSearch.items.map(item => item.id),
      material_ids: []
    }));
    setContextDirty(false);
    setNotice(`已更新 ${nextIntents.length} 个非品牌搜索问题、${brandSearch.items.length} 条品牌事实和 ${knowledgeSearch.items.length} 条装修知识。`);
  }

  async function sync() {
    setSyncing(true);
    try {
      await apiClient.syncMaterials();
      await refreshGeoContext();
    } catch (error) { setNotice(error instanceof Error ? error.message : '同步失败'); }
    finally { setSyncing(false); }
  }

  function chooseIntent(intent: DescriptionIntentSuggestion) {
    setForm(current => ({ ...current, primary_search_question: intent.question, search_intent: intent.intent }));
    setResult(null);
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
        <div><h1>长春润美居装饰｜豆包 GEO 作品描述生成器</h1><p>围绕非品牌搜索问题，生成有证据的 500–900 字本地装修 GEO 长文</p></div>
        <div className="description-status">
          <span className="status-chip hot"><Database size={14}/>品牌事实 {brandFacts.length} 条</span>
          <span className="status-chip ai"><Sparkles size={14}/>装修知识 {knowledgeMaterials.length} 条</span>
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
          <FieldStep n="3" title="内容类型与家庭场景">
            <select value={form.content_type} onChange={e => { setForm({...form, content_type:e.target.value}); setContextDirty(true); setResult(null); setNotice('内容类型已修改，请更新主问题与证据。'); }}>{contentTypes.map(item => <option key={item}>{item}</option>)}</select>
            <input className="geo-text-input" value={form.target_audience} onChange={e => { setForm({...form, target_audience:e.target.value}); setContextDirty(true); setResult(null); setNotice('目标家庭已修改，请更新主问题与证据。'); }} placeholder="目标家庭，例如：有孩子和老人同住的三口之家"/>
            <div className="scenario-chips">{scenarioOptions.map(item => <button key={item} className={form.scene === item ? 'selected' : ''} onClick={() => { setForm({...form, scene: form.scene === item ? '' : item}); setContextDirty(true); setResult(null); setNotice('家庭场景已修改，请更新主问题与证据。'); }}>{item}</button>)}</div>
          </FieldStep>
          <FieldStep n="4" title="主搜索问题" aside={<button className="mini-refresh" onClick={() => void refreshGeoContext()}><Lightbulb size={13}/>更新推荐</button>}>
            <p className="field-hint">只选一个不带品牌名的问题，文章开头必须直接回答它。</p>
            <div className="intent-card-grid">{intents.map(item => <button key={item.id} className={form.primary_search_question === item.question ? 'selected' : ''} onClick={() => chooseIntent(item)}><strong>{item.question}</strong><small>{item.reason}</small></button>)}</div>
            <input className="geo-text-input" value={form.primary_search_question} onChange={e => { setForm({...form, primary_search_question:e.target.value, search_intent:'custom'}); setResult(null); }} placeholder="也可以自行填写一个主搜索问题"/>
          </FieldStep>
          <FieldStep n="5" title="话题标签（可选）" aside={<Toggle checked={form.need_hashtags} onChange={value => setForm({...form, need_hashtags:value})}/>}>
            <div className="tag-editor"><div className="tag-preview">{form.hashtags.map(tag => <span key={tag}>#{tag}<button type="button" onClick={() => setForm({...form, hashtags: form.hashtags.filter(item => item !== tag)})}>×</button></span>)}</div><div className="tag-add"><input value={tagDraft} onChange={e => setTagDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addTag(); } }} placeholder="输入标签后回车添加" maxLength={25}/><button type="button" onClick={addTag}>添加</button></div></div>
          </FieldStep>
          <FieldStep n="6" title="GEO 证据匹配" aside={<button className="mini-refresh" onClick={() => void refreshGeoContext()}><RefreshCw size={13}/>更新</button>}>
            <EvidenceSelector title="品牌事实：只可用于描述润美居实际做法" kind="brand" items={brandFacts} selectedIds={form.brand_material_ids} onToggle={toggleEvidence}/>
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
            {tab === 'evidence' && <div className="detail-body"><EvidenceTable title="品牌事实：可写成公司实际内容" items={result?.brand_evidence || brandFacts} empty="暂无公开可用的品牌事实。整理 Obsidian 后标记 geo_scope: brand_fact 和 public_use: true。"/><EvidenceTable title="装修专业知识：仅用于扩写解释" items={result?.knowledge_evidence || knowledgeMaterials} empty="暂无已分类的装修专业知识。"/>{result?.blocked_evidence.length ? <EvidenceTable title="未采用资料" items={result.blocked_evidence} empty=""/> : null}</div>}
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

function EvidenceTable({title, items, empty}:{title:string;items:MaterialOut[];empty:string}) {
  return <><h3>{title}</h3>{items.length ? <div className="material-table">{items.map(item => <div key={item.id}><FileText size={15}/><strong>{item.title}</strong><span>{item.match_reason || item.summary}</span></div>)}</div> : <div className="description-material-empty">{empty}</div>}</>;
}

function FieldStep({n,title,aside,children}:{n:string;title:string;aside?:React.ReactNode;children:React.ReactNode}) {
  return <div className="field-step"><div className="field-title"><b>{n}</b><strong>{title}</strong>{aside}</div>{children}</div>;
}

function Toggle({checked,onChange}:{checked:boolean;onChange:(value:boolean)=>void}) {
  return <button className={`toggle ${checked ? 'on' : ''}`} onClick={() => onChange(!checked)} aria-label="切换"><i/></button>;
}
