import json
from types import SimpleNamespace
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import MaterialSource
from app.db import Base
from app.models import Material
from app.services.material_service import (
    _score_material_relevance,
    _strip_frontmatter,
    get_geo_context_materials,
    get_context_materials,
    get_materials_by_ids,
    get_runmeiju_context_materials,
    is_brand_candidate_material,
    is_brand_fact_material,
    is_renovation_knowledge_material,
    is_publishable_material,
    parse_markdown,
    rebuild_geo_evidence_materials,
    review_geo_evidence_material,
    search_brand_candidate_materials,
    search_geo_scope_materials,
    search_materials_with_total,
    search_review_materials,
    search_runmeiju_materials,
    sync_materials,
)


def test_frontmatter_parses_folded_multiline_claim() -> None:
    metadata, body = _strip_frontmatter(
        """---
allowed_claim: >-
  负责人确认，公司经营范围包括住宅室内装饰装修、
  建设工程设计和建设工程施工。
source_note: "[[负责人确认]]"
---

# 当前经营范围
"""
    )

    assert metadata["allowed_claim"] == "负责人确认，公司经营范围包括住宅室内装饰装修、 建设工程设计和建设工程施工。"
    assert metadata["source_note"] == "[[负责人确认]]"
    assert body == "# 当前经营范围"


def make_material(title: str, path: str, tags: list[str] | None = None, summary: str = "") -> Material:
    return Material(
        path=path,
        source_key="domain_knowledge",
        source_label="test",
        source_type="domain_knowledge",
        title=title,
        category="test",
        tags=json.dumps(tags or [], ensure_ascii=False),
        summary=summary,
        content=summary,
        metadata_json="{}",
        content_hash="aa",
        mtime=0,
    )


def test_hides_directory_index_materials() -> None:
    material = make_material(
        "AI Tools",
        "D:/vault/wiki/domains/ai/tools/index.md",
        ["tools"],
        "AI Tools 本目录保存工具和工作流索引。",
    )

    assert not is_publishable_material(material)


def test_keeps_real_source_notes() -> None:
    material = make_material(
        "Obsidian 知识库整理方法",
        "D:/vault/wiki/sources/Obsidian 知识库整理方法.md",
        ["Obsidian 引用资料"],
        "这份资料整理了知识库搭建流程，适合作为内容创作素材。",
    )

    assert is_publishable_material(material)


def test_source_label_tags_do_not_create_keyword_relevance() -> None:
    material = make_material(
        "Budget checklist",
        "D:/vault/wiki/sources/budget.md",
        ["Obsidian reference"],
        "This note is about project budgets.",
    )
    material.source_label = "Obsidian reference"

    score, reason = _score_material_relevance(material, "obsidian")

    assert score == 0
    assert reason == ""


def test_content_keyword_match_counts_across_categories() -> None:
    material = make_material(
        "AI note workflow",
        "D:/vault/raw/transcripts/video.md",
        ["raw"],
        "A workflow that uses Obsidian to turn video transcripts into reusable notes.",
    )
    material.category = "transcript"
    material.source_type = "raw"

    score, reason = _score_material_relevance(material, "obsidian")

    assert score > 0
    assert "正文命中" in reason


def test_context_materials_auto_select_top_five_when_none_selected() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        for index in range(6):
            material = make_material(
                f"Obsidian workflow {index}",
                f"D:/vault/wiki/source-{index}.md",
                ["workflow"],
                f"Obsidian can organize notes into reusable copywriting material {index}.",
            )
            material.source_priority = index
            db.add(material)
        db.commit()

        materials = get_context_materials(db, "Obsidian workflow", [])

        assert len(materials) == 5
        assert all("Obsidian" in material.title for material in materials)
    finally:
        db.close()


def test_context_materials_keeps_manual_selection_priority() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        selected = make_material(
            "Manual material",
            "D:/vault/wiki/manual.md",
            ["manual"],
            "This manually selected material does not need to match the topic.",
        )
        auto = make_material(
            "Obsidian auto material",
            "D:/vault/wiki/auto.md",
            ["workflow"],
            "Obsidian can organize notes into reusable copywriting material.",
        )
        db.add_all([selected, auto])
        db.commit()

        materials = get_context_materials(db, "Obsidian workflow", [selected.id])

        assert [material.id for material in materials] == [selected.id]
    finally:
        db.close()


def test_expanded_search_finds_intent_related_codex_note() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        material = make_material(
            "小白第一次用Codex，最容易踩坑的",
            "D:/vault/wiki/codex-beginner.md",
            ["AI"],
            "这是一份 AI 编程工具入门教程，讲第一次上手和注意事项。",
        )
        db.add(material)
        db.commit()

        materials = get_context_materials(
            db,
            "Codex新手怎么用这个放心",
            [],
            "Codex 新手 小白 入门 第一次 上手 教程 避坑 安全 放心 注意事项",
        )

        assert [item.id for item in materials] == [material.id]
    finally:
        db.close()


def test_search_results_dedupe_duplicate_titles() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        first = make_material(
            "小白第一次用Codex，最容易踩坑的",
            "D:/vault/wiki/codex-summary.md",
            ["AI"],
            "Codex 新手 入门 教程。",
        )
        second = make_material(
            "小白第一次用Codex，最容易踩坑的",
            "D:/vault/wiki/codex-transcript.md",
            ["AI"],
            "Codex 新手 入门 教程 逐字稿。",
        )
        db.add_all([first, second])
        db.commit()

        result = search_materials_with_total(db, query="Codex 新手 入门", limit=10)

        assert result.total == 1
        assert len(result.matches) == 1
    finally:
        db.close()


def test_runmeiju_search_never_returns_shared_codex_materials() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        renovation = make_material(
            "长春润美居旧房翻新施工要点",
            "D:/vault/runmeiju/旧房翻新.md",
            ["长春润美居装饰", "旧房翻新"],
            "旧房翻新需要关注拆改、水电和施工管理。",
        )
        codex = make_material(
            "Codex 工程实践",
            "D:/vault/wiki/codex.md",
            ["AI", "工程"],
            "Codex 编程工程教程，也提到了改造和设计。",
        )
        db.add_all([renovation, codex])
        db.commit()

        result = search_runmeiju_materials(db, "旧房翻新 改造 设计", limit=5)

        assert [match.material.id for match in result.matches] == [renovation.id]
        assert 0 <= result.matches[0].score <= 100
    finally:
        db.close()


def test_runmeiju_selected_ids_are_revalidated_server_side() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        codex = make_material("Codex 教程", "D:/vault/codex.md", ["AI"], "AI 编程教程")
        renovation = make_material("润美居真实工地", "D:/vault/runmeiju/site.md", ["装修"], "长春真实装修工地")
        db.add_all([codex, renovation])
        db.commit()

        selected = get_runmeiju_context_materials(db, "装修", [codex.id, renovation.id])

        assert [item.id for item in selected] == [renovation.id]
    finally:
        db.close()


def test_runmeiju_search_does_not_fall_back_to_shared_library() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        shared = make_material("装修通用知识", "D:/vault/shared.md", ["装修"], "旧房翻新施工通用资料。")
        db.add(shared)
        db.commit()

        result = search_runmeiju_materials(db, "旧房翻新", limit=5)

        assert result.matches == []
        assert result.total == 0
    finally:
        db.close()


def test_geo_scopes_keep_public_brand_facts_and_renovation_knowledge_separate() -> None:
    brand_fact = make_material(
        "长春润美居装饰设计沟通流程",
        "D:/vault/runmeiju/design-flow.md",
        ["长春润美居装饰", "geo_scope:brand_fact", "public_use:true", "装修设计"],
        "设计沟通流程的公开说明。",
    )
    knowledge = make_material(
        "有孩子和老人家庭的装修动线",
        "D:/vault/renovation/family-layout.md",
        ["geo_scope:renovation_knowledge", "装修设计", "老人", "儿童"],
        "儿童和老人同住时，应关注夜间动线、照明和防滑。",
    )
    pending = make_material(
        "润美居内部案例草稿",
        "D:/vault/runmeiju/private-case.md",
        ["长春润美居装饰", "geo_scope:pending", "public_use:false"],
        "未公开客户资料。",
    )

    assert is_brand_fact_material(brand_fact)
    assert not is_brand_fact_material(knowledge)
    assert is_renovation_knowledge_material(knowledge)
    assert not is_renovation_knowledge_material(pending)


def test_second_level_runmeiju_video_knowledge_stays_pending_until_split(tmp_path: Path) -> None:
    note = tmp_path / "wiki" / "domains" / "zhuangxiu" / "knowledge" / "工地验收.md"
    note.parent.mkdir(parents=True)
    note.write_text(
        """---
type: machine_generated_knowledge
source_file: "raw/videos/zhuangxiu/长春装修质检员周帅（润美居）/当业主问起工人质量.mp4"
extraction_stage: "second_level"
domain: "zhuangxiu"
public_use: false
review_status: risk_filtered
---
# 当业主问起工人质量

施工验收应按节点确认，发现问题及时返工。
""",
        encoding="utf-8",
    )

    parsed = parse_markdown(note, tmp_path)

    assert "geo_scope:pending" in parsed.tags
    assert parsed.metadata["source_file"].endswith("当业主问起工人质量.mp4")
    assert parsed.metadata["review_status"] == "risk_filtered"


def test_brand_candidate_is_searchable_but_never_a_verified_brand_fact() -> None:
    candidate = make_material(
        "当业主问起工人质量",
        "D:/vault/wiki/domains/zhuangxiu/knowledge/工人质量.md",
        ["geo_scope:brand_candidate", "public_use:false"],
        "施工验收要按节点确认，减少返工。",
    )
    candidate.metadata_json = json.dumps(
        {
            "type": "machine_generated_knowledge",
            "source_file": "raw/videos/zhuangxiu/长春装修质检员周帅（润美居）/当业主问起工人质量.mp4",
            "extraction_stage": "second_level",
        },
        ensure_ascii=False,
    )

    assert is_brand_candidate_material(candidate)
    assert not is_brand_fact_material(candidate)


def test_brand_candidate_search_expands_content_type_and_dedupes_source_video() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        metadata = json.dumps(
            {
                "type": "machine_generated_knowledge",
                "source_file": "raw/videos/zhuangxiu/润美居官方账号/工地质量.mp4",
                "extraction_stage": "second_level",
            },
            ensure_ascii=False,
        )
        first = make_material(
            "工地质量知识提取",
            "D:/vault/wiki/domains/zhuangxiu/knowledge/工地质量-a.md",
            ["geo_scope:brand_candidate", "public_use:false"],
            "施工过程需要做水电验收，避免后期返工。",
        )
        first.metadata_json = metadata
        second = make_material(
            "工地质量知识提取（新版）",
            "D:/vault/wiki/domains/zhuangxiu/knowledge/工地质量-b.md",
            ["geo_scope:brand_candidate", "public_use:false"],
            "装修施工要检查水电节点和工地质量。",
        )
        second.metadata_json = metadata
        unrelated = make_material(
            "儿童房色彩搭配",
            "D:/vault/wiki/domains/zhuangxiu/knowledge/儿童房.md",
            ["geo_scope:brand_candidate", "public_use:false"],
            "儿童房可以使用低饱和度配色。",
        )
        unrelated.metadata_json = json.dumps(
            {
                "source_file": "raw/videos/zhuangxiu/润美居官方账号/儿童房.mp4",
                "extraction_stage": "second_level",
            },
            ensure_ascii=False,
        )
        db.add_all([first, second, unrelated])
        db.commit()

        result = search_brand_candidate_materials(db, "装修避坑", limit=10)

        assert result.total == 1
        assert result.catalog_total == 2
        assert len(result.matches) == 1
        assert result.matches[0].material.id in {first.id, second.id}
        assert "候选" in result.matches[0].reason
    finally:
        db.close()


def test_rebuild_splits_mixed_video_knowledge_and_prefers_conservative_v1() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        source_file = "raw/videos/zhuangxiu/润美居官方账号/工地开工.mp4"
        v1 = make_material(
            "工地开工 二层知识提取",
            "D:/vault/wiki/domains/zhuangxiu/knowledge/工地开工-v1.md",
            ["geo_scope:pending", "public_use:false"],
        )
        v1.content = """# 工地开工 二层知识提取

## 品牌事实候选

### 候选 1

- **候选表述**：润美居团队在某小区举行了开工仪式。
- **原文证据**：“今天这户正式开工。”
- **风险**：项目主体仍需人工确认。

## 装修专业知识

### 开工前应核对施工条件

正式施工前应核对合同、施工图、预算清单、物业报备和现场交底，不能用开工仪式替代施工条件检查。

### 项目工期承诺需要复核

本项目承诺30天完工，客户和团队均表示可以保证完美交付。

### 沙发尺寸经验值需要人工确认

来源中的经验值：客厅开间3米时建议使用90厘米进深的沙发，仍需结合现场尺寸判断。

### 承重墙拆改建议必须人工确认

为了扩大空间，建议直接拆除承重墙并在楼板开洞，这类结构改造可以现场灵活判断。
"""
        v1.summary = v1.content
        v1.metadata_json = json.dumps(
            {
                "type": "machine_generated_knowledge",
                "source_file": source_file,
                "extraction_stage": "second_level",
                "domain": "zhuangxiu",
                "prompt_version": "knowledge-extraction-v1",
                "review_status": "pending",
                "public_use": "false",
            },
            ensure_ascii=False,
        )

        v2 = make_material(
            "工地开工 二层知识提取",
            "D:/vault/wiki/domains/zhuangxiu/knowledge/工地开工-v2.md",
            ["geo_scope:pending", "public_use:false"],
        )
        v2.content = """# 工地开工 二层知识提取

## 可沉淀知识
1. 开工时要说吉祥话。

## 品牌与案例事实
润美居保证所有项目完美交付。
"""
        v2.summary = v2.content
        v2.metadata_json = json.dumps(
            {
                "type": "machine_generated_knowledge",
                "source_file": source_file,
                "extraction_stage": "second_level",
                "domain": "zhuangxiu",
                "prompt_version": "knowledge-extraction-v2",
                "review_status": "risk_filtered",
                "public_use": "false",
            },
            ensure_ascii=False,
        )
        db.add_all([v1, v2])
        db.commit()

        result = rebuild_geo_evidence_materials(db)
        derived = (
            db.query(Material)
            .filter(Material.source_key == "geo_evidence", Material.is_deleted.is_(False))
            .order_by(Material.id)
            .all()
        )

        assert result.created == 5
        assert len(derived) == 5
        metadata = [json.loads(item.metadata_json) for item in derived]
        assert {item["source_material_id"] for item in metadata} == {v1.id}
        assert {item["source_prompt_version"] for item in metadata} == {"knowledge-extraction-v1"}

        brand = next(item for item in derived if json.loads(item.metadata_json)["suggested_scope"] == "brand_fact")
        approved_knowledge = next(
            item
            for item in derived
            if json.loads(item.metadata_json)["review_status"] == "auto_approved"
        )
        pending_knowledge = next(
            item
            for item in derived
            if json.loads(item.metadata_json)["suggested_scope"] == "renovation_knowledge"
            and json.loads(item.metadata_json)["review_status"] == "pending"
        )
        source_bound_knowledge = next(
            item for item in derived if item.title == "沙发尺寸经验值需要人工确认"
        )
        unsafe_knowledge = next(
            item for item in derived if item.title == "承重墙拆改建议必须人工确认"
        )

        assert is_brand_candidate_material(brand)
        assert not is_brand_fact_material(brand)
        assert is_renovation_knowledge_material(approved_knowledge)
        assert "geo_scope:pending" in json.loads(pending_knowledge.tags)
        assert json.loads(source_bound_knowledge.metadata_json)["review_status"] == "pending"
        assert json.loads(unsafe_knowledge.metadata_json)["review_status"] == "pending"
    finally:
        db.close()


def test_rebuild_applies_company_source_rule_to_future_unbranded_video_accounts() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        source = make_material(
            "未命名账号二层提取",
            "D:/vault/wiki/domains/zhuangxiu/knowledge/未命名账号.md",
            ["geo_scope:pending", "public_use:false"],
        )
        source.content = """# 未命名账号二层提取

## 品牌事实候选
### 候选 1
- **候选表述**：团队量房后会安排方案沟通。
- **原文证据**：‘今天先量房，方案明天和您沟通。’
- **风险**：需要进入人工审核。
"""
        source.summary = source.content
        source.metadata_json = json.dumps(
            {
                "type": "machine_generated_knowledge",
                "source_file": "D:/codex/Obsidian-Wiki/raw/videos/zhuangxiu/未命名账号/量房.mp4",
                "extraction_stage": "second_level",
                "domain": "zhuangxiu",
                "prompt_version": "knowledge-extraction-v1",
                "review_status": "pending",
                "public_use": "false",
            },
            ensure_ascii=False,
        )
        db.add(source)
        db.commit()

        result = rebuild_geo_evidence_materials(db)

        assert result.created == 1
        derived = db.query(Material).filter(Material.source_key == "geo_evidence").one()
        metadata = json.loads(derived.metadata_json)
        assert metadata["brand_attribution"] == "长春润美居装饰"
        assert metadata["brand_display_name"] == "长春润美居装饰团队"
        assert is_brand_candidate_material(derived)
        assert not is_brand_fact_material(derived)
    finally:
        db.close()


def test_review_actions_and_rebuild_preserve_manual_decisions() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        source = make_material(
            "设计服务 二层知识提取",
            "D:/vault/wiki/domains/zhuangxiu/knowledge/设计服务.md",
            ["geo_scope:pending", "public_use:false"],
        )
        source.content = """# 设计服务

## 品牌事实候选
### 候选 1
- **候选表述**：润美居会在设计前了解家庭成员需求。
- **原文证据**：“先了解家里住几口人。”

## 装修专业知识
### 家庭需求应在设计前梳理
设计前应确认常住人口、儿童年龄、老人同住和宠物活动需求，再安排空间、动线、照明和收纳。
"""
        source.summary = source.content
        source.metadata_json = json.dumps(
            {
                "type": "machine_generated_knowledge",
                "source_file": "raw/videos/zhuangxiu/润美居官方账号/设计服务.mp4",
                "extraction_stage": "second_level",
                "domain": "zhuangxiu",
                "prompt_version": "knowledge-extraction-v1",
                "review_status": "pending",
                "public_use": "false",
            },
            ensure_ascii=False,
        )
        db.add(source)
        db.commit()
        rebuild_geo_evidence_materials(db)

        brand = db.query(Material).filter(Material.source_key == "geo_evidence").filter(Material.tags.like("%brand_candidate%")).one()
        organized_metadata = json.loads(brand.metadata_json)
        organized_metadata.update(
            {
                "ai_organization_version": "geo-candidate-organizer-v2",
                "ai_decision": "new_fact_draft",
                "ai_group_key": "设计需求沟通",
                "ai_draft_title": "设计前了解家庭成员需求",
                "ai_draft_claim": "资料显示团队会在设计前了解家庭成员需求。",
                "ai_confidence": "96",
            }
        )
        brand.metadata_json = json.dumps(organized_metadata, ensure_ascii=False)
        db.flush()
        rebuild_geo_evidence_materials(db)
        preserved_ai = json.loads(db.get(Material, brand.id).metadata_json)
        assert preserved_ai["ai_organization_version"] == "geo-candidate-organizer-v2"
        assert preserved_ai["ai_draft_claim"] == "资料显示团队会在设计前了解家庭成员需求。"

        reviewed = review_geo_evidence_material(db, brand.id, "approve_brand_fact")

        assert is_brand_fact_material(reviewed)
        assert json.loads(reviewed.metadata_json)["review_status"] == "approved"

        rebuild_geo_evidence_materials(db)
        preserved = db.get(Material, brand.id)
        assert preserved is not None
        assert is_brand_fact_material(preserved)
        assert json.loads(preserved.metadata_json)["review_status"] == "approved"

        reclassified = review_geo_evidence_material(db, brand.id, "approve_renovation_knowledge")
        assert is_renovation_knowledge_material(reclassified)
        assert json.loads(reclassified.metadata_json)["suggested_scope"] == "renovation_knowledge"

        rebuild_geo_evidence_materials(db)
        preserved_reclassification = db.get(Material, brand.id)
        assert preserved_reclassification is not None
        assert is_renovation_knowledge_material(preserved_reclassification)
        assert json.loads(preserved_reclassification.metadata_json)["suggested_scope"] == "renovation_knowledge"

        reviewed_path = preserved_reclassification.path
        source.content = source.content.replace(
            "润美居会在设计前了解家庭成员需求",
            "润美居会在设计前充分了解家庭成员需求",
        )
        db.flush()
        rebuild_geo_evidence_materials(db)

        invalidated = db.get(Material, brand.id)
        assert invalidated is not None
        assert invalidated.path == reviewed_path
        assert is_brand_candidate_material(invalidated)
        invalidated_metadata = json.loads(invalidated.metadata_json)
        assert invalidated_metadata["review_status"] == "pending"
        assert invalidated_metadata["previous_review_status"] == "approved"
        assert invalidated_metadata["previous_reviewed_at"]
        assert invalidated_metadata["review_invalidated_at"]
    finally:
        db.close()


def test_generic_copy_retrieval_excludes_pending_and_rejected_geo_evidence() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        pending = make_material(
            "家庭需求品牌候选",
            "generated/geo_evidence/pending.md",
            ["geo_scope:brand_candidate", "public_use:false"],
            "润美居会先了解家庭成员需求。",
        )
        pending.source_key = "geo_evidence"
        pending.metadata_json = json.dumps(
            {"suggested_scope": "brand_fact", "review_status": "pending"},
            ensure_ascii=False,
        )
        rejected = make_material(
            "家庭需求已驳回候选",
            "generated/geo_evidence/rejected.md",
            ["geo_scope:pending", "public_use:false"],
            "润美居会先了解家庭成员需求。",
        )
        rejected.source_key = "geo_evidence"
        rejected.metadata_json = json.dumps(
            {"suggested_scope": "brand_fact", "review_status": "rejected"},
            ensure_ascii=False,
        )
        approved = make_material(
            "家庭需求与空间规划",
            "generated/geo_evidence/approved.md",
            ["geo_scope:renovation_knowledge", "public_use:false"],
            "家庭需求应在设计前梳理，再安排空间、动线、照明和收纳。",
        )
        approved.source_key = "geo_evidence"
        approved.metadata_json = json.dumps(
            {"suggested_scope": "renovation_knowledge", "review_status": "auto_approved"},
            ensure_ascii=False,
        )
        db.add_all([pending, rejected, approved])
        db.commit()

        search_result = search_materials_with_total(db, "家庭需求", limit=10)
        selected = get_materials_by_ids(db, [pending.id, rejected.id, approved.id], limit=10)

        assert [match.material.id for match in search_result.matches] == [approved.id]
        assert [material.id for material in selected] == [approved.id]
    finally:
        db.close()


def test_sync_flushes_updated_source_metadata_before_geo_rebuild(
    tmp_path: Path,
    monkeypatch,
) -> None:
    source_root = tmp_path / "knowledge"
    source_root.mkdir()
    source_path = source_root / "家庭设计.md"
    source_path.write_text(
        """---
type: machine_generated_knowledge
source_file: raw/videos/zhuangxiu/润美居官方账号/家庭设计.mp4
extraction_stage: second_level
domain: zhuangxiu
prompt_version: knowledge-extraction-v1
review_status: pending
public_use: false
---
# 家庭设计

## 装修专业知识

### 家庭需求应在设计前梳理

设计前应确认家庭成员和使用习惯，再安排空间、动线、照明和收纳。
""",
        encoding="utf-8",
    )

    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        existing = make_material(
            "旧标题",
            source_path.resolve().as_posix(),
            [],
            "旧内容",
        )
        existing.metadata_json = "{}"
        db.add(existing)
        db.commit()

        source = MaterialSource(
            key="domain_knowledge",
            label="测试知识库",
            source_type="domain_knowledge",
            path=source_root,
            priority=90,
            configured=True,
        )
        monkeypatch.setattr(
            "app.services.material_service.get_settings",
            lambda: SimpleNamespace(material_sources=(source,)),
        )

        sync_materials(db)

        derived = (
            db.query(Material)
            .filter(Material.source_key == "geo_evidence", Material.is_deleted.is_(False))
            .all()
        )
        assert len(derived) == 1
        assert json.loads(derived[0].metadata_json)["source_file"].endswith("家庭设计.mp4")
    finally:
        db.close()


def test_geo_search_reports_matched_and_catalog_totals_consistently() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        family = make_material(
            "家庭需求与空间设计",
            "generated/geo_evidence/family.md",
            ["geo_scope:renovation_knowledge", "public_use:false"],
            "有孩子、老人或宠物的家庭应提前梳理动线、照明和收纳需求。",
        )
        family.source_key = "geo_evidence"
        family.metadata_json = json.dumps(
            {"suggested_scope": "renovation_knowledge", "review_status": "auto_approved"},
            ensure_ascii=False,
        )
        waterproof = make_material(
            "防水验收",
            "generated/geo_evidence/waterproof.md",
            ["geo_scope:renovation_knowledge", "public_use:false"],
            "卫生间防水完成后需要做闭水验收。",
        )
        waterproof.source_key = "geo_evidence"
        waterproof.metadata_json = family.metadata_json
        pending = make_material(
            "家庭设计品牌事实",
            "generated/geo_evidence/pending.md",
            ["润美居", "geo_scope:brand_candidate", "public_use:false"],
            "润美居会先了解家庭成员需求。",
        )
        pending.source_key = "geo_evidence"
        pending.metadata_json = json.dumps(
            {
                "suggested_scope": "brand_fact",
                "review_status": "pending",
                "source_file": "raw/videos/zhuangxiu/润美居官方账号/家庭设计.mp4",
            },
            ensure_ascii=False,
        )
        db.add_all([family, waterproof, pending])
        db.commit()

        knowledge = search_geo_scope_materials(db, "有孩子 老人 宠物 家庭空间设计", is_renovation_knowledge_material, limit=5)
        review = search_review_materials(db, "有孩子 老人 宠物 家庭空间设计", limit=5)
        decision_query = "长春装修避坑应该怎么判断，准备装修的业主先看什么？ decision 装修避坑"
        decision_knowledge = search_geo_scope_materials(
            db,
            decision_query,
            is_renovation_knowledge_material,
            limit=5,
        )
        decision_review = search_review_materials(db, decision_query, limit=5)

        assert knowledge.total == 1
        assert knowledge.catalog_total == 2
        assert [item.material.id for item in knowledge.matches] == [family.id]
        assert review.total == 1
        assert review.catalog_total == 1
        assert [item.material.id for item in review.matches] == [pending.id]
        assert decision_knowledge.total == 1
        assert [item.material.id for item in decision_knowledge.matches] == [family.id]
        assert decision_review.total == 1
        assert [item.material.id for item in decision_review.matches] == [pending.id]
    finally:
        db.close()


def test_geo_context_revalidates_selected_scope_ids() -> None:
    engine = create_engine("sqlite:///:memory:")
    TestingSession = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    try:
        brand_fact = make_material(
            "长春润美居装饰施工管理",
            "D:/vault/runmeiju/site-management.md",
            ["长春润美居装饰", "geo_scope:brand_fact", "public_use:true", "施工管理"],
            "公开施工管理资料。",
        )
        knowledge = make_material(
            "装修施工验收知识",
            "D:/vault/renovation/acceptance.md",
            ["geo_scope:renovation_knowledge", "施工管理", "验收"],
            "施工验收应按节点确认。",
        )
        wrong_scope = make_material(
            "待确认润美居案例",
            "D:/vault/runmeiju/pending.md",
            ["长春润美居装饰", "geo_scope:pending", "public_use:false"],
            "待确认资料。",
        )
        db.add_all([brand_fact, knowledge, wrong_scope])
        db.commit()

        context = get_geo_context_materials(
            db,
            "长春装修施工管理",
            brand_ids=[brand_fact.id, knowledge.id, wrong_scope.id],
            knowledge_ids=[knowledge.id, brand_fact.id, wrong_scope.id],
        )

        assert [item.id for item in context.brand_facts] == [brand_fact.id]
        assert [item.id for item in context.renovation_knowledge] == [knowledge.id]
        assert [item.id for item in context.blocked] == [wrong_scope.id]
    finally:
        db.close()
