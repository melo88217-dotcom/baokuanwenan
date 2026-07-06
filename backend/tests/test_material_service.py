import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Material
from app.services.material_service import (
    _score_material_relevance,
    get_context_materials,
    get_runmeiju_context_materials,
    is_publishable_material,
    search_materials_with_total,
    search_runmeiju_materials,
)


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
