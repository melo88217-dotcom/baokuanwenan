from __future__ import annotations

import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Material
from app.services.brand_fact_triage_service import (
    AUTO_APPROVAL_RULE,
    OWNED_BRAND_NAME,
    approve_brand_fact_review_batch,
    apply_company_source_content_triage,
    apply_owned_directory_company_attribution,
    apply_owned_service_action_attribution,
    apply_strong_company_attribution,
    auto_approve_high_confidence_brand_facts,
    build_brand_fact_review_batches,
    build_brand_fact_review_sample,
    build_brand_fact_triage_report,
    demote_legacy_auto_promoted_company_source_facts,
    promote_owner_authorized_company_source_facts,
)


def make_candidate(
    content: str,
    title: str = "待审核品牌候选",
    source_file: str = "raw/videos/zhuangxiu/润美居官方账号/案例.mp4",
) -> Material:
    return Material(
        path=f"generated/geo_evidence/{title}-{abs(hash(content))}.md",
        source_key="geo_evidence",
        source_label="GEO 审核证据",
        source_type="geo_evidence",
        title=title,
        category="装修知识",
        tags=json.dumps(["geo_scope:brand_candidate", "public_use:false"], ensure_ascii=False),
        summary="",
        content=content,
        metadata_json=json.dumps(
            {
                "derived_geo_evidence": "true",
                "suggested_scope": "brand_fact",
                "review_status": "pending",
                "source_file": source_file,
            },
            ensure_ascii=False,
        ),
        content_hash="a" * 64,
    )


def test_triage_is_advisory_and_strictly_dedupes_exact_claims() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        source_only = make_candidate(
            "- **候选表述**：来源文件名将账号标记为“润美居”。\n"
            "- **原文证据**：`source_file: raw/videos/zhuangxiu/润美居/案例.mp4`\n"
            "- **风险**：文件路径不能直接证明品牌关系。"
        )
        direct_brand = make_candidate(
            "- **候选表述**：润美居团队完成了该户的量房和方案沟通。\n"
            "- **原文证据**：“润美居今天先来量房，方案明天和您沟通。”\n"
            "- **风险**：已保留原话和服务动作。",
            "直接品牌服务",
        )
        general_knowledge = make_candidate(
            "- **候选表述**：量房前应该先确认家庭成员和收纳需求。\n"
            "- **原文证据**：“先把家里几口人和收纳说清楚。”\n"
            "- **风险**：不涉及品牌归属。",
            "通用量房建议",
        )
        duplicate = make_candidate(
            "- **候选表述**：量房前应该先确认家庭成员和收纳需求。\n"
            "- **原文证据**：“先把家里几口人和收纳说清楚。”\n"
            "- **风险**：不涉及品牌归属。",
            "通用量房建议副本",
        )
        db.add_all([source_only, direct_brand, general_knowledge, duplicate])
        db.commit()
        before = {item.id: (item.metadata_json, item.tags) for item in (source_only, direct_brand, general_knowledge, duplicate)}

        report = build_brand_fact_triage_report(db)

        by_id = {item.material_id: item for item in report.items}
        assert by_id[source_only.id].recommendation == "recommend_reject"
        assert by_id[direct_brand.id].recommendation == "recommend_brand_review"
        assert by_id[general_knowledge.id].recommendation == "recommend_renovation_knowledge"
        assert len(report.strict_duplicate_clusters) == 1
        assert report.strict_duplicate_clusters[0].material_ids == [general_knowledge.id, duplicate.id]
        assert {item.id: (item.metadata_json, item.tags) for item in (source_only, direct_brand, general_knowledge, duplicate)} == before
    finally:
        db.close()


def test_strong_company_subject_is_attributed_but_never_auto_approved() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        candidate = make_candidate(
            "- **候选表述**：我们公司会在量房后安排方案沟通。\n"
            "- **原文证据**：“我们公司量完房，明天把方案给您讲清楚。”\n"
            "- **风险**：尚未进入人工审核。",
            "我公司量房流程",
        )
        db.add(candidate)
        db.commit()

        result = apply_strong_company_attribution(db)
        db.commit()
        refreshed = db.get(Material, candidate.id)
        assert refreshed is not None
        metadata = json.loads(refreshed.metadata_json)
        assert result.attributed == 1
        assert metadata["brand_attribution"] == OWNED_BRAND_NAME
        assert metadata["brand_attribution_phrase"] == "我们公司"
        assert metadata["review_status"] == "pending"
        assert "public_use:false" in json.loads(refreshed.tags)

        report = build_brand_fact_triage_report(db)
        item = next(item for item in report.items if item.material_id == candidate.id)
        assert item.recommendation == "recommend_brand_review"
        assert item.brand_attribution == OWNED_BRAND_NAME
    finally:
        db.close()


def test_owned_directory_rule_uses_one_company_label_and_splits_by_content() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        service_fact = make_candidate(
            "- **候选表述**：团队完成量房后，会根据家庭成员需求安排方案沟通。\n"
            "- **原文证据**：‘今天先量房，方案明天和您沟通。’\n"
            "- **风险**：已保留原话和服务动作。",
            "目录来源量房服务",
            "D:/codex/Obsidian-Wiki/raw/videos/zhuangxiu/未命名账号/量房.mp4",
        )
        general_knowledge = make_candidate(
            "- **候选表述**：设计前应该先梳理常住人口、动线和收纳需求。\n"
            "- **原文证据**：‘先把家里住几个人和收纳说清楚。’\n"
            "- **风险**：仅作通用装修建议。",
            "目录来源通用知识",
            "D:/codex/Obsidian-Wiki/raw/videos/zhuangxiu/未命名账号/需求规划.mp4",
        )
        db.add_all([service_fact, general_knowledge])
        db.commit()

        result = apply_owned_directory_company_attribution(db)
        db.commit()

        assert result.scanned == 2
        assert result.attributed == 2
        refreshed = [db.get(Material, item.id) for item in (service_fact, general_knowledge)]
        assert all(item is not None for item in refreshed)
        assert all(json.loads(item.metadata_json)["brand_attribution"] == OWNED_BRAND_NAME for item in refreshed)
        assert all(json.loads(item.metadata_json)["brand_display_name"] == "长春润美居装饰团队" for item in refreshed)
        assert all(json.loads(item.metadata_json)["review_status"] == "pending" for item in refreshed)

        recommendations = {
            item.title: item.recommendation
            for item in build_brand_fact_triage_report(db).items
        }
        assert recommendations[service_fact.title] == "recommend_brand_review"
        assert recommendations[general_knowledge.title] == "recommend_renovation_knowledge"
    finally:
        db.close()


def test_company_source_content_triage_routes_knowledge_but_never_publishes() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        service_fact = make_candidate(
            "- **候选表述**：团队完成量房后，会根据家庭成员需求安排方案沟通。\n"
            "- **原文证据**：‘今天先量房，方案明天和您沟通。’\n"
            "- **风险**：已保留原话和服务动作。",
            "自动分流量房服务",
            "raw/videos/zhuangxiu/未命名账号/量房.mp4",
        )
        general_knowledge = make_candidate(
            "- **候选表述**：设计前应该先梳理常住人口、动线和收纳需求。\n"
            "- **原文证据**：‘先把家里住几个人和收纳说清楚。’\n"
            "- **风险**：仅作通用装修建议。",
            "自动分流通用知识",
            "raw/videos/zhuangxiu/未命名账号/需求规划.mp4",
        )
        db.add_all([service_fact, general_knowledge])
        db.commit()

        apply_owned_directory_company_attribution(db)
        result = apply_company_source_content_triage(db)
        db.commit()

        assert result.scanned == 2
        assert result.brand_review == 1
        assert result.knowledge_review == 1
        service = db.get(Material, service_fact.id)
        knowledge = db.get(Material, general_knowledge.id)
        assert service is not None and knowledge is not None
        service_meta = json.loads(service.metadata_json)
        knowledge_meta = json.loads(knowledge.metadata_json)
        assert service_meta["triage_recommendation"] == "recommend_brand_review"
        assert knowledge_meta["triage_recommendation"] == "recommend_renovation_knowledge"
        assert knowledge_meta["suggested_scope"] == "renovation_knowledge"
        assert "geo_scope:pending" in json.loads(knowledge.tags)
        assert service_meta["review_status"] == knowledge_meta["review_status"] == "pending"
        assert "public_use:false" in json.loads(service.tags)
        assert "public_use:false" in json.loads(knowledge.tags)
    finally:
        db.close()


def test_owner_authorized_promotion_is_disabled_for_raw_company_content() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        service_fact = make_candidate(
            "- **候选表述**：团队完成量房后，会根据家庭成员需求安排方案沟通。\n"
            "- **原文证据**：‘今天先量房，方案明天和您沟通。’\n"
            "- **风险**：已保留原话和服务动作。",
            "批量服务事实",
            "raw/videos/zhuangxiu/未命名账号/量房.mp4",
        )
        topic_fact = make_candidate(
            "- **候选表述**：设计前应该先梳理常住人口、动线和收纳需求。\n"
            "- **原文证据**：‘先把家里住几个人和收纳说清楚。’\n"
            "- **风险**：仅作通用装修建议。",
            "批量内容主题",
            "raw/videos/zhuangxiu/未命名账号/需求规划.mp4",
        )
        high_risk = make_candidate(
            "- **候选表述**：装修报价可以保证没有增项。\n"
            "- **原文证据**：‘这个报价保证不增项。’\n"
            "- **风险**：包含承诺。",
            "批量高风险",
            "raw/videos/zhuangxiu/未命名账号/报价.mp4",
        )
        db.add_all([service_fact, topic_fact, high_risk])
        db.commit()

        apply_owned_directory_company_attribution(db)
        result = promote_owner_authorized_company_source_facts(db)
        db.commit()

        assert result.scanned == 0
        assert result.promoted == 0
        assert result.rejected_high_risk == 0
        service = db.get(Material, service_fact.id)
        topic = db.get(Material, topic_fact.id)
        rejected = db.get(Material, high_risk.id)
        assert service is not None and topic is not None and rejected is not None
        service_meta = json.loads(service.metadata_json)
        topic_meta = json.loads(topic.metadata_json)
        rejected_meta = json.loads(rejected.metadata_json)
        assert service_meta.get("brand_fact_kind") is None
        assert topic_meta.get("brand_fact_kind") is None
        assert "public_use:false" in json.loads(service.tags)
        assert "public_use:false" in json.loads(topic.tags)
        assert rejected_meta.get("batch_decision") is None
        assert rejected_meta.get("review_status") != "rejected"
        assert "public_use:false" in json.loads(rejected.tags)
    finally:
        db.close()


def test_legacy_raw_public_evidence_is_demoted_to_a_candidate() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        candidate = make_candidate("- **候选表述**：一条旧转写候选。")
        candidate.tags = json.dumps(["geo_scope:brand_fact", "public_use:true"], ensure_ascii=False)
        metadata = json.loads(candidate.metadata_json)
        metadata["review_status"] = "approved"
        metadata["source_review_status"] = "pending"
        candidate.metadata_json = json.dumps(metadata, ensure_ascii=False)
        db.add(candidate)
        db.commit()

        result = demote_legacy_auto_promoted_company_source_facts(db)
        db.commit()

        refreshed = db.get(Material, candidate.id)
        assert result.scanned == result.demoted == 1
        assert refreshed is not None
        assert "geo_scope:brand_candidate" in json.loads(refreshed.tags)
        assert "public_use:false" in json.loads(refreshed.tags)
        assert json.loads(refreshed.metadata_json)["review_status"] == "pending"
    finally:
        db.close()


def test_review_sample_is_deterministic_and_source_balanced() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        content = (
            "- **候选表述**：润美居团队完成了该户的量房和方案沟通。\n"
            "- **原文证据**：“润美居今天先来量房，方案明天和您沟通。”\n"
            "- **风险**：已保留原话和服务动作。"
        )
        db.add_all(
            [
                make_candidate(content, f"来源 A {index}", "raw/videos/zhuangxiu/润美居/A.mp4")
                for index in range(3)
            ]
            + [
                make_candidate(content, "来源 B", "raw/videos/zhuangxiu/润美居/B.mp4"),
                make_candidate(content, "来源 C", "raw/videos/zhuangxiu/润美居/C.mp4"),
            ]
        )
        attributed = make_candidate(
            "- **候选表述**：我们公司会在量房后安排方案沟通。\n"
            "- **原文证据**：“我们公司量完房，明天把方案给您讲清楚。”\n"
            "- **风险**：尚未进入人工审核。",
            "强主体词来源",
            "raw/videos/zhuangxiu/润美居/强主体词.mp4",
        )
        db.add(attributed)
        db.commit()
        apply_strong_company_attribution(db)
        db.commit()

        first = build_brand_fact_review_sample(db, size=4, seed=7)
        second = build_brand_fact_review_sample(db, size=4, seed=7)

        assert [item.material_id for item in first] == [item.material_id for item in second]
        assert len({item.source_file for item in first}) == 4
        assert first[0].brand_attribution == OWNED_BRAND_NAME
        assert all(item.reviewer_decision == "" for item in first)
    finally:
        db.close()


def test_brand_fact_review_batch_requires_explicit_approval() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        content = (
            "- **候选表述**：润美居团队完成了该户的量房和方案沟通。\n"
            "- **原文证据**：“润美居今天先来量房，方案明天和您沟通。”\n"
            "- **风险**：已保留原话和服务动作。"
        )
        candidates = [make_candidate(content, f"批量审核候选 {index}") for index in range(12)]
        db.add_all(candidates)
        db.commit()

        batches = build_brand_fact_review_batches(db, batch_size=10)

        assert [batch.item_count for batch in batches] == [10, 2]
        assert all(json.loads(item.metadata_json)["review_status"] == "pending" for item in candidates)

        approved = approve_brand_fact_review_batch(db, batches[0].batch_id)

        assert approved.item_count == 10
        refreshed = [db.get(Material, item.id) for item in candidates]
        assert sum(json.loads(item.metadata_json)["review_status"] == "approved" for item in refreshed if item) == 10
        assert sum("public_use:true" in json.loads(item.tags) for item in refreshed if item) == 10
        assert len(build_brand_fact_review_batches(db, batch_size=10)) == 1
    finally:
        db.close()


def test_auto_approval_only_allows_low_risk_owned_brand_facts() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        direct = make_candidate(
            "- **候选表述**：润美居团队完成了量房和方案沟通。\n"
            "- **原文证据**：“润美居今天先来量房，方案明天和您沟通。”\n"
            "- **风险**：已保留原话和服务动作。",
            "直接品牌低风险",
        )
        strong_subject = make_candidate(
            "- **候选表述**：我们公司会在量房后安排方案沟通。\n"
            "- **原文证据**：“我们公司量完房，明天把方案给您讲清楚。”\n"
            "- **风险**：尚未进入人工审核。",
            "强主体词低风险",
        )
        price_risk = make_candidate(
            "- **候选表述**：润美居报价十万元完成全屋装修。\n"
            "- **原文证据**：“润美居这套报价十万元。”\n"
            "- **风险**：报价需要人工确认。",
            "报价风险",
        )
        no_action = make_candidate(
            "- **候选表述**：润美居重视客户体验。\n"
            "- **原文证据**：“润美居重视客户体验。”\n"
            "- **风险**：已保留原话。",
            "无服务动作",
        )
        db.add_all([direct, strong_subject, price_risk, no_action])
        db.commit()
        apply_strong_company_attribution(db)
        db.commit()

        result = auto_approve_high_confidence_brand_facts(db)
        rows = [db.get(Material, item.id) for item in (direct, strong_subject, price_risk, no_action)]

        assert result.approved == 2
        assert all(item is not None for item in rows)
        assert json.loads(rows[0].metadata_json)["auto_approval_rule"] == AUTO_APPROVAL_RULE
        assert json.loads(rows[1].metadata_json)["review_status"] == "approved"
        assert "public_use:true" in json.loads(rows[0].tags)
        assert json.loads(rows[2].metadata_json)["review_status"] == "pending"
        assert json.loads(rows[3].metadata_json)["review_status"] == "pending"
    finally:
        db.close()


def test_owned_service_action_without_brand_name_is_auto_approved_when_low_risk() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    db = TestingSession()
    try:
        unbranded = make_candidate(
            "- **候选表述**：团队完成了该户的量房和方案沟通。\n"
            "- **原文证据**：“今天先来量房，方案明天和您沟通。”\n"
            "- **风险**：已保留原话和服务动作。",
            "无品牌名的量房服务",
        )
        high_risk = make_candidate(
            "- **候选表述**：团队报价十万元完成全屋装修。\n"
            "- **原文证据**：“这套报价十万元。”\n"
            "- **风险**：报价需要人工确认。",
            "无品牌名的报价",
        )
        outside_scope = make_candidate(
            "- **候选表述**：团队完成了该户的量房和方案沟通。\n"
            "- **原文证据**：“今天先来量房，方案明天和您沟通。”\n"
            "- **风险**：已保留原话和服务动作。",
            "外部来源量房",
            "raw/videos/other/案例.mp4",
        )
        db.add_all([unbranded, high_risk, outside_scope])
        db.commit()

        attribution = apply_owned_service_action_attribution(db)
        db.commit()
        approval = auto_approve_high_confidence_brand_facts(db)
        rows = [db.get(Material, item.id) for item in (unbranded, high_risk, outside_scope)]

        assert attribution.attributed == 2
        assert approval.approved == 1
        assert json.loads(rows[0].metadata_json)["brand_attribution"] == OWNED_BRAND_NAME
        assert json.loads(rows[0].metadata_json)["review_status"] == "approved"
        assert json.loads(rows[1].metadata_json)["review_status"] == "pending"
        assert json.loads(rows[2].metadata_json)["review_status"] == "pending"
    finally:
        db.close()
