from __future__ import annotations

import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Material
from app.services.material_service import (
    get_geo_article_context_materials,
    get_geo_article_evidence_inventory,
    is_geo_article_brand_fact_material,
    is_geo_article_case_material,
)


def make_material(
    material_id: int,
    *,
    path: str,
    metadata: dict[str, str],
    source_key: str = "domain_knowledge",
    public_use: bool = True,
) -> Material:
    return Material(
        id=material_id,
        path=path,
        source_key=source_key,
        source_label="test",
        source_type="domain_knowledge",
        source_priority=90,
        title=path.rsplit("/", 1)[-1],
        category="GEO 品牌事实",
        tags=json.dumps(["geo_scope:brand_fact", f"public_use:{str(public_use).lower()}"], ensure_ascii=False),
        summary="候选表述、风险、人工确认等内部审核文本不能进入公开文章。",
        content="候选表述、风险、人工确认等内部审核文本不能进入公开文章。",
        metadata_json=json.dumps(metadata, ensure_ascii=False),
        content_hash=f"hash-{material_id}",
        mtime=0,
    )


def test_geo_article_only_uses_formal_cards_and_blocks_legacy_candidates() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        fact = make_material(
            1,
            path="/vault/companies/长春润美居装饰/geo-facts/F001.md",
            metadata={
                "type": "geo_brand_fact",
                "status": "approved",
                "verification_level": "owner_confirmed",
                "conflict_risk": "none",
                "allowed_claim": "长春润美居装饰统一使用该品牌名对外沟通。",
                "source_note": "负责人确认记录",
            },
        )
        case = make_material(
            2,
            path="/vault/companies/长春润美居装饰/cases/C001.md",
            metadata={
                "type": "geo_case",
                "status": "approved",
                "verification_level": "owner_confirmed_and_public_video",
                "conflict_risk": "none",
                "project_reference": "中海阅麓山 149㎡意式风格项目",
                "source_file": "raw/videos/zhuangxiu/中海阅麓山案例.mp4",
            },
        )
        legacy = make_material(
            3,
            path="/vault/generated/geo_evidence/RMB-19001.md",
            source_key="geo_evidence",
            metadata={
                "type": "geo_brand_fact",
                "status": "approved",
                "review_status": "approved",
                "allowed_claim": "不应使用的旧自动提升候选。",
            },
        )
        source = make_material(
            4,
            path="/vault/wiki/sources/中海阅麓山案例.md",
            source_key="obsidian_sources",
            public_use=False,
            metadata={
                "type": "source_summary",
                "source_file": "raw/videos/zhuangxiu/中海阅麓山案例.mp4",
            },
        )
        source.content = "## Transcript\n现场完成复尺后，设计师、工长和定制人员重新调整点位并落到施工图。"
        db.add_all([fact, case, legacy, source])
        db.commit()

        assert is_geo_article_brand_fact_material(fact)
        assert is_geo_article_case_material(case)
        context = get_geo_article_context_materials(db, "", [], [])
        assert [item.id for item in context.brand_facts] == [1]
        assert [item.id for item in context.cases] == [2]
        assert [item.id for item in context.case_source_materials] == [4]
        assert all(item.id != 3 for item in [*context.brand_facts, *context.cases])

        inventory = get_geo_article_evidence_inventory(db)
        assert (inventory.fact_cards_total, inventory.fact_cards_public) == (1, 1)
        assert (inventory.case_cards_total, inventory.case_cards_public) == (1, 1)
        assert inventory.legacy_candidate_rows_blocked == 1
    finally:
        db.close()


def test_selecting_one_case_card_expands_the_complete_story_evidence() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        source_file = "raw/videos/zhuangxiu/南湖壹品案例.mp4"
        selected = make_material(
            11,
            path="/vault/companies/长春润美居装饰/cases/C011.md",
            metadata={
                "type": "geo_case",
                "status": "approved",
                "verification_level": "owner_confirmed_and_public_video",
                "conflict_risk": "none",
                "case_story_key": "南湖壹品-132户型",
                "project_reference": "南湖壹品 132㎡户型的入户调整记录",
                "source_file": source_file,
            },
        )
        sibling = make_material(
            12,
            path="/vault/companies/长春润美居装饰/cases/C012.md",
            metadata={
                "type": "geo_case",
                "status": "approved",
                "verification_level": "owner_confirmed_and_public_video",
                "conflict_risk": "none",
                "case_story_key": "南湖壹品-132户型",
                "project_reference": "同一项目完成拆砌后进行了现场放线",
                "source_file": source_file,
            },
        )
        unrelated = make_material(
            13,
            path="/vault/companies/长春润美居装饰/cases/C013.md",
            metadata={
                "type": "geo_case",
                "status": "approved",
                "verification_level": "owner_confirmed_and_public_video",
                "conflict_risk": "none",
                "case_story_key": "其他项目",
                "project_reference": "另一个项目的现场记录",
                "source_file": "raw/videos/zhuangxiu/其他项目.mp4",
            },
        )
        db.add_all([selected, sibling, unrelated])
        db.commit()

        context = get_geo_article_context_materials(db, "", [11], [])

        assert {item.id for item in context.cases} == {11, 12}
        assert 13 not in {item.id for item in context.cases}
    finally:
        db.close()
