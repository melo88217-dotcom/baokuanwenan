import type { ConfigStatus, FinishedPost, GeneratedCopy, MaterialOut, SafetyReport, TopicSuggestion } from '../types';
import { brandProfile } from './brandProfile';

export const fallbackConfig: ConfigStatus = {
  openai_configured: false,
  openai_base_url: '未连接',
  openai_model: 'local-fallback',
  obsidian_vault_path: 'C:/codex/codex/Obsidian-Wiki',
  obsidian_vault_exists: false,
  material_sources: [
    {
      key: 'frameworks',
      label: '细分领域爆款文案框架',
      source_type: 'framework',
      path: 'C:/codex/codex/Obsidian-Wiki/wiki/copy-frameworks',
      configured: true,
      exists: false,
      priority: 100
    },
    {
      key: 'domain_knowledge',
      label: '细分领域爆款文案知识库',
      source_type: 'domain_knowledge',
      path: 'C:/codex/codex/Obsidian-Wiki/wiki/domains/zhuangxiu',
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
    title: '改善型装修需求梳理清单',
    path: 'demo/renovation-needs.md',
    source_key: 'domain_knowledge',
    source_label: '细分领域爆款文案知识库',
    source_type: 'domain_knowledge',
    category: '爆款知识点',
    tags: ['长春装修', '改善型居住', '需求梳理'],
    summary: '从常住人口、生活动线、收纳、设备和未来变化切入，帮助改善型家庭先把真实需求说明白。',
    heat: 94,
    updated_at: new Date().toISOString()
  },
  {
    id: 2,
    title: '全案设计实用内容框架',
    path: 'demo/whole-case-design-framework.md',
    source_key: 'frameworks',
    source_label: '细分领域爆款文案框架',
    source_type: 'framework',
    category: '框架库',
    tags: ['全案设计', '设计施工', '落地交付'],
    summary: '用“居住需求、空间方案、预算材料、施工衔接、软装落地”解释全案设计怎样服务真实生活。',
    heat: 88,
    updated_at: new Date().toISOString()
  },
  {
    id: 3,
    title: '装修预算透明表达框架',
    path: 'demo/budget-transparency-framework.md',
    source_key: 'cross_domain',
    source_label: '跨领域知识库',
    source_type: 'cross_domain',
    category: '框架拆解',
    tags: ['装修预算', '报价口径', '装修避坑'],
    summary: '不承诺“零增项”，而是把项目、材料、工艺、计价方式、变更规则和付款节点讲具体。',
    heat: 91,
    updated_at: new Date().toISOString()
  }
];

export const fallbackTopics: TopicSuggestion[] = [
  {
    id: 'topic-1',
    title: '长春改善型家庭做全案装修，先别急着定风格',
    angle: '从家庭成员和生活动线切入，说明设计应先服务真实居住。',
    prompt: `以${brandProfile.personalIpDisplayName}的实战口吻，讲清改善型家庭装修前怎样梳理需求，不虚构案例。`,
    platform: '小红书',
    score: 96,
    keywords: ['长春装修', '改善型居住', '全案设计'],
    source: 'local-fallback'
  },
  {
    id: 'topic-2',
    title: '大平层想装出质感，真正难的是空间比例和生活动线',
    angle: '把审美落到动线、收纳、灯光和留白等具体设计判断。',
    prompt: '围绕长春大平层的改善型居住需求写实用建议，不把通用知识写成已完成案例。',
    platform: '小红书',
    score: 91,
    keywords: ['长春大平层', '空间设计', '居住品质'],
    source: 'local-fallback'
  },
  {
    id: 'topic-3',
    title: '装修报价别只比总价，先看这 6 个口径有没有写清',
    angle: '用项目与边界解释预算透明，给业主一套可执行的比较方法。',
    prompt: '讲清报价项目、材料、工艺、计价、变更和付款节点，不承诺绝对零增项。',
    platform: '小红书',
    score: 87,
    keywords: ['长春装修预算', '透明报价', '装修避坑'],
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
  title: '长春改善型家庭做全案装修，先别急着定风格',
  titles: ['长春改善型家庭做全案装修，先别急着定风格', '房子好不好住，往往从这张需求清单开始', '大平层全案设计，先把一家人的一天写下来'],
  body:
    `很多长春业主做改善型装修，第一句话就是“我喜欢什么风格”。但真正决定房子以后好不好住的，往往不是风格名，而是一家人每天怎么生活。\n\n先把常住人口、早晚动线、收纳习惯、做饭频率、老人孩子和宠物需求写下来；再考虑未来几年家庭结构会不会变化、哪些设备要提前预留。需求越具体，平面方案越有判断依据。\n\n预算也别只看一个总数。项目范围、材料型号、施工做法、计价方式、变更规则和付款节点，都应该放在同一口径里比较。所谓透明，不是轻易承诺“绝不增项”，而是让费用和边界能够逐项核对。\n\n${brandProfile.brandName}更关注设计怎样改善真实居住体验。${brandProfile.communicationClaim}具体项目仍要结合现场条件、正式报价和双方合同确认。`,
  tags: ['小红书', brandProfile.brandName, '长春装修', '全案设计'],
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
    title: '长春改善型家庭做全案装修，先别急着定风格',
    body: fallbackGeneratedCopy.body,
    platform: '小红书',
    score: 92,
    risk_level: '低',
    tags: [brandProfile.brandName, '长春装修', '全案设计'],
    source: '演示文案',
    generation_id: 0,
    created_at: new Date().toISOString()
  }
];
