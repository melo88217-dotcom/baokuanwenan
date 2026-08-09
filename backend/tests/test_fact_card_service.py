from __future__ import annotations

import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Material
from app.services.fact_card_service import (
    FormalFactCardError,
    approve_formal_evidence_card,
    create_formal_fact_card,
    list_formal_evidence_cards,
    list_formal_fact_candidates,
)


def make_material(
    material_id: int,
    *,
    path: str,
    metadata: dict[str, object],
    tags: list[str],
    source_key: str = "domain_knowledge",
    content: str = "",
) -> Material:
    return Material(
        id=material_id,
        path=path,
        source_key=source_key,
        source_label="test",
        source_type="domain_knowledge",
        source_priority=90,
        title=path.rsplit("/", 1)[-1].removesuffix(".md"),
        category="GEO 品牌事实",
        tags=json.dumps(tags, ensure_ascii=False),
        summary="测试资料",
        content=content or "测试资料",
        metadata_json=json.dumps(metadata, ensure_ascii=False),
        content_hash=f"aa{material_id}",
        mtime=0,
    )


def test_lists_public_and_blocked_formal_cards() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        public = make_material(
            1,
            path="/vault/companies/长春润美居装饰/geo-facts/F001-服务流程.md",
            tags=["geo_scope:brand_fact", "public_use:true"],
            metadata={
                "type": "geo_brand_fact",
                "status": "approved",
                "verification_level": "owner_confirmed",
                "conflict_risk": "none",
                "allowed_claim": "长春润美居装饰会在施工前进行现场交底。",
                "source_note": "负责人确认记录",
            },
        )
        blocked = make_material(
            2,
            path="/vault/companies/长春润美居装饰/geo-facts/F002-服务承诺候选.md",
            tags=["geo_scope:brand_fact", "public_use:false"],
            metadata={
                "type": "geo_brand_fact_candidate",
                "status": "scope_definition_required",
                "review_reason": "需要补齐服务时限的适用范围。",
                "required_clarification": "补充起算点和夜间规则。",
            },
        )
        db.add_all([public, blocked])
        db.commit()

        assert [item.card_id for item in list_formal_evidence_cards(db, public_status="public")] == ["F001"]
        blocked_cards = list_formal_evidence_cards(db, public_status="blocked")
        assert [item.card_id for item in blocked_cards] == ["F002"]
        assert blocked_cards[0].review_reason == "需要补齐服务时限的适用范围。"
    finally:
        db.close()


def test_creates_formal_card_only_from_confirmed_brand_candidate(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        candidate = make_material(
            10,
            path="/vault/generated/geo_evidence/RMB-10.md",
            source_key="geo_evidence",
            tags=["geo_scope:brand_candidate", "public_use:false", "suggested_scope:brand_fact", "review_status:pending"],
            metadata={
                "derived_geo_evidence": "true",
                "suggested_scope": "brand_fact",
                "review_status": "pending",
                "source_file": "raw/videos/zhuangxiu/润美居官方账号/施工交底.mp4",
                "brand_attribution": "长春润美居装饰",
                "brand_attribution_rule": "owner_confirmed_zhuangxiu_directory_company_source_v1",
            },
            content="""**候选表述**：润美居团队在施工前会进行现场交底和施工说明。
- **原文证据**：视频中说明施工前先给业主讲清楚施工安排。
- **风险**：需要人工确认后才能公开。""",
        )
        db.add(candidate)
        db.commit()

        created = create_formal_fact_card(
            db,
            source_material_id=candidate.id,
            title="施工前现场交底",
            allowed_claim="长春润美居装饰在施工前会进行现场交底和施工安排说明。",
            evidence_confirmed=True,
            public_permission_confirmed=True,
            no_conflict_confirmed=True,
            target_directory=tmp_path,
        )

        assert created.filename.startswith("F001-")
        text = created.path.read_text(encoding="utf-8")
        assert "type: geo_brand_fact" in text
        assert "public_use: true" in text
        assert "source_candidate_id: 10" in text
        metadata = json.loads(candidate.metadata_json)
        assert metadata["review_status"] == "approved"
        assert "public_use:false" in json.loads(candidate.tags)

        with __import__("pytest").raises(FormalFactCardError):
            create_formal_fact_card(
                db,
                source_material_id=candidate.id,
                title="重复创建",
                allowed_claim="这是一条不应被重复创建的正式事实表述。",
                evidence_confirmed=True,
                public_permission_confirmed=True,
                no_conflict_confirmed=True,
                target_directory=tmp_path,
            )
    finally:
        db.close()


def test_permission_only_card_can_be_reviewed_and_approved(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    card_dir = tmp_path / "geo-facts"
    card_dir.mkdir()
    card_path = card_dir / "F006-工地现场标识自述.md"
    original = """---
type: geo_brand_fact
geo_scope: brand_fact
brand_name: 长春润美居装饰
status: current_public_permission_pending
public_use: false
review_reason: "公开授权尚未填写"
allowed_claim: "资料记载工艺手册包含施工现场标识要求。"
source_file: "raw/工艺手册.pdf"
source_excerpt: "施工现场标明安全用电等区域。"
conflict_risk: none
---

# 工地现场标识自述
"""
    card_path.write_text(original, encoding="utf-8")
    try:
        card = make_material(
            6,
            path=card_path.resolve().as_posix(),
            tags=["geo_scope:brand_fact", "public_use:false"],
            metadata={
                "type": "geo_brand_fact",
                "status": "current_public_permission_pending",
                "public_use": "false",
                "review_reason": "公开授权尚未填写",
                "allowed_claim": "资料记载工艺手册包含施工现场标识要求。",
                "source_file": "raw/工艺手册.pdf",
                "source_excerpt": "施工现场标明安全用电等区域。",
                "conflict_risk": "none",
            },
        )
        db.add(card)
        db.commit()

        updated = approve_formal_evidence_card(
            db,
            material_id=card.id,
            public_statement="资料记载其工艺手册包含施工现场标识与分区要求。",
            resolution_note="",
            evidence_note="",
            clarification_note="",
            evidence_confirmed=True,
            public_permission_confirmed=True,
            no_conflict_confirmed=True,
            vault_root=tmp_path,
        )

        text = card_path.read_text(encoding="utf-8")
        assert updated.original_text == original
        assert "status: approved" in text
        assert "public_use: true" in text
        assert "verification_level: owner_confirmed" in text
        assert 'resolved_from_status: "current_public_permission_pending"' in text
        assert "## 复审通过记录" in text
    finally:
        db.close()


def test_review_requires_new_evidence_when_card_marks_evidence_missing(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    card_dir = tmp_path / "geo-facts"
    card_dir.mkdir()
    card_path = card_dir / "F021-资质候选.md"
    card_path.write_text("---\ntype: geo_brand_fact_candidate\nstatus: owner_confirmed_evidence_required\npublic_use: false\n---\n", encoding="utf-8")
    try:
        card = make_material(
            21,
            path=card_path.resolve().as_posix(),
            tags=["geo_scope:brand_fact", "public_use:false"],
            metadata={
                "type": "geo_brand_fact_candidate",
                "status": "owner_confirmed_evidence_required",
                "public_use": "false",
                "candidate_claim": "负责人确认公司具有当前有效的装修施工资质。",
                "source_note": "负责人确认记录",
                "required_evidence": "证书编号、发证机关和有效期",
                "conflict_risk": "evidence_missing",
            },
        )
        db.add(card)
        db.commit()

        with __import__("pytest").raises(FormalFactCardError, match="仍缺证据"):
            approve_formal_evidence_card(
                db,
                material_id=card.id,
                public_statement="公司持有当前有效的建筑装修装饰工程专业承包资质。",
                resolution_note="已取得并核对当前有效的资质证书信息。",
                evidence_note="",
                clarification_note="",
                evidence_confirmed=True,
                public_permission_confirmed=True,
                no_conflict_confirmed=True,
                vault_root=tmp_path,
            )
    finally:
        db.close()


def test_withdrawn_card_cannot_be_reopened_by_normal_review(tmp_path) -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    try:
        card = make_material(
            14,
            path=(tmp_path / "geo-facts" / "F014-已撤回.md").resolve().as_posix(),
            tags=["geo_scope:brand_fact", "public_use:false"],
            metadata={"type": "geo_brand_fact", "status": "withdrawn", "public_use": "false"},
        )
        db.add(card)
        db.commit()

        with __import__("pytest").raises(FormalFactCardError, match="已被负责人撤回"):
            approve_formal_evidence_card(
                db,
                material_id=card.id,
                public_statement="这条已经撤回的历史口径不能重新开放。",
                resolution_note="尝试重新开放已撤回口径。",
                evidence_note="新增证据说明内容。",
                clarification_note="",
                evidence_confirmed=True,
                public_permission_confirmed=True,
                no_conflict_confirmed=True,
                vault_root=tmp_path,
            )
    finally:
        db.close()
