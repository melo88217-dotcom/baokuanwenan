import { useState } from 'react';
import { Database, FileEdit, Sparkles, Zap } from 'lucide-react';
import { AppShell } from './components/AppShell';
import { DescriptionWorkspace } from './components/DescriptionWorkspace';

export default function App() {
  const [workspace, setWorkspace] = useState<'copywriting' | 'description'>('description');

  return (
    <div className="product-shell">
      <aside className="product-sidebar">
        <div className="product-brand">
          <span className="brand-mark"><Zap size={20} /></span>
          <div><strong>内容创作工具箱</strong><small>高效创作 · 智能提效</small></div>
        </div>
        <nav className="product-nav" aria-label="一级功能导航">
          <button className={workspace === 'copywriting' ? 'active' : ''} onClick={() => setWorkspace('copywriting')}>
            <FileEdit size={18} />爆款文案工作台
          </button>
          <button className={workspace === 'description' ? 'active' : ''} onClick={() => setWorkspace('description')}>
            <Sparkles size={18} />作品描述生成器
          </button>
          {workspace === 'description' && (
            <div className="sub-nav">
              <span className="active">单条生成</span>
              <span>批量处理 <em>后续上线</em></span>
            </div>
          )}
        </nav>
        <button className="sidebar-settings" onClick={() => setWorkspace('copywriting')}>
          <Database size={17} />素材库设置
        </button>
      </aside>
      <section className="product-content">
        {workspace === 'copywriting' ? <AppShell /> : <DescriptionWorkspace />}
      </section>
    </div>
  );
}
