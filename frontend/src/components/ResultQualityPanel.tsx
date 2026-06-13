import {
  AlertTriangle,
  BrainCircuit,
  CheckCircle,
  Copy,
  Database,
  PlugZap,
  RefreshCw,
  Save,
  Scissors,
  ShieldCheck,
  WifiOff
} from 'lucide-react';
import type { AiConnectionStatus, GeneratedCopy, GenerationMode, RiskLevel } from '../types';

interface ResultQualityPanelProps {
  result: GeneratedCopy;
  targetWordCount: number;
  isChecking: boolean;
  isSaving: boolean;
  onCheck: () => void;
  onSave: () => void;
}

function riskClass(level: RiskLevel) {
  return level === '高' ? 'high' : level === '中' ? 'medium' : 'low';
}

function countVisibleChars(text: string) {
  return text.replace(/\s+/g, '').length;
}

function getGenerationMode(result: GeneratedCopy): GenerationMode {
  if (result.generation_mode) {
    return result.generation_mode;
  }
  if (result.model === 'local-fallback') {
    return 'local-only';
  }
  return result.materials.length ? 'local-plus-model' : 'model-only';
}

function getAiConnectionStatus(result: GeneratedCopy): AiConnectionStatus {
  if (result.ai_connection_status) {
    return result.ai_connection_status;
  }
  return result.model === 'local-fallback' ? 'api-error' : 'connected';
}

function getSourceSummary(result: GeneratedCopy) {
  const mode = getGenerationMode(result);
  const status = getAiConnectionStatus(result);
  const materialCount = result.material_count ?? result.materials.length;
  const modelName = result.model || '未知模型';

  if (mode === 'local-plus-model') {
    return {
      className: 'hybrid',
      icon: <PlugZap size={18} />,
      title: '本地知识库 + 大模型生成',
      statusText: `AI 已连接：${modelName}`,
      detail: result.generation_note || `本次调用了大模型，并引用 ${materialCount} 条本地知识库素材。`
    };
  }

  if (mode === 'model-only') {
    return {
      className: 'model',
      icon: <BrainCircuit size={18} />,
      title: '大模型生成',
      statusText: `AI 已连接：${modelName}`,
      detail: result.generation_note || '本次调用了大模型，但没有引用本地知识库素材。'
    };
  }

  return {
    className: status === 'not-configured' ? 'local missing' : 'local',
    icon: status === 'not-configured' ? <WifiOff size={18} /> : <Database size={18} />,
    title: '本地知识库兜底生成',
    statusText: status === 'not-configured' ? 'AI 未配置' : 'AI 接口异常',
    detail:
      result.generation_note ||
      (status === 'not-configured'
        ? `未连接大模型，本次只使用本地逻辑${materialCount ? `和 ${materialCount} 条素材` : ''}生成。`
        : `大模型连接失败，本次改用本地逻辑${materialCount ? `和 ${materialCount} 条素材` : ''}生成。`)
  };
}

export function ResultQualityPanel({
  result,
  targetWordCount,
  isChecking,
  isSaving,
  onCheck,
  onSave
}: ResultQualityPanelProps) {
  async function copyToClipboard() {
    await navigator.clipboard.writeText(result.body);
  }

  const visibleChars = countVisibleChars(result.body);
  const sourceSummary = getSourceSummary(result);
  const materialCount = result.material_count ?? result.materials.length;

  return (
    <section className="panel result-panel">
      <div className="panel-heading">
        <div>
          <span className="section-kicker">结果与质检</span>
          <h2>可发布版本</h2>
        </div>
        <span className={`risk-pill ${riskClass(result.quality.risk_level)}`}>
          <ShieldCheck size={15} />
          {result.quality.risk_level}风险
        </span>
      </div>

      <div className={`generation-source-card ${sourceSummary.className}`}>
        <div className="generation-source-icon">{sourceSummary.icon}</div>
        <div>
          <strong>{sourceSummary.title}</strong>
          <p>{sourceSummary.detail}</p>
        </div>
        <div className="generation-source-facts">
          <span>{sourceSummary.statusText}</span>
          <span>素材 {materialCount} 条</span>
        </div>
      </div>

      <div className="title-candidates">
        {result.titles.slice(0, 3).map((title, index) => (
          <div key={`${title}-${index}`} className={index === 0 ? 'primary-title' : ''}>
            <span>{index + 1}</span>
            {title}
          </div>
        ))}
      </div>

      <article className="copy-preview">
        <div className="copy-meta">
          <span>{result.platform}</span>
          <span>{sourceSummary.title}</span>
          <span>{visibleChars} / {targetWordCount} 字</span>
        </div>
        <pre>{result.body}</pre>
      </article>

      <div className="quality-box">
        <div className="score-ring">
          <strong>{result.quality.score}</strong>
          <span>质检分</span>
        </div>
        <div className="check-list">
          {result.quality.checked_items.map((item) => (
            <span key={item}>
              <CheckCircle size={14} />
              {item}
            </span>
          ))}
        </div>
      </div>

      {result.quality.issues.length ? (
        <div className="issue-list">
          {result.quality.issues.slice(0, 3).map((issue) => (
            <div key={`${issue.label}-${issue.evidence}`}>
              <AlertTriangle size={15} />
              <p>
                <strong>{issue.label}</strong>
                {issue.suggestion}
              </p>
            </div>
          ))}
        </div>
      ) : (
        <div className="clean-state">
          <ShieldCheck size={16} />
          未发现明显敏感信息，发布前仍建议人工复核事实。
        </div>
      )}

      <div className="result-actions">
        <button onClick={copyToClipboard}>
          <Copy size={16} />
          复制
        </button>
        <button onClick={onCheck} disabled={isChecking}>
          <RefreshCw size={16} className={isChecking ? 'spin' : ''} />
          复检
        </button>
        <button disabled>
          <Scissors size={16} />
          缩短
        </button>
        <button className="save-action" onClick={onSave} disabled={isSaving}>
          <Save size={16} />
          保存
        </button>
      </div>
    </section>
  );
}
