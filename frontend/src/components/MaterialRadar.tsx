import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, CheckCircle, Flame, ListPlus, RefreshCw, Search } from 'lucide-react';
import type { MaterialOut } from '../types';
import { getVisibleCopywritingMaterials } from '../utils/materialFilters';

const categories = ['', '爆款框架库', '爆款知识点', '跨领域知识库', '引用资料', '原素材', '公司资料'];

interface MaterialRadarProps {
  materials: MaterialOut[];
  selectedIds: number[];
  selectedMaterials: MaterialOut[];
  autoSelectLimit: number;
  searchMeta: {
    total: number;
    limit: number;
    query: string;
    search_query: string;
    search_intent: {
      original_query: string;
      interpreted_as: string;
      expanded_terms: string[];
      source: 'model' | 'local-fallback' | 'none';
    };
  };
  searchLimitStep: number;
  maxSearchLimit: number;
  isSyncing: boolean;
  onSearch: (query: string, category: string, limit?: number) => void;
  onSelectTop: (count?: number) => void;
  onSync: () => void;
  onToggle: (material: MaterialOut) => void;
}

export function MaterialRadar({
  materials,
  selectedIds,
  selectedMaterials,
  autoSelectLimit,
  searchMeta,
  searchLimitStep,
  maxSearchLimit,
  isSyncing,
  onSearch,
  onSelectTop,
  onSync,
  onToggle
}: MaterialRadarProps) {
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  const visibleMaterials = useMemo(() => getVisibleCopywritingMaterials(materials), [materials]);
  const selectedSummary = useMemo(
    () => selectedMaterials.map((item) => item.source_label || item.category).join(' / '),
    [selectedMaterials]
  );
  const contextSummary = selectedIds.length
    ? selectedSummary
    : `未手动选择：生成时会根据中间选题自动引用最相关 ${autoSelectLimit} 条`;
  const hasSearchIntent = Boolean(searchMeta.search_intent.interpreted_as && searchMeta.search_intent.source !== 'none');
  const intentSourceLabel = searchMeta.search_intent.source === 'model' ? 'AI理解' : '本地扩展';
  const intentTerms = searchMeta.search_intent.expanded_terms.slice(0, 8).join(' / ');

  const canLoadMore = visibleMaterials.length < searchMeta.total && searchMeta.limit < maxSearchLimit;

  function submitSearch(nextQuery = query, nextCategory = category, nextLimit = searchMeta.limit || searchLimitStep) {
    void onSearch(nextQuery, nextCategory, nextLimit);
  }

  useEffect(() => {
    const timer = window.setTimeout(() => {
      submitSearch(query, category, searchLimitStep);
    }, 450);
    return () => window.clearTimeout(timer);
  }, [query, category]);

  return (
    <section className="panel material-panel">
      <div className="panel-heading">
        <div>
          <span className="section-kicker">素材雷达</span>
          <h2>从 Obsidian 抓取可引用内容</h2>
        </div>
        <button className="icon-button accent" onClick={onSync} disabled={isSyncing} aria-label="同步素材">
          <RefreshCw size={17} className={isSyncing ? 'spin' : ''} />
        </button>
      </div>

      <div className="search-box">
        <Search size={17} />
        <input
          value={query}
          placeholder="搜索 AI、写作、知识库..."
          onChange={(event) => {
            setQuery(event.target.value);
          }}
        />
      </div>

      <div className="category-tabs">
        {categories.map((item) => (
          <button
            key={item || '全部'}
            className={category === item ? 'active' : ''}
            onClick={() => {
              setCategory(item);
            }}
          >
            {item || '全部'}
          </button>
        ))}
      </div>

      <div className="selected-context">
        <span>
          找到 {searchMeta.total} 条，当前显示 {visibleMaterials.length} 条，已选 {selectedIds.length} 条
        </span>
        <strong>{contextSummary}</strong>
        {hasSearchIntent ? (
          <div className="search-intent">
            <span>{intentSourceLabel}</span>
            <p>已理解为：{searchMeta.search_intent.interpreted_as}</p>
            {intentTerms ? <small>扩展词：{intentTerms}</small> : null}
          </div>
        ) : null}
      </div>

      <div className="material-toolbar">
        <button type="button" onClick={() => onSelectTop(5)} disabled={!visibleMaterials.length}>
          <ListPlus size={15} />
          引用前 5 条
        </button>
        <button
          type="button"
          onClick={() =>
            submitSearch(query, category, Math.min(searchMeta.limit + searchLimitStep, maxSearchLimit))
          }
          disabled={!canLoadMore}
        >
          <ChevronDown size={15} />
          加载更多
        </button>
      </div>

      <div className="material-list">
        {visibleMaterials.map((material) => {
          const selected = selectedIds.includes(material.id);
          return (
            <button
              key={material.id}
              className={`material-row ${selected ? 'selected' : ''}`}
              onClick={() => onToggle(material)}
            >
              <div className="row-top">
                <span className="heat-badge">
                  <Flame size={13} />
                  热度 {material.heat}
                </span>
                <span className="category-label">{material.category}</span>
                <span className="source-label">{material.source_label}</span>
                {selected ? <CheckCircle size={16} className="selected-icon" /> : null}
              </div>
              <h3>{material.title}</h3>
              {material.match_reason ? <div className="match-reason">{material.match_reason}</div> : null}
              <p>{material.summary || '暂无摘要，点击同步后会读取 Markdown 正文。'}</p>
              <div className="tag-line">
                {material.tags.slice(0, 3).map((tag) => (
                  <span key={tag}>#{tag}</span>
                ))}
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
