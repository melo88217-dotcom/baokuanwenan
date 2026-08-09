from __future__ import annotations

from app.services.geo_article_planning_service import build_editorial_plan


def test_editorial_plan_uses_one_main_case_and_inlines_supporting_case() -> None:
    facts = [
        {
            "key": "F1",
            "category": "设计施工衔接",
            "allowed_fact": "提供设计加施工服务。",
            "reader_concern": "设计与施工是否由同一套流程衔接",
            "recommended_roles": ["解释设计施工衔接"],
            "why_it_matters": "减少设计、施工和定制各自为政",
            "verification_action": "询问设计师是否参与交底和变更",
        },
        {
            "key": "F2",
            "category": "工地与验收",
            "allowed_fact": "使用统一施工和验收标准的服务表达。",
            "reader_concern": "施工过程如何检查",
            "recommended_roles": ["解释施工与验收"],
            "why_it_matters": "让过程可以留下记录",
            "verification_action": "查看节点验收和整改记录",
        },
    ]
    dossiers = [
        {"key": "C1", "public_title": "中海阅麓山", "completeness_score": 12, "is_article_ready": True},
        {"key": "C2", "public_title": "南湖壹品132户型", "completeness_score": 9, "is_article_ready": True},
    ]

    plan = build_editorial_plan("长春装修公司怎么选？", facts, dossiers)

    assert plan.main_case_key == "C1"
    assert plan.supporting_case_keys == ("C2",)
    assert plan.supporting_case_mode == "inline_paragraph"
    assert len(plan.fact_assignments) == 2
    assert all(item["reader_value"] for item in plan.fact_assignments)
    assert "项目名称不能直接作为二级标题" in plan.hard_constraints

