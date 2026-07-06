import { useEffect, useMemo, useState } from 'react';
import {
  Check, Clipboard, Copy, Database, FileText, RefreshCw, RotateCw, Settings,
  Sparkles, WandSparkles
} from 'lucide-react';
import { apiClient } from '../api/client';
import type {
  ConfigStatus, DescriptionGenerateRequest, DescriptionPlatform, GeneratedDescription, MaterialOut
} from '../types';

const platforms: DescriptionPlatform[] = ['抖音', '小红书', '视频号', '快手'];
const contentTypes = ['装修避坑', '真实工地', '案例展示', '设计师人设', '公司信任', '旧房翻新', '别墅大宅', '全屋定制', '施工管理', '长期售后', '装修报价', '客户故事', '其他'];

const initialForm: DescriptionGenerateRequest = {
  platform: '抖音', has_script: true, original_title: '',
  original_script: '这条视频记录的是长春旧房翻新现场，重点看看拆改之后空间布局怎么重新规划，以及施工过程中需要提前注意的细节。',
  original_description: '', video_brief: '', content_type: '旧房翻新', need_hashtags: true, material_ids: []
};

export function DescriptionWorkspace() {
  const [config, setConfig] = useState<ConfigStatus | null>(null);
  const [materials, setMaterials] = useState<MaterialOut[]>([]);
  const [form, setForm] = useState(initialForm);
  const [result, setResult] = useState<GeneratedDescription | null>(null);
  const [tab, setTab] = useState<'evidence' | 'questions' | 'suggestions'>('evidence');
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [notice, setNotice] = useState('已复用当前项目的知识库和 AI 配置');
  const [copied, setCopied] = useState(false);

  useEffect(() => { void bootstrap(); }, []);

  async function bootstrap() {
    try {
      const [nextConfig, search] = await Promise.all([
        apiClient.getConfigStatus(), apiClient.searchDescriptionMaterials({ q: form.content_type, limit: 3 })
      ]);
      setConfig(nextConfig);
      setMaterials(search.items);
      setForm(current => ({ ...current, material_ids: search.items.map(item => item.id) }));
    } catch { setNotice('后端未连接，启动后端后即可同步素材并调用模型'); }
  }

  async function sync() {
    setSyncing(true);
    try {
      const summary = form.has_script ? form.original_script : form.video_brief;
      await apiClient.syncMaterials();
      const search = await apiClient.searchDescriptionMaterials({ q: `${form.content_type} ${summary.slice(0, 120)} 长春 润美居 装修`, limit: 3 });
      setMaterials(search.items);
      setForm(current => ({ ...current, material_ids: search.items.map(item => item.id) }));
      setNotice(`已同步并匹配 ${search.items.length} 条相关素材`);
    } catch (error) { setNotice(error instanceof Error ? error.message : '同步失败'); }
    finally { setSyncing(false); }
  }

  async function generate() {
    const hasContent = form.has_script
      ? Boolean(form.original_script.trim() || form.original_description.trim())
      : Boolean(form.video_brief.trim());
    if (!hasContent) { setNotice('请先填写原始文案或视频内容简述'); return; }
    setBusy(true);
    try {
      const generated = await apiClient.generateDescription(form);
      setResult(generated); setNotice(`生成完成，AI 识别友好度 ${generated.ai_visibility_score} 分`);
    } catch (error) { setNotice(error instanceof Error ? error.message : '生成失败'); }
    finally { setBusy(false); }
  }

  async function copyResult() {
    if (!result) return;
    await navigator.clipboard.writeText(result.description);
    setCopied(true); setTimeout(() => setCopied(false), 1400);
  }

  const shownMaterials = result?.materials.length ? result.materials : materials;
  const progress = result ? Math.min(100, (result.char_count / result.max_chars) * 100) : 0;
  const resultText = result?.description || '生成后，适合所选平台发布的作品描述会显示在这里。';

  return (
    <div className="description-page">
      <header className="description-topbar">
        <div><h1>长春润美居装饰短视频作品描述生成器</h1><p>生成符合平台识别偏好的作品描述，提升推荐与曝光</p></div>
        <div className="description-status">
          <span className="status-chip hot"><Database size={14}/>润美居素材 {materials.length} 条</span>
          <span className="status-chip ai"><Sparkles size={14}/>{config?.openai_model || 'gpt-5.5'}</span>
          <span className={`status-chip ${config?.openai_configured ? 'success' : 'warning'}`}>{config?.openai_configured ? '后端在线' : '待配置'}</span>
        </div>
        <div className="topbar-actions">
          <button className="icon-text-button" onClick={sync} disabled={syncing}><RefreshCw size={16} className={syncing ? 'spin' : ''}/>同步</button>
          <button className="icon-button" title="设置"><Settings size={18}/></button>
        </div>
      </header>

      <div className="description-grid">
        <section className="description-input panel">
          <FieldStep n="1" title="发布平台">
            <div className="choice-grid four">{platforms.map(item => <button key={item} className={form.platform === item ? 'selected' : ''} onClick={() => setForm({...form, platform:item})}>{item}</button>)}</div>
          </FieldStep>
          <FieldStep n="2" title="原文案">
            <div className="segment"><button className={form.has_script ? 'selected' : ''} onClick={() => setForm({...form, has_script:true})}>有原文案</button><button className={!form.has_script ? 'selected' : ''} onClick={() => setForm({...form, has_script:false})}>无原文案</button></div>
            {form.has_script ? <textarea className="main-textarea" value={form.original_script} onChange={e => setForm({...form, original_script:e.target.value})} placeholder="粘贴口播稿、字幕稿或原作品描述…"/> : <textarea className="main-textarea" value={form.video_brief} onChange={e => setForm({...form, video_brief:e.target.value})} placeholder="简单说明视频拍了什么、想表达什么…"/>}
          </FieldStep>
          <FieldStep n="3" title="内容类型">
            <select value={form.content_type} onChange={e => setForm({...form, content_type:e.target.value})}>{contentTypes.map(item => <option key={item}>{item}</option>)}</select>
          </FieldStep>
          <FieldStep n="4" title="话题标签（可选）" aside={<Toggle checked={form.need_hashtags} onChange={value => setForm({...form, need_hashtags:value})}/>}>
            <div className="tag-preview"><span>#长春装修</span><span>#{form.content_type}</span><span>#装修设计</span></div>
          </FieldStep>
          <FieldStep n="5" title="自动匹配润美居专属素材" aside={<Toggle checked={true} onChange={() => void sync()}/>}>
            <p className="field-hint">仅检索现有 Obsidian 中明确提到“润美居”的文件，已匹配 {materials.length} 条</p>
            {materials.length > 0 ? <div className="compact-materials">{materials.map((item, index) => <div key={item.id}><FileText size={15}/><span>{index + 1}. {item.title}</span><em>{Math.min(100, item.match_score || 0)}%</em></div>)}</div> : <div className="description-material-empty">没有找到合格的润美居素材，本次将只根据输入内容稳妥生成。</div>}
          </FieldStep>
          <button className="description-generate" onClick={generate} disabled={busy}><WandSparkles size={19}/>{busy ? '正在生成…' : '生成作品描述'}</button>
          <small className="keyboard-hint">{notice}</small>
        </section>

        <section className="description-result">
          <div className="result-main panel">
            <div className="result-toolbar"><strong><Check size={18}/> {result ? '生成完成' : '等待生成'}</strong><span>平台：<b>{form.platform}</b></span><span>{result?.char_count || 0} / {result?.max_chars || 300} 字</span><button onClick={copyResult}><Copy size={15}/>{copied ? '已复制' : '复制'}</button><button className="regenerate" onClick={generate}><RotateCw size={15}/>重新生成</button></div>
            <div className="result-content">
              <textarea value={resultText} readOnly={!result} onChange={e => result && setResult({...result, description:e.target.value, char_count:e.target.value.length})}/>
              <aside className="score-panel">
                <span>AI 识别友好度</span><div className="score-circle"><strong>{result?.ai_visibility_score || '--'}</strong><small>分</small></div>
                {(result?.score_details || []).map(item => <div className="score-row" key={item.label}><span>{item.label}</span><b>{item.score}</b><i><u style={{width:`${item.score}%`}}/></i></div>)}
              </aside>
            </div>
            <div className="char-progress"><i style={{width:`${progress}%`}}/><span>{result ? `安全范围 ${result.min_chars}–${result.max_chars} 字，当前 ${result.char_count} 字` : '生成后自动检查平台字数限制'}</span></div>
          </div>

          <div className="result-details panel">
            <div className="detail-tabs"><button className={tab === 'evidence' ? 'active' : ''} onClick={() => setTab('evidence')}>匹配依据</button><button className={tab === 'questions' ? 'active' : ''} onClick={() => setTab('questions')}>豆包搜索问题</button><button className={tab === 'suggestions' ? 'active' : ''} onClick={() => setTab('suggestions')}>修改建议</button></div>
            {tab === 'evidence' && <div className="detail-body"><h3>识别主题</h3><div className="soft-tags"><span>{result?.theme || form.content_type}</span></div><h3>匹配业务标签</h3><div className="soft-tags blue">{(result?.business_tags || ['长春装修','装修设计',form.content_type]).map(tag => <span key={tag}>#{tag}</span>)}</div><h3>引用的润美居 Obsidian 文件</h3>{shownMaterials.length ? <div className="material-table">{shownMaterials.map(item => <div key={item.id}><FileText size={15}/><strong>{item.title}</strong><span>{item.match_reason || '与视频主题及业务关键词相关'}</span></div>)}</div> : <div className="description-material-empty">本次没有引用本地素材，未使用其他知识库兜底。</div>}</div>}
            {tab === 'questions' && <div className="detail-body question-list">{(result?.search_questions || ['生成后显示适合豆包检索的问题']).map(item => <p key={item}>• {item}</p>)}</div>}
            {tab === 'suggestions' && <div className="detail-body question-list">{(result?.suggestions || ['生成后显示可执行的修改建议']).map(item => <p key={item}>• {item}</p>)}</div>}
          </div>
        </section>
      </div>
    </div>
  );
}

function FieldStep({n,title,aside,children}:{n:string;title:string;aside?:React.ReactNode;children:React.ReactNode}) {
  return <div className="field-step"><div className="field-title"><b>{n}</b><strong>{title}</strong>{aside}</div>{children}</div>;
}

function Toggle({checked,onChange}:{checked:boolean;onChange:(value:boolean)=>void}) {
  return <button className={`toggle ${checked ? 'on' : ''}`} onClick={() => onChange(!checked)} aria-label="切换"><i/></button>;
}
