import type { ConfigStatus, FinishedPost, GeneratedCopy, MaterialOut, SafetyReport, TopicSuggestion } from '../types';

export const fallbackConfig: ConfigStatus = {
  openai_configured: false,
  openai_base_url: '未连接',
  openai_model: 'local-fallback',
  obsidian_vault_path: 'D:/path/to/obsidian/vault',
  obsidian_vault_exists: false,
  material_sources: [
    {
      key: 'frameworks',
      label: '细分领域爆款文案框架',
      source_type: 'framework',
      path: 'D:/codex/baokuanwenan/backend/local_materials/frameworks',
      configured: true,
      exists: false,
      priority: 100
    },
    {
      key: 'domain_knowledge',
      label: '细分领域爆款文案知识库',
      source_type: 'domain_knowledge',
      path: 'D:/path/to/obsidian/Wiki/爆款视频文案知识库',
      configured: false,
      exists: false,
      priority: 90
    }
  ],
  local_data_dir: './data'
};

export const fallbackMaterials: MaterialOut[] = [
  {
    id: 1,
    title: 'AI 工具真正能省时间的 5 个场景',
    path: 'demo/ai-tools.md',
    source_key: 'domain_knowledge',
    source_label: '细分领域爆款文案知识库',
    source_type: 'domain_knowledge',
    category: '爆款知识点',
    tags: ['AI', '效率', '场景'],
    summary: '从具体工作流切入，解释 AI 适合辅助整理、总结、检索和初稿生成。',
    heat: 94,
    updated_at: new Date().toISOString()
  },
  {
    id: 2,
    title: 'Obsidian 知识库入门框架',
    path: 'demo/obsidian-knowledge-base.md',
    source_key: 'frameworks',
    source_label: '细分领域爆款文案框架',
    source_type: 'framework',
    category: '框架库',
    tags: ['Obsidian', '知识管理', '新手'],
    summary: '用“收集、整理、连接、复用”四步解释个人知识库如何真正用起来。',
    heat: 88,
    updated_at: new Date().toISOString()
  },
  {
    id: 3,
    title: '把复杂概念写成爆款内容',
    path: 'demo/content-framework.md',
    source_key: 'cross_domain',
    source_label: '跨领域知识库',
    source_type: 'cross_domain',
    category: '框架拆解',
    tags: ['表达', '反差', '高转化'],
    summary: '适合做反差标题：先指出常见误解，再给出一个可执行判断标准。',
    heat: 91,
    updated_at: new Date().toISOString()
  }
];

export const fallbackTopics: TopicSuggestion[] = [
  {
    id: 'topic-1',
    title: 'AI到底能帮助人们做哪些工作',
    angle: '用具体场景替代空泛概念，降低读者理解成本。',
    prompt: '围绕 AI 在日常工作中的真实辅助价值写，强调边界和可操作场景。',
    platform: '小红书',
    score: 96,
    keywords: ['AI', '效率', '场景'],
    source: 'local-fallback'
  },
  {
    id: 'topic-2',
    title: 'Obsidian怎么用做知识库',
    angle: '清单式结构，适合新手收藏和转发。',
    prompt: '解释 Obsidian 从收集资料到复用知识的基本流程，不夸大工具效果。',
    platform: '小红书',
    score: 91,
    keywords: ['Obsidian', '知识库', '新手'],
    source: 'local-fallback'
  },
  {
    id: 'topic-3',
    title: '普通人写内容，最容易卡在这一步',
    angle: '反常识切入，突出从素材到观点的转化。',
    prompt: '解释为什么堆资料不等于有观点，并给出选题拆解方法。',
    platform: '小红书',
    score: 87,
    keywords: ['写作', '选题', '素材'],
    source: 'local-fallback'
  }
];

export const fallbackQuality: SafetyReport = {
  risk_level: '低',
  score: 92,
  issues: [],
  checked_items: ['禁用词', '隐私信息', '密钥凭据', '夸大承诺', '平台敏感表达']
};

export const fallbackGeneratedCopy: GeneratedCopy = {
  id: 0,
  title: 'AI到底能帮助人们做哪些工作',
  titles: ['AI到底能帮助人们做哪些工作', '别再把AI只当聊天工具', '普通人用AI，先从这5件事开始'],
  body:
    '很多人一聊 AI，就会直接问：它能不能替代我？\n\n这个问题太大，也太容易把人带偏。对普通人来说，AI 更现实的价值不是替你做完所有事，而是帮你把混乱的信息变成清单，把零散的想法变成初稿，把重复的整理工作压缩到更短时间。\n\n比如写作前整理资料、开会后总结要点、学习时提炼概念、做决策前列出对比维度、把 Obsidian 里的笔记重新组织成可复用的内容。\n\n所以别先问 AI 神不神，先问一句：我现在最耗时间的环节，能不能让它帮我先跑一遍？',
  tags: ['小红书', 'AI', '效率工具'],
  platform: '小红书',
  model: 'local-fallback',
  generation_mode: 'local-only',
  ai_connection_status: 'not-configured',
  material_count: 0,
  generation_note: '当前为本地兜底演示，未连接大模型接口。',
  quality: fallbackQuality,
  materials: [],
  created_at: new Date().toISOString()
};

export const fallbackFinished: FinishedPost[] = [
  {
    id: 1,
    title: '别再把AI只当聊天工具',
    body: fallbackGeneratedCopy.body,
    platform: '小红书',
    score: 92,
    risk_level: '低',
    tags: ['AI', '效率工具'],
    source: '演示文案',
    generation_id: 0,
    created_at: new Date().toISOString()
  }
];
