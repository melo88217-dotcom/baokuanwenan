import { CheckCircle, Dices, FileText, Loader2, Shuffle, Sparkles, Video } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { FrameworkExtractResult, FrameworkMode, MaterialOut, VideoReferenceOut } from '../types';

const frameworkModes: Array<{
  value: FrameworkMode;
  label: string;
  description: string;
}> = [
  { value: 'auto', label: 'AI 匹配', description: '根据选题自动挑最相关框架' },
  { value: 'manual', label: '自选框架', description: '手动指定一个已收录框架' },
  { value: 'random', label: '随机灵感', description: '从框架库里随机抽一个' },
  { value: 'none', label: '不用框架', description: '只按素材和表达设置生成' }
];

interface FrameworkExtractorProps {
  result: FrameworkExtractResult | null;
  frameworks: MaterialOut[];
  selectedFrameworkId: number | null;
  videos: VideoReferenceOut[];
  mode: FrameworkMode;
  selectedMaterialCount: number;
  autoSelectLimit: number;
  isExtracting: boolean;
  isAnalyzingVideo: boolean;
  onModeChange: (mode: FrameworkMode) => void;
  onFrameworkChange: (id: number | null) => void;
  onExtract: () => void;
  onAnalyzeVideo: (videoPath: string) => void;
}

export function FrameworkExtractor({
  result,
  frameworks,
  selectedFrameworkId,
  videos,
  mode,
  selectedMaterialCount,
  autoSelectLimit,
  isExtracting,
  isAnalyzingVideo,
  onModeChange,
  onFrameworkChange,
  onExtract,
  onAnalyzeVideo
}: FrameworkExtractorProps) {
  const [selectedVideoPath, setSelectedVideoPath] = useState('');
  const materialLabel = selectedMaterialCount
    ? `基于已选 ${selectedMaterialCount} 条素材拆解`
    : `优先从爆款文案参考中匹配，最多 ${autoSelectLimit} 条`;
  const selectedFramework = frameworks.find((item) => item.id === selectedFrameworkId);
  const selectedVideo = useMemo(
    () => videos.find((video) => video.path === selectedVideoPath) ?? videos[0],
    [selectedVideoPath, videos]
  );
  const statusLabel: Record<VideoReferenceOut['status'], string> = {
    pending: '未转写',
    transcribed: '已转写',
    framework_created: '已生成框架'
  };

  function formatSize(size: number) {
    if (size >= 1024 * 1024) {
      return `${(size / 1024 / 1024).toFixed(1)} MB`;
    }
    return `${Math.max(1, Math.round(size / 1024))} KB`;
  }

  return (
    <div className="framework-extractor">
      <div className="framework-mode-grid">
        {frameworkModes.map((item) => (
          <button
            key={item.value}
            type="button"
            className={mode === item.value ? 'selected' : ''}
            onClick={() => onModeChange(item.value)}
          >
            <strong>{item.label}</strong>
            <span>{item.description}</span>
          </button>
        ))}
      </div>

      <div className="framework-picker">
        <div>
          <strong>当前框架</strong>
          <span>
            {mode === 'manual'
              ? selectedFramework?.title || '请选择一个框架'
              : mode === 'auto'
                ? '生成时自动匹配最相关框架'
                : mode === 'random'
                  ? '生成时随机抽取一个框架'
                  : '本次生成不使用文案框架'}
          </span>
        </div>
        {mode === 'manual' ? (
          <select
            value={selectedFrameworkId ?? ''}
            onChange={(event) => onFrameworkChange(event.target.value ? Number(event.target.value) : null)}
          >
            <option value="">选择已收录框架</option>
            {frameworks.map((framework) => (
              <option key={framework.id} value={framework.id}>
                {framework.title}
              </option>
            ))}
          </select>
        ) : (
          <div className="framework-mode-icon">
            {mode === 'random' ? <Dices size={17} /> : mode === 'auto' ? <Shuffle size={17} /> : <FileText size={17} />}
          </div>
        )}
      </div>

      <div className="framework-copy">
        <div>
          <strong>从爆款文案参考提取新框架</strong>
          <span>{materialLabel}</span>
        </div>
        <button className="secondary-action compact" onClick={onExtract} disabled={isExtracting}>
          {isExtracting ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />}
          提取框架
        </button>
      </div>

      <div className="video-reference-analyzer">
        <div className="video-reference-head">
          <div>
            <strong>分析参考视频</strong>
            <span>扫描 raw/videos/爆款文案参考 里的原始视频</span>
          </div>
          <span>{videos.length} 个视频</span>
        </div>

        {videos.length ? (
          <>
            <select
              value={selectedVideo?.path ?? ''}
              onChange={(event) => setSelectedVideoPath(event.target.value)}
            >
              {videos.map((video) => (
                <option key={video.path} value={video.path}>
                  {video.name}
                </option>
              ))}
            </select>
            {selectedVideo ? (
              <div className="video-reference-card">
                <Video size={17} />
                <div>
                  <strong>{selectedVideo.name}</strong>
                  <span>
                    {statusLabel[selectedVideo.status]} · {formatSize(selectedVideo.size)}
                  </span>
                </div>
                <button
                  type="button"
                  className="secondary-action compact"
                  disabled={isAnalyzingVideo}
                  onClick={() => onAnalyzeVideo(selectedVideo.path)}
                >
                  {isAnalyzingVideo ? <Loader2 size={16} className="spin" /> : <Sparkles size={16} />}
                  分析并生成框架
                </button>
              </div>
            ) : null}
          </>
        ) : (
          <div className="video-reference-empty">
            暂未发现视频。把 mp4/mov 放进爆款文案参考文件夹后，点击右上角同步。
          </div>
        )}
      </div>

      {result ? (
        <div className="framework-result">
          <div className="framework-result-head">
            <FileText size={16} />
            <strong>{result.title}</strong>
            <span>{result.source === 'model' ? result.model : '本地兜底'}</span>
          </div>
          <p>{result.summary}</p>
          <div className="framework-step-preview">
            {result.structure_steps.slice(0, 3).map((step) => (
              <span key={step.name}>{step.name}</span>
            ))}
          </div>
          {result.saved_path ? (
            <div className="framework-saved">
              <CheckCircle size={15} />
              已保存到框架库
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
