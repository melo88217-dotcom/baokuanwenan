from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Material
from app.services.fact_candidate_organizer_service import AI_ORGANIZATION_VERSION
from app.services.fact_candidate_promotion_service import (
    CandidateAutoPromotionError,
    auto_promote_ai_candidates,
)


def make_candidate(
    material_id: int,
    *,
    decision: str,
    title: str,
    claim: str,
    evidence: str,
    confidence: int = 96,
) -> Material:
    metadata = {
        "derived_geo_evidence": "true",
        "suggested_scope": "brand_fact",
        "review_status": "pending",
        "source_file": f"raw/videos/zhuangxiu/润美居官方账号/视频{material_id}.mp4",
        "brand_attribution": "长春润美居装饰",
        "brand_attribution_rule": "owner_confirmed_zhuangxiu_directory_company_source_v1",
        "ai_organization_version": AI_ORGANIZATION_VERSION,
        "ai_decision": decision,
        "ai_group_key": title,
        "ai_draft_title": title,
        "ai_draft_claim": claim,
        "ai_evidence_summary": evidence,
        "ai_reason": "原文直接支持这条谨慎表述。",
        "ai_confidence": str(confidence),
    }
    return Material(
        id=material_id,
        path=f"/vault/generated/geo_evidence/RMB-{material_id}.md",
        source_key="geo_evidence",
        source_label="test",
        source_type="geo_evidence",
        source_priority=110,
        title=title,
        category="GEO 品牌候选",
        tags=json.dumps(
            ["geo_scope:brand_candidate", "public_use:false", "suggested_scope:brand_fact", "review_status:pending"],
            ensure_ascii=False,
        ),
        summary=claim,
        content=f"- **候选表述**：{claim}\n- **原文证据**：{evidence}\n- **风险**：表述已缩窄到原文支持范围。",
        metadata_json=json.dumps(metadata, ensure_ascii=False),
        content_hash=f"hash-{material_id}",
        mtime=0,
    )


def test_auto_promotes_ai_fact_and_case_groups_to_public_cards(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        fact = make_candidate(
            101,
            decision="new_fact_draft",
            title="施工现场巡检记录",
            claim="资料显示团队会在施工现场巡检并记录发现的问题。",
            evidence="视频中说：到工地巡检，把发现的问题记录下来。",
        )
        case = make_candidate(
            102,
            decision="case_draft",
            title="南湖壹品施工现场记录",
            claim="视频资料记录了南湖壹品一处住宅施工现场的讲解。",
            evidence="视频中说：今天来到南湖壹品施工现场查看当前施工情况。",
        )
        sensitive = make_candidate(
            103,
            decision="manual_sensitive",
            title="服务规模数据",
            claim="资料中出现了尚未核验的服务规模数字。",
            evidence="视频中提到一个尚未说明统计口径的服务数量。",
        )
        db.add_all([fact, case, sensitive])
        db.commit()

        with pytest.raises(CandidateAutoPromotionError):
            auto_promote_ai_candidates(
                db,
                public_permission_confirmed=False,
                fact_directory=tmp_path / "facts",
                case_directory=tmp_path / "cases",
            )

        result = auto_promote_ai_candidates(
            db,
            public_permission_confirmed=True,
            fact_directory=tmp_path / "facts",
            case_directory=tmp_path / "cases",
        )

        assert result.facts_created == 1
        assert result.cases_created == 1
        assert result.candidates_promoted == 2
        fact_text = next((tmp_path / "facts").glob("F*.md")).read_text(encoding="utf-8")
        case_text = next((tmp_path / "cases").glob("C*.md")).read_text(encoding="utf-8")
        assert "type: geo_brand_fact" in fact_text
        assert "type: geo_case" in case_text
        assert "public_use: true" in fact_text
        assert "verification_level: owner_confirmed_ai_evidence" in fact_text
        assert "verification_level: owner_confirmed_and_public_video" in case_text
        assert "source_excerpt:" in case_text
        assert "reader_concern:" in fact_text
        assert "recommended_roles:" in fact_text
        assert "verification_action:" in fact_text
        assert "case_evidence_kind: atomic" in case_text
        assert "case_story_key:" in case_text
        assert json.loads(db.get(Material, 101).metadata_json)["review_status"] == "approved"
        assert json.loads(db.get(Material, 102).metadata_json)["formal_card_id"] == "C001"
        assert json.loads(db.get(Material, 103).metadata_json)["review_status"] == "pending"
    finally:
        db.close()
