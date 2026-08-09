from __future__ import annotations

import json

from app.models import Material
from app.services.case_story_service import build_case_story_dossiers


def make_material(
    material_id: int,
    title: str,
    metadata: dict,
    *,
    content: str = "",
) -> Material:
    return Material(
        id=material_id,
        path=f"D:/vault/{material_id}.md",
        source_key="domain_knowledge",
        source_label="test",
        source_type="domain_knowledge",
        source_priority=100,
        title=title,
        category="GEO 案例证据",
        tags=json.dumps(["geo_scope:brand_fact", "public_use:true"], ensure_ascii=False),
        summary=content,
        content=content,
        metadata_json=json.dumps(metadata, ensure_ascii=False),
        content_hash=f"hash-{material_id}",
        mtime=0,
    )


def test_case_story_dossier_groups_evidence_across_sources_by_story_key() -> None:
    first_source = "raw/videos/zhuangxiu/南湖壹品132户型讲解.mp4"
    second_source = "raw/videos/zhuangxiu/南湖壹品132户型放线.mp4"
    first = make_material(
        101,
        "南湖壹品132户型原始问题",
        {
            "type": "geo_case",
            "case_story_key": "南湖壹品-132户型",
            "project_reference": "南湖壹品132户型",
            "project_status": "施工中",
            "original_condition": "入户空间较小，进门面对整墙。",
            "core_conflict": "入户收纳、通行动线和墙体调整需要同时处理。",
            "source_file": first_source,
        },
    )
    second = make_material(
        102,
        "南湖壹品132户型现场放线",
        {
            "type": "geo_case",
            "case_story_key": "南湖壹品-132户型",
            "project_reference": "南湖壹品132户型",
            "design_reasoning": "先用实景放线检查门洞、柜体和通道能否同时成立。",
            "construction_actions": "现场完成拆砌和实景放线。",
            "visible_result": "公开视频能够证明项目已推进到拆砌和放线阶段。",
            "reader_takeaway": "施工中的工地更适合观察设计是否真正落到现场尺寸。",
            "source_file": second_source,
        },
    )
    source_one = make_material(
        201,
        "南湖壹品132户型讲解",
        {"type": "source_summary", "source_file": first_source},
        content="## Transcript\n设计师先分析入户空间、墙体位置和主卫尺度，再讨论调整顺序。",
    )
    source_two = make_material(
        202,
        "南湖壹品132户型放线",
        {"type": "source_summary", "source_file": second_source},
        content="## Transcript\n拆砌完成后，现场通过实景放线复核柜体、门洞和通行动线。",
    )

    dossiers = build_case_story_dossiers([first, second], [source_one, source_two])

    assert len(dossiers) == 1
    dossier = dossiers[0]
    assert dossier.story_key == "南湖壹品-132户型"
    assert dossier.evidence_material_ids == (101, 102)
    assert dossier.source_files == (first_source, second_source)
    assert dossier.original_condition == "入户空间较小，进门面对整墙"
    assert dossier.construction_actions == "现场完成拆砌和实景放线"
    assert "实景放线复核" in dossier.source_story_material
    assert dossier.completeness_score >= 8
    assert dossier.is_article_ready is True
