from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Material
from app.services import fact_candidate_organizer_service as organizer
from app.services.fact_card_service import list_formal_fact_candidates


def make_candidate(material_id: int, claim: str, evidence: str) -> Material:
    metadata = {
        "derived_geo_evidence": "true",
        "suggested_scope": "brand_fact",
        "review_status": "pending",
        "source_file": f"raw/videos/zhuangxiu/润美居官方账号/视频{material_id}.mp4",
        "brand_attribution": "长春润美居装饰",
        "brand_attribution_rule": "owner_confirmed_zhuangxiu_directory_company_source_v1",
    }
    return Material(
        id=material_id,
        path=f"/vault/generated/geo_evidence/RMB-{material_id}.md",
        source_key="geo_evidence",
        source_label="test",
        source_type="domain_knowledge",
        source_priority=90,
        title=claim,
        category="GEO 品牌候选",
        tags=json.dumps(
            ["geo_scope:brand_candidate", "public_use:false", "suggested_scope:brand_fact", "review_status:pending"],
            ensure_ascii=False,
        ),
        summary=claim,
        content=f"- **候选表述**：{claim}\n- **原文证据**：{evidence}\n- **风险**：需要人工确认后才能公开。",
        metadata_json=json.dumps(metadata, ensure_ascii=False),
        content_hash=f"hash-{material_id}",
        mtime=0,
    )


def test_ai_organizer_only_writes_review_metadata_and_collapses_groups(monkeypatch) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        first = make_candidate(101, "团队会在施工现场进行巡检并记录问题。", "视频中说：‘到工地巡检，把发现的问题记下来。’")
        second = make_candidate(102, "项目施工期间会检查现场细节。", "视频中说：‘现场细节都要逐项检查。’")
        db.add_all([first, second])
        db.commit()
        original_tags = {first.id: first.tags, second.id: second.tags}

        monkeypatch.setattr(
            organizer,
            "get_settings",
            lambda: SimpleNamespace(openai_configured=True, openai_model="test-model", max_context_chars=12000),
        )

        async def fake_chat_completion(messages, temperature, **kwargs):
            assert temperature == 0.1
            assert kwargs["timeout_seconds"] == 120
            assert kwargs["model"] == "test-model"
            assert "不会自动公开" not in messages[-1]["content"]
            return json.dumps(
                {
                    "items": [
                        {
                            "id": 101,
                            "decision": "new_fact_draft",
                            "group_key": "施工巡检记录",
                            "covered_card_id": "",
                            "draft_title": "施工现场巡检记录",
                            "draft_claim": "资料显示团队会在施工现场巡检并记录发现的问题。",
                            "evidence_summary": "视频记录了到场巡检和问题记录。",
                            "reason": "有直接服务动作和原文证据。",
                            "confidence": 91,
                        },
                        {
                            "id": 102,
                            "decision": "new_fact_draft",
                            "group_key": "施工巡检记录",
                            "covered_card_id": "",
                            "draft_title": "施工现场细节检查",
                            "draft_claim": "资料显示团队会检查施工现场细节。",
                            "evidence_summary": "视频提到逐项检查现场细节。",
                            "reason": "与施工巡检属于同类事实。",
                            "confidence": 88,
                        },
                    ]
                },
                ensure_ascii=False,
            )

        monkeypatch.setattr(organizer, "_chat_completion", fake_chat_completion)
        result = asyncio.run(organizer.organize_candidate_batch(db, batch_size=10))

        assert result.processed == 2
        assert result.remaining == 0
        assert result.summary.human_review_group_total == 1
        for material in (db.get(Material, 101), db.get(Material, 102)):
            assert material is not None
            metadata = json.loads(material.metadata_json)
            assert metadata["ai_decision"] == "new_fact_draft"
            assert metadata["review_status"] == "pending"
            assert material.tags == original_tags[material.id]
            assert "public_use:true" not in material.tags

        candidates, total, _, _, _, summary = list_formal_fact_candidates(
            db,
            organization="new_fact_draft",
            collapse_ai_groups=True,
            limit=30,
        )
        assert total == 1
        assert len(candidates) == 1
        assert candidates[0].ai_group_count == 2
        assert summary.organized == 2
    finally:
        db.close()


def test_rate_limit_uses_source_bound_fallback_without_inventing_claims(monkeypatch) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        candidate = make_candidate(
            201,
            "该项目进行了现场交底并记录施工问题。",
            "视频中说：‘今天在现场做交底，发现的问题逐项记下来。’",
        )
        db.add(candidate)
        db.commit()
        monkeypatch.setattr(
            organizer,
            "get_settings",
            lambda: SimpleNamespace(openai_configured=True, openai_model="test-model", max_context_chars=12000),
        )

        async def rate_limited(*args, **kwargs):
            raise RuntimeError("429 Too Many Requests")

        monkeypatch.setattr(organizer, "_chat_completion", rate_limited)
        result = asyncio.run(organizer.organize_candidate_batch(db, batch_size=10))

        assert result.processed == 1
        metadata = json.loads(db.get(Material, 201).metadata_json)
        assert metadata["ai_decision"] == "case_draft"
        assert metadata["ai_model"] == organizer.EVIDENCE_FALLBACK_MODEL
        assert metadata["ai_draft_claim"].endswith("该项目进行了现场交底并记录施工问题。")
        assert "保证" not in metadata["ai_draft_claim"]
    finally:
        db.close()
