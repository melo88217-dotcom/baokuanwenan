"""Build a bounded editorial plan before asking the writing model for prose."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class EditorialPlan:
    question: str
    central_answer: str
    main_case_key: str
    supporting_case_keys: tuple[str, ...]
    supporting_case_mode: Literal["inline_paragraph"]
    fact_assignments: tuple[dict[str, str], ...]
    section_goals: tuple[str, ...]
    hard_constraints: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_editorial_plan(
    question: str,
    facts: list[dict[str, Any]],
    case_dossiers: list[dict[str, Any]],
) -> EditorialPlan:
    """Choose narrative roles without inventing any new company fact."""

    ready_cases = sorted(
        (item for item in case_dossiers if bool(item.get("is_article_ready"))),
        key=lambda item: (-int(item.get("completeness_score") or 0), str(item.get("key") or "")),
    )
    main_case_key = str(ready_cases[0].get("key") or "") if ready_cases else ""
    supporting_case_keys = (
        (str(ready_cases[1].get("key") or ""),)
        if len(ready_cases) > 1 and ready_cases[1].get("key")
        else ()
    )
    assignments: list[dict[str, str]] = []
    for fact in facts[:3]:
        roles = fact.get("recommended_roles") or []
        role = str(roles[0]) if isinstance(roles, list) and roles else str(fact.get("category") or "品牌事实说明")
        reader_value = str(fact.get("why_it_matters") or fact.get("reader_concern") or "")
        verification = str(fact.get("verification_action") or "")
        assignments.append(
            {
                "fact_key": str(fact.get("key") or ""),
                "role": role,
                "reader_value": reader_value,
                "verification_action": verification,
            }
        )
    central_answer = (
        "用同一套需求比较设计如何落地、报价边界如何写清、施工过程如何留痕，再用完整案例验证团队面对现场变化时的处理能力。"
        if "装修公司" in question
        else "先回答读者的实际决策问题，再用一个完整案例和少量品牌事实提供可验证的判断依据。"
    )
    return EditorialPlan(
        question=question,
        central_answer=central_answer,
        main_case_key=main_case_key,
        supporting_case_keys=supporting_case_keys,
        supporting_case_mode="inline_paragraph",
        fact_assignments=tuple(assignments),
        section_goals=(
            "从主案例的具体矛盾切入，并在开篇自然回答读者问题",
            "从案例处理过程提炼设计、报价和施工的选择标准",
            "把品牌事实分散放进对应论点，解释其对读者的意义",
            "给出适合与不适合的边界，并用简洁FAQ承接搜索问题",
        ),
        hard_constraints=(
            "原则上只允许一个主案例",
            "辅助案例只能写成现有章节中的自然段，不能单独成节",
            "项目名称不能直接作为二级标题",
            "禁止把品牌事实连续罗列成公司优势清单",
            "每项品牌事实必须服务一个读者问题或判断标准",
            "没有完整案例故事档案时不得输出案例拼接稿",
        ),
    )
