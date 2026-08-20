from __future__ import annotations

import re
import json

from app.brand_profile import BRAND_NAME, brand_prompt_context
from app.core.config import get_settings
from app.models import Material
from app.schemas import CopyGenerateRequest


SENSITIVE_LINE_RE = re.compile(
    r"(?i)(api[_-]?key|token|secret|cookie|password|手机号|电话|微信|身份证|报价|合同|私钥)"
)


def _clean_excerpt(text: str, max_chars: int) -> str:
    safe_lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or SENSITIVE_LINE_RE.search(stripped):
            continue
        safe_lines.append(stripped)
        if sum(len(item) for item in safe_lines) >= max_chars:
            break
    return "\n".join(safe_lines)[:max_chars]


def material_context(materials: list[Material]) -> list[dict[str, str]]:
    settings = get_settings()
    if not materials:
        return []

    per_item = max(500, settings.max_context_chars // max(len(materials), 1))
    context: list[dict[str, str]] = []
    for material in materials:
        context.append(
            {
                "title": material.title,
                "source": material.source_label,
                "source_type": material.source_type,
                "category": material.category,
                "excerpt": _clean_excerpt(material.content or material.summary, per_item),
            }
        )
    return context


def build_copy_prompt(payload: CopyGenerateRequest, materials: list[Material]) -> list[dict[str, str]]:
    context = material_context(materials)
    system = (
        f"你是{BRAND_NAME}的新媒体内容编辑，服务企业品牌与创始人个人 IP 双线内容。"
        "所有内容围绕长春本地、中高端家装、改善型居住、大平层、大宅别墅和全案设计展开。"
        "表达要专业但不高冷、真实但不廉价、有审美但不空泛；优先用具体场景、透明预算口径和实用建议建立信任。"
        "你必须遵守禁用词和隐私保护要求，不编造公司事实、客户案例、报价或联系方式。"
        "素材来源分为 framework、domain_knowledge、cross_domain、reference、raw："
        "framework 只用于组织结构，domain_knowledge/cross_domain 用于观点和方法，reference/raw 只能作为待核对素材线索。"
        "如果素材片段里包含 framework，必须优先沿用它的结构步骤和复用规则，但不要把框架原文当成最终文案照抄。"
        "只基于用户输入和提供的素材片段写作；素材不足时要用通用建议表达，不要假装掌握事实。"
        "如果素材片段与当前选题不一致，优先服从用户当前选题，不要把素材所属领域强行套到文案里。"
        f"公司及品牌名称只能使用“{BRAND_NAME}”。个人 IP 只能按品牌资料中的姓名和称呼使用，不能创造其他人物身份。"
        "正文 copy 必须接近用户给定的目标字数，允许误差不超过 15%，不要明显短于目标字数。"
        "输出必须是 JSON，不要输出 Markdown 代码块。"
    )
    user = {
        "品牌定位资料": json.loads(brand_prompt_context(include_personal_ip=True)),
        "领域": "长春本地中高端家装、改善型居住、大平层、大宅别墅、全案设计与软装设计",
        "平台": payload.platform,
        "选题": payload.topic,
        "目标字数": payload.word_count,
        "账号人设": payload.persona,
        "语言风格": payload.tone,
        "禁用词": payload.forbidden_words,
        "补充要求": payload.seed,
        "文案框架模式": payload.framework_mode,
        "指定框架ID": payload.framework_id,
        "可用素材片段": context,
        "输出格式": {
            "titles": ["标题1", "标题2", "标题3"],
            "copy": f"正文，约 {payload.word_count} 字，不能明显少于目标字数",
            "tags": ["标签1", "标签2"],
            "risk_notes": ["需要人工确认的风险点"],
        },
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]
