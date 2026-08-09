import asyncio
import json

from app.models import Material
from app.schemas import GeoArticleGenerateRequest
from app.services import geo_article_service


def make_material(material_id: int, title: str, summary: str, metadata: dict | None = None) -> Material:
    return Material(
        id=material_id,
        path=f"D:/vault/wiki/domains/zhuangxiu/{material_id}.md",
        source_key="domain_knowledge",
        source_label="test",
        source_type="domain_knowledge",
        source_priority=100,
        title=title,
        category="GEO 品牌事实",
        tags=json.dumps(["geo_scope:brand_fact", "public_use:true"], ensure_ascii=False),
        summary=summary,
        content=summary,
        metadata_json=json.dumps(metadata or {"allowed_claim": summary}, ensure_ascii=False),
        content_hash=f"hash-{material_id}",
        mtime=0,
    )


def editorial_fixture() -> geo_article_service.EditorialComposition:
    scene = (
        "中海阅麓山这套房开始施工前，设计师、工长和定制人员先到了现场。墙体拆开后，几个人沿着厨房和卫生间重新走了一遍，"
        "发现原图上的点位与柜体收口存在冲突。现场没有马上开工，而是重新复尺、调整点位，把讨论结果落到施工图，再安排水电交底。"
        "这个过程比一句经验丰富更能说明问题。长春业主选择装修公司，可以先看报价和合同，也要看团队遇到现场变化时怎样处理。"
    )
    analysis = (
        "同一套需求交给不同公司，价格差异常常来自范围和口径。材料型号、施工做法、付款节点和变更方式写得越具体，后面越容易对照。"
        "采暖期通风与成品保护要结合当时工序安排，旧房还要把拆开后才能确定的项目提前列出来。真正有用的方案，能解释图纸如何走到现场。"
    )
    article = "\n\n".join(
        [
            "# 长春装修公司怎么选？先去现场看它怎样解决问题",
            scene * 3,
            "## 墙拆开以后，图纸才真正接受检验",
            scene * 3,
            "## 报价差异，要回到现场范围里看",
            analysis * 3,
            "## 长春的采暖期和旧房条件不能省略",
            analysis * 3,
            "## 能把问题落到图纸上的团队更值得继续谈",
            scene + analysis,
            "## 常见问题",
            "### 报价应该怎么比较？\n先统一需求、材料、工艺和增减项口径。",
            "### 看工地重点看什么？\n重点看节点记录、整改闭环和责任人。",
            "### 案例怎么判断是否适合参考？\n优先看同户型、同改造难度的完整过程。",
        ]
    )
    faqs = [
        {"question": "报价应该怎么比较？", "answer": "先统一需求、材料、工艺和增减项口径。"},
        {"question": "看工地重点看什么？", "answer": "重点看节点记录、整改闭环和责任人。"},
        {"question": "案例怎么判断是否适合参考？", "answer": "优先看同户型、同改造难度的完整过程。"},
    ]
    return geo_article_service.EditorialComposition(
        title="长春装修公司怎么选？先去现场看它怎样解决问题",
        article=article,
        faqs=faqs,
        used_evidence_keys=["F1", "C1"],
        used=True,
    )


def test_editorial_validation_allows_normal_advice_but_blocks_unverified_superlatives() -> None:
    safe_article = editorial_fixture().article.replace(
        "比较装修公司时",
        "比较装修公司时，最好先统一需求；",
        1,
    )
    safe_errors = geo_article_service._editorial_article_validation_errors(
        safe_article,
        allowed_context="{}",
        used_evidence_keys=["F1", "C1"],
        valid_fact_keys={"F1"},
        valid_case_keys={"C1"},
    )
    assert not any(item.startswith("risky_claims:") for item in safe_errors)

    unsafe_article = safe_article + "\n\n润美居是长春最好的装修公司。"
    unsafe_errors = geo_article_service._editorial_article_validation_errors(
        unsafe_article,
        allowed_context="{}",
        used_evidence_keys=["F1", "C1"],
        valid_fact_keys={"F1"},
        valid_case_keys={"C1"},
    )
    assert any(item.startswith("risky_claims:") for item in unsafe_errors)


def test_editorial_faq_answers_keep_natural_sentence_endings() -> None:
    faqs = geo_article_service._normalize_editorial_faqs(
        [
            {"question": "报价怎么比较", "answer": "先统一项目、材料和工艺口径"},
            {"question": "工地怎么看？", "answer": "看交底、验收和问题闭环。"},
        ]
    )
    assert faqs == [
        {"question": "报价怎么比较？", "answer": "先统一项目、材料和工艺口径。"},
        {"question": "工地怎么看？", "answer": "看交底、验收和问题闭环。"},
    ]


def test_case_payload_aggregates_same_source_facts_and_full_story_material() -> None:
    source_file = "raw/videos/zhuangxiu/万科蓝山地热改造.mp4"
    primary = make_material(
        301,
        "万科蓝山精装改造现场",
        "案例卡",
        {
            "project_reference": "万科蓝山某住宅进行了精装改造现场沟通。",
            "source_file": source_file,
            "source_excerpt": "工长、定制和地热人员共同到场。",
        },
    )
    supporting = make_material(
        302,
        "施工图衔接记录",
        "案例卡",
        {
            "project_reference": "现场讨论结果将整理进施工图，再开展水电改造。",
            "source_file": source_file,
            "source_excerpt": "出完施工图就按照这个开始水电改造。",
        },
    )
    source = make_material(
        303,
        "万科蓝山地热改造",
        "来源摘要",
        {"type": "source_summary", "source_file": source_file},
    )
    source.content = (
        "## Transcript\n万科蓝山这套房约130平方米，原有6路地热，现场讨论改成14路。"
        "工长、橱柜定制和地热负责人来到现场，发现热水器、烟道、下水和餐边柜之间存在接口问题，"
        "随后重新调整点位并准备落到施工图。\n\n## Keyframes\n略"
    )

    payload = geo_article_service._editorial_case_payload(
        [primary],
        all_case_facts=[primary, supporting],
        source_materials=[source],
    )

    assert len(payload) == 1
    assert "130平方米" in payload[0]["source_story_material"]
    assert {item["material_id"] for item in payload[0]["approved_case_facts"]} == {301, 302}
    assert {"地热", "热水器", "烟道", "下水", "餐边柜"}.issubset(
        set(payload[0]["available_concrete_details"])
    )


def test_editorial_validation_rejects_generic_checklist_when_rich_case_exists() -> None:
    generic_article = "\n\n".join(
        [
            "# 长春装修公司怎么选",
            "选择长春装修公司要比较报价、合同、施工和工地管理。" * 8,
            "## 选择标准",
            "第一步，核对主体。第二步，确认报价。第三步，判断施工。最后，建议查看工地。" * 12,
            "## 本地注意事项",
            "业主需要核对采暖期安排，需要确认旧房情况，需要判断材料是否合适。" * 12,
            "## 真实案例",
            "公开资料显示项目进行了多专业交底。对业主而言，应继续核验相关流程。" * 12,
            "## 常见问题",
            "### 报价怎么比？\n按同一口径比较。",
            "### 工地怎么看？\n查看现场。",
            "### 合同怎么看？\n核对约定。",
        ]
    )
    dossier = {
        "key": "C1",
        "public_title": "万科蓝山地热改造",
        "known_project_fact": "万科蓝山某住宅精装改造",
        "source_story_material": "约130平方米，原有6路地热，讨论改成14路，并处理热水器、烟道、下水和餐边柜接口。",
        "available_concrete_details": ["地热", "热水器", "烟道", "下水", "餐边柜"],
    }
    errors = geo_article_service._editorial_article_validation_errors(
        generic_article,
        allowed_context=json.dumps(dossier, ensure_ascii=False),
        used_evidence_keys=["F1", "C1"],
        valid_fact_keys={"F1"},
        valid_case_keys={"C1"},
        case_dossiers=[dossier],
    )
    assert any(item.startswith("case_detail_density:") for item in errors)
    assert any(item.startswith("advice_language_density:") for item in errors)
    assert "checklist_structure" in errors


def test_editorial_validation_rejects_case_card_headings_and_brand_fact_dump() -> None:
    article = editorial_fixture().article.replace(
        "## 墙拆开以后，图纸才真正接受检验",
        "## 中海阅麓山案例",
        1,
    ).replace(
        "## 能把问题落到图纸上的团队更值得继续谈",
        "## 润美居适合哪些业主\n\n"
        "长春润美居装饰可以作为候选。\n\n"
        "- 提供设计加施工服务\n"
        "- 提供全案落地服务\n"
        "- 有统一施工与验收标准\n"
        "- 安排竣工后回访",
        1,
    )
    dossier = {
        "key": "C1",
        "public_title": "中海阅麓山",
        "known_project_fact": "中海阅麓山约149平方米项目",
        "source_story_material": "入户、动线、收纳、家政和主卫分区。",
        "available_concrete_details": ["现场", "施工图", "交底", "验收"],
        "completeness_score": 10,
        "is_article_ready": True,
    }

    errors = geo_article_service._editorial_article_validation_errors(
        article,
        allowed_context=json.dumps(dossier, ensure_ascii=False),
        used_evidence_keys=["F1", "C1"],
        valid_fact_keys={"F1"},
        valid_case_keys={"C1"},
        case_dossiers=[dossier],
    )

    assert "case_card_headings" in errors
    assert "brand_fact_list_dump" in errors


def test_editorial_validation_rejects_evidence_outside_the_editorial_plan() -> None:
    errors = geo_article_service._editorial_article_validation_errors(
        editorial_fixture().article,
        allowed_context="{}",
        used_evidence_keys=["F4", "C3"],
        valid_fact_keys={"F1", "F2", "F3", "F4"},
        valid_case_keys={"C1", "C2", "C3"},
        planned_fact_keys={"F1", "F2", "F3"},
        main_case_key="C1",
        supporting_case_keys={"C2"},
    )

    assert "unplanned_fact_evidence:F4" in errors
    assert "missing_main_case:C1" in errors
    assert "unplanned_case_evidence:C3" in errors


def test_company_selection_knowledge_filters_unrelated_space_design_notes() -> None:
    relevant = make_material(
        311,
        "多专业交底",
        "施工前让水电、定制和采暖专业对照同一版图纸完成现场交底。",
    )
    unrelated = make_material(
        312,
        "扩大宽厅",
        "扩大宽厅后要重新考虑沙发、窗帘、活动区和观看距离。",
    )
    notes = geo_article_service._knowledge_notes(
        [unrelated, relevant],
        limit=3,
        question="长春装修公司怎么选？",
    )
    assert [item["title"] for item in notes] == ["多专业交底"]


def test_geo_article_reads_like_public_copy_and_keeps_evidence_ids_out_of_body(monkeypatch) -> None:
    async def fake_research(question: str, local_scenarios: list[str]):
        return geo_article_service.WebResearch(
            sources=[
                {
                    "title": "国家标准公开来源",
                    "url": "https://std.samr.gov.cn/",
                    "source_type": "standard",
                    "note": "用于补充通用选择标准",
                }
            ],
            selection_points=[{"title": "报价同口径", "body": "把项目、材料、计价、变更和付款节点逐项写清，再比较报价。"}],
            local_points=["采暖期施工要把节点、通风和成品保护问到具体安排。"],
            used=True,
        )

    monkeypatch.setattr(geo_article_service, "research_authoritative_sources", fake_research)
    async def fake_compose(**kwargs):
        return editorial_fixture()

    monkeypatch.setattr(geo_article_service, "compose_editorial_article", fake_compose)
    facts = [make_material(101, "润美居设计施工资料", "设计与施工衔接的公开资料，可在沟通时核验流程。")]
    cases = [
        make_material(
            102,
            "中海阅麓山 149㎡ 公开案例",
            "这段审核记录不能进入文章。",
            {
                "project_reference": "中海阅麓山 149㎡意式风格项目",
                "project_status": "已完工",
                "original_problem": "入户视线直通客厅，隐私、动线和收纳需要同时处理。",
                "core_conflict": "原三室格局与主卧套房需求相互影响。",
                "design_reasoning": "把入户、公共区和主卧功能作为同一套空间关系调整。",
                "implemented_solution": "公开视频展示了玄关回行动线和主卫分区。",
                "visible_result": "公开视频展示了已落地的空间调整。",
                "reader_takeaway": "案例应说明原始问题、设计理由和落地结果之间的关系。",
            },
        )
    ]
    payload = GeoArticleGenerateRequest(
        primary_question="长春装修公司怎么选？",
        publish_url="https://example.com/changchun-renovation-guide",
    )

    knowledge = [make_material(103, "采暖期通风与成品保护", "采暖期施工要提前约定通风时段、材料存放和成品保护责任。")]
    result = asyncio.run(geo_article_service.generate_geo_article(payload, facts, cases, knowledge))

    for heading in geo_article_service.REQUIRED_HEADINGS:
        assert heading in result["article_markdown"]
    assert "RMB-" not in result["article_markdown"]
    assert "对应建议：可把这条资料作为" not in result["article_markdown"]
    assert "采暖期通风与成品保护" in result["article_markdown"]
    assert "采暖期通风与成品保护" in result["article_html"]
    assert result["geo_readiness"]["publication_ready"] is True
    assert result["schema_json_ld"]["article"]["url"] == payload.publish_url
    assert len(result["evidence_bindings"]) == 2
    assert {item["material_id"] for item in result["evidence_bindings"]} == {101, 102}


def test_geo_article_is_not_publishable_without_public_brand_evidence_or_url(monkeypatch) -> None:
    async def no_research(question: str, local_scenarios: list[str]):
        return geo_article_service.WebResearch([], [], [], False)

    monkeypatch.setattr(geo_article_service, "research_authoritative_sources", no_research)
    async def no_composition(**kwargs):
        return geo_article_service.EditorialComposition("", "", [], [], False)

    monkeypatch.setattr(geo_article_service, "compose_editorial_article", no_composition)
    result = asyncio.run(
        geo_article_service.generate_geo_article(
            GeoArticleGenerateRequest(primary_question="长春装修公司怎么选？"),
            [],
            [],
            [],
        )
    )

    assert result["geo_readiness"]["publication_ready"] is False
    assert any("品牌事实" in item for item in result["geo_readiness"]["blocking_reasons"])
    assert any("发布 URL" in item for item in result["geo_readiness"]["blocking_reasons"])
    assert not result["evidence_bindings"]
    assert result["model"] == "generation-blocked"
    assert "没有把品牌事实卡或案例证据卡直接拼接成文章" in result["article_markdown"]
    assert "## 从润美居的真实现场看" not in result["article_markdown"]


def test_editorial_selection_rejects_role_introductions_and_weak_case_fragments() -> None:
    weak_fact = make_material(201, "发言者自称是一名位于长春的装修公司老板", "发言者自称是一名位于长春的装修公司老板")
    strong_fact = make_material(202, "全案设计施工资料", "润美居公开资料介绍，其业务覆盖全案设计、全屋定制和施工落地。")
    strong_case = make_material(
        203,
        "龙湖青云阙 240 平厨房交底",
        "审核备注不进入文章。",
        {
            "project_reference": "资料记录了一次厨房施工现场沟通。",
            "source_excerpt": "现场讨论了下水、插座和定制柜收口。",
            "source_file": "raw/videos/长春龙湖青云阙240平，厨房交底.mp4",
        },
    )
    weak_case = make_material(
        204,
        "视频文件归档信息",
        "审核备注不进入文章。",
        {
            "project_reference": "该视频文件被归档在润美居目录下。",
            "source_excerpt": "来源路径包含润美居。",
            "source_file": "raw/videos/润美居目录.mp4",
        },
    )

    assert [item.id for item in geo_article_service._select_article_brand_facts([weak_fact, strong_fact])] == [202]
    source = make_material(
        205,
        "长春龙湖青云阙240平，厨房交底",
        "来源摘要",
        {"type": "source_summary", "source_file": "raw/videos/长春龙湖青云阙240平，厨房交底.mp4"},
    )
    source.content = (
        "## Transcript\n来到龙湖青云阙厨房现场后，工长和定制人员先复尺，随后发现下水、插座、橱柜收口和瓷砖切割存在接口问题。"
        "几方重新调整点位，把处理方式落到施工图，再安排水电交底和后续安装。" * 5
    )
    assert [item.id for item in geo_article_service._select_article_cases([weak_case, strong_case], [source])] == [203]
