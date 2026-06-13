import { X } from 'lucide-react';
import type { ConfigStatus } from '../types';

interface SettingsDrawerProps {
  config: ConfigStatus;
  open: boolean;
  onClose: () => void;
}

export function SettingsDrawer({ config, open, onClose }: SettingsDrawerProps) {
  if (!open) {
    return null;
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="settings-drawer" onClick={(event) => event.stopPropagation()}>
        <div className="drawer-heading">
          <div>
            <span className="section-kicker">本地配置</span>
            <h2>.env 状态</h2>
          </div>
          <button className="icon-button" onClick={onClose} aria-label="关闭设置">
            <X size={18} />
          </button>
        </div>

        <dl className="config-list">
          <div>
            <dt>模型</dt>
            <dd>{config.openai_model}</dd>
          </div>
          <div>
            <dt>中转站</dt>
            <dd>{config.openai_configured ? config.openai_base_url : '未配置 OPENAI_API_KEY'}</dd>
          </div>
          <div>
            <dt>素材库</dt>
            <dd>{config.obsidian_vault_path}</dd>
          </div>
          <div>
            <dt>本地数据</dt>
            <dd>{config.local_data_dir}</dd>
          </div>
        </dl>

        <div className="source-status-list">
          {config.material_sources.map((source) => (
            <div key={source.key} className={source.exists ? 'ready' : ''}>
              <span>{source.label}</span>
              <strong>{source.exists ? '已找到' : source.configured ? '路径不存在' : '未配置'}</strong>
              <small>{source.path}</small>
            </div>
          ))}
        </div>

        <div className="drawer-note">
          真实密钥只写在根目录 `.env`，不要写进前端代码，也不要提交到 GitHub。
        </div>
      </aside>
    </div>
  );
}
