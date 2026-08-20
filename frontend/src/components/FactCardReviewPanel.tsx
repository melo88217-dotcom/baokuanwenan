import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, ArrowLeft, CheckCircle2, FileCheck2, FilePlus2, LoaderCircle, RefreshCw, Search, ShieldCheck, Sparkles, Unlock } from 'lucide-react';
import { ApiError, apiClient } from '../api/client';
import { brandProfile } from '../data/brandProfile';
import type { GeoEvidenceCard, GeoFactCandidate } from '../types';

type CardKind = 'all' | 'fact' | 'case';
type PublicStatus = 'all' | 'public' | 'blocked';
const CANDIDATE_PAGE_SIZE = 30;

const RECOMMENDATION_LABELS: Record<string, string> = {
  recommend_brand_review: '可进入人工建卡',
  recommend_renovation_knowledge: '应转为装修知识',
  recommend_reject: '当前不能使用',
  recommend_needs_classification: '需补充分类',
  needs_content_classification: '内容归属待补充'
};

const AI_DECISION_LABELS: Record<string, string> = {
  unprocessed: '尚未AI整理',
  covered_existing: '已有正式卡覆盖',
  new_fact_draft: 'AI建议新事实卡',
  case_draft: 'AI建议案例卡',
  knowledge: '转装修知识',
  exclude: 'AI建议排除',
  manual_sensitive: '敏感项人工确认'
};

function reasonForCard(card: GeoEvidenceCard) {
  return card.review_reason || card.required_evidence || card.required_clarification || (card.superseded_by ? `已被 ${card.superseded_by} 替代` : '') || '尚未满足公开使用条件；请查看原始资料并补齐确认。';
}

export function FactCardReviewPanel({ onBack }: { onBack: () => void }) {
  const [cards, setCards] = useState<GeoEvidenceCard[]>([]);
  const [candidates, setCandidates] = useState<GeoFactCandidate[]>([]);
  const [cardKind, setCardKind] = useState<CardKind>('all');
  const [publicStatus, setPublicStatus] = useState<PublicStatus>('all');
  const [candidateMode, setCandidateMode] = useState('all');
  const [candidateOrganization, setCandidateOrganization] = useState('all');
  const [candidateOffset, setCandidateOffset] = useState(0);
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [title, setTitle] = useState('');
  const [allowedClaim, setAllowedClaim] = useState('');
  const [evidenceConfirmed, setEvidenceConfirmed] = useState(false);
  const [permissionConfirmed, setPermissionConfirmed] = useState(false);
  const [conflictConfirmed, setConflictConfirmed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState('点击“整理并自动转正”，AI会直接创建符合条件的事实卡和案例卡。');
  const [candidateTotal, setCandidateTotal] = useState(0);
  const [pendingCandidateTotal, setPendingCandidateTotal] = useState(0);
  const [recommendationCounts, setRecommendationCounts] = useState<Record<string, number>>({});
  const [duplicateTotal, setDuplicateTotal] = useState(0);
  const [reviewCardId, setReviewCardId] = useState<number | null>(null);
  const [reviewStatement, setReviewStatement] = useState('');
  const [resolutionNote, setResolutionNote] = useState('');
  const [reviewEvidenceNote, setReviewEvidenceNote] = useState('');
  const [reviewClarificationNote, setReviewClarificationNote] = useState('');
  const [reviewEvidenceConfirmed, setReviewEvidenceConfirmed] = useState(false);
  const [reviewPermissionConfirmed, setReviewPermissionConfirmed] = useState(false);
  const [reviewConflictConfirmed, setReviewConflictConfirmed] = useState(false);
  const [approvingCard, setApprovingCard] = useState(false);
  const [aiOrganizationCounts, setAiOrganizationCounts] = useState<Record<string, number>>({});
  const [aiOrganizedTotal, setAiOrganizedTotal] = useState(0);
  const [aiRemainingTotal, setAiRemainingTotal] = useState(0);
  const [aiHumanReviewGroupTotal, setAiHumanReviewGroupTotal] = useState(0);
  const [aiOrganizing, setAiOrganizing] = useState(false);
  const [aiProgress, setAiProgress] = useState('');

  const selectedCandidate = useMemo(
    () => candidates.find(item => item.id === selectedId) || null,
    [candidates, selectedId]
  );
  const selectedReviewCard = useMemo(
    () => cards.find(item => item.id === reviewCardId) || null,
    [cards, reviewCardId]
  );
  const reviewNeedsEvidence = Boolean(
    selectedReviewCard
    && (selectedReviewCard.required_evidence || selectedReviewCard.card_type === 'case' || !(selectedReviewCard.source_file || selectedReviewCard.source_note || selectedReviewCard.source_excerpt))
  );
  const reviewNeedsClarification = Boolean(selectedReviewCard?.required_clarification);
  const reviewNeedsResolution = Boolean(selectedReviewCard && selectedReviewCard.status !== 'current_public_permission_pending');

  async function load(nextCandidateOffset = candidateOffset) {
    setLoading(true);
    try {
      const [cardResponse, candidateResponse] = await Promise.all([
        apiClient.listGeoFactCards({ kind: cardKind, public_status: publicStatus, q: query, limit: 100 }),
        apiClient.listGeoFactCandidates({
          q: query,
          recommendation: candidateMode,
          organization: candidateOrganization,
          collapse_ai_groups: !['all', 'unprocessed'].includes(candidateOrganization),
          limit: CANDIDATE_PAGE_SIZE,
          offset: nextCandidateOffset
        })
      ]);
      setCards(cardResponse.cards);
      setCandidates(candidateResponse.candidates);
      setCandidateTotal(candidateResponse.total);
      setPendingCandidateTotal(candidateResponse.pending_brand_candidate_total);
      setRecommendationCounts(candidateResponse.recommendation_counts);
      setDuplicateTotal(candidateResponse.strict_duplicate_item_total);
      setAiOrganizationCounts(candidateResponse.ai_organization_counts || {});
      setAiOrganizedTotal(candidateResponse.ai_organized_total || 0);
      setAiRemainingTotal(candidateResponse.ai_remaining_total ?? candidateResponse.pending_brand_candidate_total);
      setAiHumanReviewGroupTotal(candidateResponse.ai_human_review_group_total || 0);
      setSelectedId(current => candidateResponse.candidates.some(item => item.id === current) ? current : null);
      setReviewCardId(current => cardResponse.cards.some(item => item.id === current && !item.public_use) ? current : null);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : '审核资料读取失败，请确认后端服务已启动。');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setCandidateOffset(0);
    void load(0);
  // Filters deliberately reload server data; keyword search is submitted by the button.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cardKind, publicStatus, candidateMode, candidateOrganization]);

  function selectCandidate(candidate: GeoFactCandidate) {
    setSelectedId(candidate.id);
    setTitle((candidate.ai_draft_title || candidate.title).slice(0, 80));
    setAllowedClaim((candidate.ai_draft_claim || candidate.candidate_claim).slice(0, 280));
    setEvidenceConfirmed(false);
    setPermissionConfirmed(false);
    setConflictConfirmed(false);
    setNotice(candidate.ai_decision === 'new_fact_draft'
      ? `AI已将同类内容合并为“${candidate.ai_group_key}”组，共 ${candidate.ai_group_count} 条；请核对草稿和证据后统一建卡。`
      : '请核对候选原文、公开授权和当前事实是否冲突；三项均确认后才能创建正式卡。');
  }

  async function organizeAllCandidates() {
    setAiOrganizing(true);
    setAiProgress('正在准备第一批候选…');
    let batchNumber = 0;
    try {
      while (batchNumber < 60) {
        batchNumber += 1;
        const response = await apiClient.organizeGeoFactCandidates({ batch_size: 60 });
        setAiOrganizationCounts(response.decision_counts);
        setAiOrganizedTotal(response.organized);
        setAiRemainingTotal(response.remaining);
        setAiHumanReviewGroupTotal(response.human_review_group_total);
        setAiProgress(`已整理 ${response.organized}/${response.total} 条，剩余 ${response.remaining} 条`);
        setNotice(`AI正在批量整理：已完成 ${response.organized}/${response.total} 条；整理完会立即自动转为正式卡。`);
        if (response.remaining <= 0) break;
        if (response.processed <= 0) {
          throw new Error(response.errors[0] || '本批没有成功返回结果，已停止继续整理。');
        }
      }
      setAiProgress('AI整理完成，正在创建正式事实卡和案例卡…');
      setNotice('AI整理完成，正在把符合证据要求的候选自动转为正式卡并同步 Obsidian…');
      const promotion = await apiClient.autoPromoteGeoFactCandidates({ public_permission_confirmed: true });
      const errorText = promotion.errors.length ? `；另有 ${promotion.errors.length} 组创建失败，已保留待处理` : '';
      setNotice(`自动转正完成：新增事实卡 ${promotion.facts_created} 张、案例卡 ${promotion.cases_created} 张，共处理 ${promotion.candidates_promoted} 条候选${errorText}。`);
      setCandidateOffset(0);
      setCandidateOrganization('all');
      await load(0);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : error instanceof Error ? error.message : 'AI批量整理失败，请稍后继续。');
      await load(0);
    } finally {
      setAiOrganizing(false);
    }
  }

  function startCardReview(card: GeoEvidenceCard) {
    setReviewCardId(card.id);
    setReviewStatement((card.allowed_claim || card.project_reference).slice(0, 500));
    setResolutionNote('');
    setReviewEvidenceNote('');
    setReviewClarificationNote('');
    setReviewEvidenceConfirmed(false);
    setReviewPermissionConfirmed(false);
    setReviewConflictConfirmed(false);
    setNotice(card.status === 'current_public_permission_pending'
      ? `${card.card_id} 已有证据且只缺公开授权；逐项确认后即可通过。`
      : `请按 ${card.card_id} 的阻断原因补齐资料，再逐项确认通过。`);
  }

  async function approveExistingCard() {
    if (!selectedReviewCard) return;
    setApprovingCard(true);
    try {
      const response = await apiClient.approveGeoEvidenceCard(selectedReviewCard.id, {
        public_statement: reviewStatement.trim(),
        resolution_note: resolutionNote.trim(),
        evidence_note: reviewEvidenceNote.trim(),
        clarification_note: reviewClarificationNote.trim(),
        evidence_confirmed: reviewEvidenceConfirmed,
        public_permission_confirmed: reviewPermissionConfirmed,
        no_conflict_confirmed: reviewConflictConfirmed
      });
      setNotice(`${response.card.card_id} 已复审通过并同步到 Obsidian，现在可以用于 GEO 文章。`);
      setReviewCardId(null);
      await load(candidateOffset);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : '正式卡复审失败，请稍后重试。');
    } finally {
      setApprovingCard(false);
    }
  }

  async function createCard() {
    if (!selectedCandidate) {
      setNotice('请先从候选队列中选择一条资料。');
      return;
    }
    const isCreateCandidate = selectedCandidate.ai_decision === 'new_fact_draft'
      || (selectedCandidate.ai_decision === 'unprocessed' && selectedCandidate.recommendation === 'recommend_brand_review');
    if (!isCreateCandidate) {
      setNotice('这条候选当前不能建卡；请先按风险提示补资料或改归装修知识。');
      return;
    }
    setCreating(true);
    try {
      const response = await apiClient.createGeoFactCard({
        source_material_id: selectedCandidate.id,
        source_material_ids: [],
        title: title.trim(),
        allowed_claim: allowedClaim.trim(),
        evidence_confirmed: evidenceConfirmed,
        public_permission_confirmed: permissionConfirmed,
        no_conflict_confirmed: conflictConfirmed
      });
      setNotice(`已创建正式事实卡 ${response.card.card_id}，并同步到 Obsidian：${response.filename}。`);
      setSelectedId(null);
      setTitle('');
      setAllowedClaim('');
      setEvidenceConfirmed(false);
      setPermissionConfirmed(false);
      setConflictConfirmed(false);
      setCandidateOffset(0);
      await load(0);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : '创建正式事实卡失败，请稍后重试。');
    } finally {
      setCreating(false);
    }
  }

  const canCreate = Boolean(
    selectedCandidate
    && (
      selectedCandidate.ai_decision === 'new_fact_draft'
      || (selectedCandidate.ai_decision === 'unprocessed' && selectedCandidate.recommendation === 'recommend_brand_review')
    )
    && title.trim().length >= 2
    && allowedClaim.trim().length >= 12
    && evidenceConfirmed
    && permissionConfirmed
    && conflictConfirmed
  );
  const selectedCandidateCanCreate = Boolean(
    selectedCandidate
    && (
      selectedCandidate.ai_decision === 'new_fact_draft'
      || (selectedCandidate.ai_decision === 'unprocessed' && selectedCandidate.recommendation === 'recommend_brand_review')
    )
  );
  const canApproveExisting = Boolean(
    selectedReviewCard
    && selectedReviewCard.review_action_allowed
    && reviewStatement.trim().length >= (selectedReviewCard.card_type === 'case' ? 8 : 12)
    && (!reviewNeedsResolution || resolutionNote.trim().length >= 8)
    && (!reviewNeedsEvidence || reviewEvidenceNote.trim().length >= 8)
    && (!reviewNeedsClarification || reviewClarificationNote.trim().length >= 8)
    && reviewEvidenceConfirmed
    && reviewPermissionConfirmed
    && reviewConflictConfirmed
  );
  const candidateFirst = candidateTotal ? candidateOffset + 1 : 0;
  const candidateLast = Math.min(candidateOffset + candidates.length, candidateTotal);
  const aiPromotableTotal = (aiOrganizationCounts.new_fact_draft || 0) + (aiOrganizationCounts.case_draft || 0);
  const canRunAiPipeline = aiRemainingTotal > 0 || aiPromotableTotal > 0;

  function changeCandidatePage(nextOffset: number) {
    setCandidateOffset(nextOffset);
    setSelectedId(null);
    void load(nextOffset);
  }

  return (
    <div className="fact-card-review-page">
      <header className="fact-review-topbar panel">
        <div>
          <div className="eyebrow"><ShieldCheck size={14}/> GEO 事实卡审核</div>
          <h1>正式事实卡与案例卡</h1>
          <p>“可公开”表示可写进面向用户的 GEO 文章；未通过的卡会保留原因，方便补资料后再处理。</p>
        </div>
        <button className="fact-review-back" onClick={onBack}><ArrowLeft size={15}/>返回 GEO 文章</button>
      </header>

      <div className="fact-review-summary">
        <span><FileCheck2 size={15}/>当前显示 <b>{cards.length}</b> 张正式卡</span>
        <span><FilePlus2 size={15}/>品牌候选总数 <b>{pendingCandidateTotal}</b> 条</span>
        <span>规则初筛可建卡 <b>{recommendationCounts.recommend_brand_review || 0}</b></span>
        <span>规则初筛未识别 <b>{recommendationCounts.needs_content_classification || 0}</b></span>
        <span>规则初筛不用 <b>{recommendationCounts.recommend_reject || 0}</b></span>
        {duplicateTotal > 0 && <span><AlertTriangle size={15}/>其中 <b>{duplicateTotal}</b> 条存在严格重复提醒</span>}
        <span><Sparkles size={15}/>AI已整理 <b>{aiOrganizedTotal}</b> 条待处理候选</span>
        <span>AI待整理 <b>{aiRemainingTotal}</b> 条</span>
        {aiOrganizedTotal > 0 && <span>仍需人工确认约 <b>{aiHumanReviewGroupTotal}</b> 组</span>}
      </div>

      <section className="ai-organize-panel panel">
        <div><strong><Sparkles size={15}/>AI整理并自动转正</strong><p>有完整原文证据的公司事实和项目案例会直接生成可引用的正式卡并同步 Obsidian；敏感、证据不足、归属不清或冲突内容会留下原因，不会强行转正。</p></div>
        <button onClick={() => void organizeAllCandidates()} disabled={aiOrganizing || !canRunAiPipeline}><Sparkles size={15}/>{aiOrganizing ? (aiProgress || 'AI处理中…') : aiRemainingTotal > 0 ? `整理并转正剩余 ${aiRemainingTotal} 条` : aiPromotableTotal > 0 ? `转正 ${aiPromotableTotal} 条已整理候选` : '已无可自动转正候选'}</button>
      </section>

      <section className="fact-review-toolbar panel">
        <div className="fact-filter-group" aria-label="正式卡筛选">
          <label>卡片类型<select value={cardKind} onChange={event => setCardKind(event.target.value as CardKind)}><option value="all">全部</option><option value="fact">事实卡</option><option value="case">案例卡</option></select></label>
          <label>公开状态<select value={publicStatus} onChange={event => setPublicStatus(event.target.value as PublicStatus)}><option value="all">全部</option><option value="public">可公开</option><option value="blocked">未通过 / 不公开</option></select></label>
          <label>候选范围<select value={candidateMode} onChange={event => setCandidateMode(event.target.value)}><option value="all">{pendingCandidateTotal ? `全部 ${pendingCandidateTotal} 条候选` : '全部待处理候选'}</option><option value="recommend_brand_review">可进入人工建卡</option><option value="needs_content_classification">内容归属待补充</option><option value="recommend_renovation_knowledge">应转为装修知识</option><option value="recommend_reject">当前不能使用</option></select></label>
          <label>AI整理结果<select value={candidateOrganization} onChange={event => setCandidateOrganization(event.target.value)}><option value="all">全部候选</option><option value="unprocessed">尚未AI整理（{aiRemainingTotal}）</option><option value="human_review">只看需人工确认组（{aiHumanReviewGroupTotal}）</option><option value="new_fact_draft">AI建议新事实卡（{aiOrganizationCounts.new_fact_draft || 0}）</option><option value="case_draft">AI建议案例卡（{aiOrganizationCounts.case_draft || 0}）</option><option value="manual_sensitive">敏感项人工确认（{aiOrganizationCounts.manual_sensitive || 0}）</option><option value="covered_existing">已有正式卡覆盖（{aiOrganizationCounts.covered_existing || 0}）</option><option value="knowledge">转装修知识（{aiOrganizationCounts.knowledge || 0}）</option><option value="exclude">AI建议排除（{aiOrganizationCounts.exclude || 0}）</option></select></label>
        </div>
        <div className="fact-search"><Search size={15}/><input value={query} onChange={event => setQuery(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') { setCandidateOffset(0); void load(0); } }} placeholder="搜索卡号、标题或来源"/><button onClick={() => { setCandidateOffset(0); void load(0); }} disabled={loading}><RefreshCw size={14}/>{loading ? '读取中' : '查询'}</button></div>
      </section>

      <main className="fact-review-grid">
        <section className="fact-review-cards panel">
          <div className="fact-section-heading"><div><h2>正式卡库</h2><p>共 {cards.length} 张；每条卡都可看到当前公开状态与阻断原因。</p></div>{loading && <LoaderCircle className="fact-spin" size={18}/>}</div>
          <div className="formal-card-list">
            {cards.map(card => <article key={card.id} className={`formal-card ${card.public_use ? 'public' : 'blocked'} ${reviewCardId === card.id ? 'reviewing' : ''}`}>
              <div className="formal-card-head"><span className="formal-card-id">{card.card_id}</span><strong>{card.title}</strong><em>{card.card_type === 'case' ? '案例卡' : '事实卡'}</em><b>{card.public_use ? <><CheckCircle2 size={13}/>可公开</> : <><AlertTriangle size={13}/>未通过</>}</b></div>
              <p className="formal-card-claim">{card.allowed_claim || card.project_reference || '尚未填写可用于文章的表述。'}</p>
              {card.public_use ? <><small>已核验：{card.verification_level || '已确认'} · 冲突风险：{card.conflict_risk || 'none'}</small><div className="formal-card-evidence"><strong>证据来源：</strong><span>{card.source_file || card.source_note || '未记录证据来源'}</span>{card.source_note && card.source_file && <small>核验记录：{card.source_note}</small>}{card.source_anchor && <small>定位：{card.source_anchor}</small>}{card.source_excerpt && <small>原文摘录：{card.source_excerpt}</small>}</div></> : <>
                <div className="formal-card-reason"><strong>为什么不能公开：</strong><span>{reasonForCard(card)}</span>{card.required_evidence && <small>需补证据：{card.required_evidence}</small>}{card.required_clarification && <small>需补范围：{card.required_clarification}</small>}</div>
                {card.review_action_allowed ? <button className="formal-review-trigger" onClick={() => reviewCardId === card.id ? setReviewCardId(null) : startCardReview(card)}><Unlock size={13}/>{reviewCardId === card.id ? '收起复审' : '补充审核并通过'}</button> : <p className="formal-review-disabled">{card.review_action_reason}</p>}
                {reviewCardId === card.id && selectedReviewCard && <div className="existing-card-review-form">
                  <div className="existing-review-tip">{card.status === 'current_public_permission_pending' ? '这张卡已有可追溯证据，目前只缺公开授权。' : '原阻断原因不会被直接忽略，补充内容会写入 Obsidian 的复审记录。'}</div>
                  <label>{card.card_type === 'case' ? '允许公开的项目表述' : '允许写进文章的事实表述'}<textarea value={reviewStatement} maxLength={500} onChange={event => setReviewStatement(event.target.value)} /></label>
                  {reviewNeedsResolution && <label>本次如何解决原阻断原因<textarea value={resolutionNote} maxLength={1000} placeholder="说明补齐了什么，以及为什么现在可以通过" onChange={event => setResolutionNote(event.target.value)} /></label>}
                  {reviewNeedsEvidence && <label>新增证据或核验记录<textarea value={reviewEvidenceNote} maxLength={1000} placeholder="填写文件名、视频链接/编号、证书信息或其他可核验记录" onChange={event => setReviewEvidenceNote(event.target.value)} /></label>}
                  {reviewNeedsClarification && <label>补充适用范围或规则<textarea value={reviewClarificationNote} maxLength={1000} placeholder="填写起算点、适用地域、服务范围、例外情况等" onChange={event => setReviewClarificationNote(event.target.value)} /></label>}
                  <label className="formal-confirm"><input type="checkbox" checked={reviewEvidenceConfirmed} onChange={event => setReviewEvidenceConfirmed(event.target.checked)} />我已核对原始资料和新增证据，确认公开表述真实且可追溯。</label>
                  <label className="formal-confirm"><input type="checkbox" checked={reviewPermissionConfirmed} onChange={event => setReviewPermissionConfirmed(event.target.checked)} />我确认这条内容及所涉资料已获得对外公开授权。</label>
                  <label className="formal-confirm"><input type="checkbox" checked={reviewConflictConfirmed} onChange={event => setReviewConflictConfirmed(event.target.checked)} />我确认它是当前有效口径，不与已有正式卡冲突，也没有被撤回或替代。</label>
                  <button className="approve-formal-card" onClick={() => void approveExistingCard()} disabled={!canApproveExisting || approvingCard}><ShieldCheck size={14}/>{approvingCard ? '正在复审并同步…' : '确认通过并同步 Obsidian'}</button>
                </div>}
              </>}
            </article>)}
            {!loading && !cards.length && <p className="fact-empty">没有符合当前筛选的正式卡。</p>}
          </div>
        </section>

        <section className="fact-review-candidates panel">
          <div className="fact-section-heading"><div><h2>候选整理与转正式卡</h2><p>AI会把符合条件的候选直接写入 Obsidian 正式卡库；这里主要保留敏感、证据不足、归属不清或创建失败的内容供复核。</p></div></div>
          <div className="candidate-layout">
            <div className="candidate-list">
              {candidates.map(candidate => <button key={candidate.id} className={candidate.id === selectedId ? 'selected' : ''} onClick={() => selectCandidate(candidate)}><span><strong>候选 #{candidate.id}</strong><em>{AI_DECISION_LABELS[candidate.ai_decision] || RECOMMENDATION_LABELS[candidate.recommendation] || candidate.recommendation}</em></span><b>{candidate.ai_draft_title || candidate.title}</b><small>{candidate.ai_draft_claim || candidate.candidate_claim}</small>{candidate.ai_group_count > 1 && <i>AI已合并同类候选 {candidate.ai_group_count} 条</i>}{candidate.ai_group_count <= 1 && candidate.duplicate_count > 1 && <i>与 {candidate.duplicate_count - 1} 条候选高度重复</i>}</button>)}
              {!loading && !candidates.length && <p className="fact-empty">没有符合当前条件的候选。</p>}
              <div className="candidate-pagination"><button disabled={loading || candidateOffset === 0} onClick={() => changeCandidatePage(Math.max(0, candidateOffset - CANDIDATE_PAGE_SIZE))}>上一页</button><span>第 {candidateFirst}–{candidateLast} 条 / 共 {candidateTotal} 条</span><button disabled={loading || candidateOffset + CANDIDATE_PAGE_SIZE >= candidateTotal} onClick={() => changeCandidatePage(candidateOffset + CANDIDATE_PAGE_SIZE)}>下一页</button></div>
            </div>

            <div className="candidate-detail">
              {selectedCandidate ? <>
                <div className="candidate-badge">{AI_DECISION_LABELS[selectedCandidate.ai_decision] || RECOMMENDATION_LABELS[selectedCandidate.recommendation] || selectedCandidate.recommendation}</div>
                {selectedCandidate.ai_decision !== 'unprocessed' && <div className="ai-candidate-result"><strong>AI整理结果：{selectedCandidate.ai_group_key || '未命名组'} · 置信度 {selectedCandidate.ai_confidence}%</strong><span>{selectedCandidate.ai_reason}</span>{selectedCandidate.ai_covered_card_id && <small>已由正式卡 {selectedCandidate.ai_covered_card_id} 覆盖</small>}{selectedCandidate.ai_group_count > 1 && <small>本组汇总 {selectedCandidate.ai_group_count} 条同类候选；建卡确认后会统一归档。</small>}</div>}
                <h3>原始候选资料</h3>
                <dl><div><dt>候选表述</dt><dd>{selectedCandidate.candidate_claim}</dd></div><div><dt>原文证据</dt><dd>{selectedCandidate.source_evidence || '未提取到原文证据，请打开来源文件核对。'}</dd></div><div><dt>来源文件</dt><dd>{selectedCandidate.source_file || '未标记来源文件'}</dd></div><div><dt>风险提示</dt><dd>{selectedCandidate.risk_note || selectedCandidate.triage_reasons.join('；') || '无额外提示'}</dd></div></dl>
                {selectedCandidate.triage_reasons.length > 0 && <ul className="candidate-reasons">{selectedCandidate.triage_reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>}
                {selectedCandidateCanCreate ? <div className="formal-card-form">
                  <label>正式卡标题<input value={title} maxLength={80} onChange={event => setTitle(event.target.value)} /></label>
                  <label>允许写进文章的表述<textarea value={allowedClaim} maxLength={280} onChange={event => setAllowedClaim(event.target.value)} /></label>
                  <p>这句话应仅包含已经核对过的事实，不要写效果承诺、绝对化比较或未获授权的身份信息。</p>
                  <label className="formal-confirm"><input type="checkbox" checked={evidenceConfirmed} onChange={event => setEvidenceConfirmed(event.target.checked)} />我已核对候选原文，确认该表述有真实、可追溯的证据。</label>
                  <label className="formal-confirm"><input type="checkbox" checked={permissionConfirmed} onChange={event => setPermissionConfirmed(event.target.checked)} />我已确认这条内容可以对外公开使用。</label>
                  <label className="formal-confirm"><input type="checkbox" checked={conflictConfirmed} onChange={event => setConflictConfirmed(event.target.checked)} />我已确认它是当前有效事实，不与已有正式卡冲突或被替代。</label>
                  <button className="create-formal-card" onClick={() => void createCard()} disabled={!canCreate || creating}><FilePlus2 size={16}/>{creating ? '正在创建并同步…' : '创建正式事实卡'}</button>
                </div> : <div className="candidate-no-create"><strong>这组不直接创建事实卡</strong><span>{selectedCandidate.ai_decision === 'covered_existing' ? `已有 ${selectedCandidate.ai_covered_card_id || '正式卡'} 覆盖，不必重复建卡。` : selectedCandidate.ai_decision === 'knowledge' ? `它更适合作为通用装修知识，不应写成${brandProfile.brandName}公司事实。` : selectedCandidate.ai_decision === 'exclude' ? '当前证据只支持排除或留档，不建议进入公开资料。' : '这组涉及敏感信息或案例归属，需要先补证据，再进入正式卡复审。'}</span></div>}
              </> : <div className="candidate-placeholder"><FilePlus2 size={28}/><strong>选择一条候选开始审核</strong><span>系统只会从“可进入人工建卡”的候选创建正式卡；其他候选会显示其不能建卡的原因。</span></div>}
            </div>
          </div>
        </section>
      </main>
      <p className="fact-review-notice">{notice}</p>
    </div>
  );
}
