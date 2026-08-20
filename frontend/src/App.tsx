import { useState } from 'react';
import { BookOpen, Database, FileEdit, Sparkles, Zap } from 'lucide-react';
import { AppShell } from './components/AppShell';
import { DescriptionWorkspace } from './components/DescriptionWorkspace';
import { GeoArticleWorkspace } from './components/GeoArticleWorkspace';
import { brandProfile } from './data/brandProfile';

export default function App() {
  const [workspace, setWorkspace] = useState<'copywriting' | 'description' | 'geo_article'>('description');

  return (
    <div className="product-shell">
      <aside className="product-sidebar">
        <div className="product-brand">
          <span className="brand-mark"><Zap size={20} /></span>
          <div><strong>{brandProfile.brandName}</strong><small>企业品牌 × {brandProfile.personalIpName}</small></div>
        </div>
        <nav className="product-nav" aria-label="一级功能导航">
          <button className={workspace === 'copywriting' ? 'active' : ''} onClick={() => setWorkspace('copywriting')}>
            <FileEdit size={18} />品牌文案工作台
          </button>
          <div className="product-nav-item">
            <button className={workspace === 'description' ? 'active' : ''} onClick={() => setWorkspace('description')}>
              <Sparkles size={18} />作品描述生成器
            </button>
            {workspace === 'description' && (
              <div className="sub-nav">
                <span className="active">单条生成</span>
                <span>批量处理 <em>后续上线</em></span>
              </div>
            )}
          </div>
          <button className={workspace === 'geo_article' ? 'active' : ''} onClick={() => setWorkspace('geo_article')}>
            <BookOpen size={18} />GEO 装修文章
          </button>
        </nav>
        <button className="sidebar-settings" onClick={() => setWorkspace('copywriting')}>
          <Database size={17} />素材库设置
        </button>
      </aside>
      <section className="product-content">
        <div hidden={workspace !== 'copywriting'}><AppShell /></div>
        <div hidden={workspace !== 'description'}><DescriptionWorkspace /></div>
        <div hidden={workspace !== 'geo_article'}><GeoArticleWorkspace /></div>
      </section>
    </div>
  );
}
