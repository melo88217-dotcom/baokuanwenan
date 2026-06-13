import { Loader2, Sparkles, Zap } from 'lucide-react';
import type { ComposerState, Platform, TopicSuggestion } from '../types';
import { TopicSuggestions } from './TopicSuggestions';

const platforms: Platform[] = ['通用', '抖音', '小红书', '视频号', '快手', '公众号', '今日头条'];
const wordPresets = [300, 450, 800, 1200];
const tonePresets = ['专业', '犀利', '种草', '高转化'];

interface TaskComposerProps {
  composer: ComposerState;
  topics: TopicSuggestion[];
  selectedMaterialCount: number;
  autoSelectLimit: number;
  isSuggesting: boolean;
  isGenerating: boolean;
  onChange: (state: ComposerState) => void;
  onTopicChange: (topic: string) => void;
  onSuggest: () => void;
  onApplyTopic: (topic: TopicSuggestion) => void;
  onGenerate: () => void;
}

export function TaskComposer({
  composer,
  topics,
  selectedMaterialCount,
  autoSelectLimit,
  isSuggesting,
  isGenerating,
  onChange,
  onTopicChange,
  onSuggest,
  onApplyTopic,
  onGenerate
}: TaskComposerProps) {
  const forbiddenEmpty = !composer.forbiddenWords.trim();
  const materialCountLabel = selectedMaterialCount
    ? `手动引用 ${selectedMaterialCount} 条素材`
    : `自动引用相关素材，最多 ${autoSelectLimit} 条`;

  function update(patch: Partial<ComposerState>) {
    onChange({ ...composer, ...patch });
  }

  return (
    <section className="panel composer-panel">
      <div className="panel-heading">
        <div>
          <span className="section-kicker">生成任务</span>
          <h2>三步生成可发布文案</h2>
        </div>
        <span className={`material-count ${selectedMaterialCount ? '' : 'auto'}`}>{materialCountLabel}</span>
      </div>

      <div className="step-block">
        <div className="step-title">
          <span>1</span>
          平台
        </div>
        <div className="platform-grid">
          {platforms.map((platform) => (
            <button
              key={platform}
              className={composer.platform === platform ? 'selected' : ''}
              onClick={() => update({ platform })}
            >
              {platform}
            </button>
          ))}
        </div>
      </div>

      <div className="step-block">
        <div className="step-title">
          <span>2</span>
          选题
        </div>
        <div className="topic-input-row">
          <input
            value={composer.topic}
            placeholder="输入任意选题或让 AI 推荐"
            onChange={(event) => onTopicChange(event.target.value)}
          />
          <button className="secondary-action" onClick={onSuggest} disabled={isSuggesting}>
            {isSuggesting ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />}
            AI 推荐选题
          </button>
        </div>
        <TopicSuggestions topics={topics} onApplyTopic={onApplyTopic} />
      </div>

      <div className="step-block expression-block">
        <div className="step-title">
          <span>3</span>
          表达
        </div>
        <div className="form-grid">
          <label>
            字数要求
            <div className="preset-row">
              {wordPresets.map((count) => (
                <button
                  key={count}
                  className={composer.wordCount === count ? 'selected' : ''}
                  onClick={() => update({ wordCount: count })}
                >
                  {count}
                </button>
              ))}
              <input
                type="number"
                min={50}
                max={3000}
                value={composer.wordCount}
                onChange={(event) => update({ wordCount: Number(event.target.value) })}
              />
            </div>
          </label>

          <label>
            账号人设
            <input value={composer.persona} onChange={(event) => update({ persona: event.target.value })} />
          </label>

          <label className="wide">
            语言风格
            <div className="tone-row">
              {tonePresets.map((tone) => (
                <button
                  key={tone}
                  className={composer.tone.includes(tone) ? 'selected' : ''}
                  onClick={() => update({ tone: tone })}
                >
                  {tone}
                </button>
              ))}
            </div>
            <input value={composer.tone} onChange={(event) => update({ tone: event.target.value })} />
          </label>

          <label className={`wide ${forbiddenEmpty ? 'warning-field' : ''}`}>
            禁用词
            <textarea
              rows={2}
              value={composer.forbiddenWords}
              placeholder="例如：百分百、必爆、保证转化"
              onChange={(event) => update({ forbiddenWords: event.target.value })}
            />
            {forbiddenEmpty ? <small>建议填写平台和品牌禁用词，发布前质检会一起检查。</small> : null}
          </label>
        </div>
      </div>

      <button className="generate-button" onClick={onGenerate} disabled={isGenerating}>
        {isGenerating ? <Loader2 size={20} className="spin" /> : <Zap size={20} />}
        生成爆款文案
      </button>
    </section>
  );
}
