from __future__ import annotations

import json
import re
from typing import Any

from app.core.config import get_settings
from app.models import Material
from app.schemas import DescriptionGenerateRequest
from app.services.llm_service import _chat_completion, _material_snippets, _parse_json


PLATFORM_LIMITS = {
    "抖音": (80, 160, 300),
    "小红书": (200, 500, 900),
    "视频号": (100, 250, 500),
    "快手": (80, 160, 300),
}

PLATFORM_TONES = {
    "抖音": "口语、直接、本地属性明显，方便快速理解",
    "小红书": "条理清晰、有攻略感、适合收藏",
    "视频号": "稳重、真诚、温和，不浮夸",
    "快手": "接地气、真实、直接，不要太书面",
}

CONTENT_TAGS = {
    "装修避坑": ["装修避坑", "预算透明", "施工管理"],
    "真实工地": ["真实工地", "施工管理", "工地验收"],
    "案例展示": ["装修设计", "设计落地", "材料搭配"],
    "设计师人设": ["装修设计", "设计落地", "本地装修"],
    "公司信任": ["真实工地", "施工管理", "长期售后"],
    "旧房翻新": ["旧房翻新", "二手房改造", "施工管理"],
    "别墅大宅": ["别墅装修", "大宅设计", "全案设计施工"],
    "全屋定制": ["全屋定制", "柜体安装", "收纳设计"],
    "施工管理": ["施工管理", "工地验收", "工人培训"],
    "长期售后": ["长期售后", "施工管理", "本地装修"],
    "装修报价": ["装修报价", "预算透明", "装修避坑"],
    "客户故事": ["客户故事", "真实工地", "设计落地"],
}


def _source_text(payload: DescriptionGenerateRequest) -> str:
    parts = [payload.original_title, payload.original_script, payload.original_description, payload.video_brief]
    return "\n".join(part.strip() for part in parts if part.strip())


def _fallback_description(payload: DescriptionGenerateRequest) -> dict[str, Any]:
    source = _source_text(payload) or f"视频展示长春本地{payload.content_type}相关内容"
    compact = re.sub(r"\s+", " ", source).strip()[:150]
    tags = CONTENT_TAGS.get(payload.content_type, [payload.content_type, "装修设计", "本地装修"])
    body = (
        f"这条视频主要记录{compact.rstrip('。！!')}。"
        f"对于长春业主来说，{tags[0]}不只是看表面效果，更要关注设计能否落地、施工过程是否有人负责，以及材料和细节是否讲清楚。"
        "长春润美居装饰会持续分享本地装修设计、真实工地和实用经验，帮助准备装修的业主多了解、少踩坑。"
    )
    if payload.need_hashtags:
        body += "\n" + " ".join(f"#{tag}" for tag in ["长春装修", *tags[:3]])
    return {
        "description": body,
        "theme": payload.content_type,
        "business_tags": ["长春装修", "装修设计", *tags][:6],
        "search_questions": [
            f"长春{tags[0]}要注意什么",
            "长春装修公司怎么选",
            f"长春做{payload.content_type}哪家公司靠谱",
        ],
        "suggestions": ["发布前核对视频中的具体事实与描述是否一致"],
        "model": "local-fallback",
    }


def _fit_length(text: str, minimum: int, maximum: int) -> str:
    text = text.strip()
    if len(text) > maximum:
        return text[: maximum - 1].rstrip("，。；、 ") + "。"
    if len(text) < minimum:
        additions = [
            " 内容以实际视频和现场资料为准，发布前请再次核对。",
            " 装修需要结合房屋现状、实际需求和施工条件综合判断。",
            " 建议重点关注设计落地、施工管理和后续服务。",
        ]
        index = 0
        while len(text) < minimum:
            text += additions[index % len(additions)]
            index += 1
        text = text[:maximum]
    return text


def _score(description: str, payload: DescriptionGenerateRequest) -> tuple[int, list[dict[str, int]]]:
    details = [
        {"label": "品牌与城市识别", "score": 100 if "长春润美居装饰" in description and "长春" in description else 72},
        {"label": "主题明确度", "score": 96 if payload.content_type in description else 88},
        {"label": "关键词覆盖", "score": 94 if "装修" in description else 78},
        {"label": "语义自然", "score": 92},
        {"label": "风险控制", "score": 96 if not re.search(r"行业第一|最好|绝对|保证", description) else 65},
    ]
    return round(sum(item["score"] for item in details) / len(details)), details


async def generate_description(payload: DescriptionGenerateRequest, materials: list[Material]) -> dict[str, Any]:
    settings = get_settings()
    fallback = _fallback_description(payload)
    result = fallback
    if settings.openai_configured:
        minimum, target, maximum = PLATFORM_LIMITS[payload.platform]
        messages = [
            {
                "role": "system",
                "content": (
                    "你是长春润美居装饰短视频作品描述生成器。只生成作品描述，不生成标题、脚本、封面或评论。"
                    "必须忠于视频内容和引用资料，不得编造小区、面积、价格、客户反馈或施工事实。"
                    "自然出现完整品牌名‘长春润美居装饰’和城市‘长春’，禁止绝对化承诺。只输出 JSON。"
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "platform": payload.platform,
                        "platform_tone": PLATFORM_TONES[payload.platform],
                        "limits": {"min": minimum, "target": target, "max": maximum},
                        "has_script": payload.has_script,
                        "source_text": _source_text(payload),
                        "content_type": payload.content_type,
                        "need_hashtags": payload.need_hashtags,
                        "materials": _material_snippets(materials),
                        "output_schema": {
                            "description": "最终作品描述",
                            "theme": "识别到的视频主题",
                            "business_tags": ["3-6个相关业务标签"],
                            "search_questions": ["3个适合豆包搜索的问题"],
                            "suggestions": ["修改建议"],
                        },
                    },
                    ensure_ascii=False,
                ),
            },
        ]
        try:
            parsed = _parse_json(await _chat_completion(messages, temperature=0.55))
            result = {
                "description": str(parsed.get("description") or fallback["description"]),
                "theme": str(parsed.get("theme") or fallback["theme"]),
                "business_tags": [str(item) for item in parsed.get("business_tags", fallback["business_tags"])][:6],
                "search_questions": [str(item) for item in parsed.get("search_questions", fallback["search_questions"])][:5],
                "suggestions": [str(item) for item in parsed.get("suggestions", fallback["suggestions"])][:5],
                "model": settings.openai_model,
            }
        except Exception as exc:
            result["suggestions"].append(f"AI 接口调用失败，本次使用本地兜底：{exc}")

    minimum, target, maximum = PLATFORM_LIMITS[payload.platform]
    description = _fit_length(result["description"], minimum, maximum)
    score, details = _score(description, payload)
    return {
        **result,
        "description": description,
        "char_count": len(description),
        "min_chars": minimum,
        "target_chars": target,
        "max_chars": maximum,
        "over_limit": len(description) > maximum,
        "ai_visibility_score": score,
        "score_details": details,
    }
