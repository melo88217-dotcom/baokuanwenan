"""Aggregate atomic public case evidence into article-ready story dossiers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from app.models import Material


CASE_DETAIL_TERMS = (
    "地热",
    "热水器",
    "烟道",
    "下水",
    "厨房",
    "卫生间",
    "主卫",
    "餐边柜",
    "橱柜",
    "水电",
    "施工图",
    "工长",
    "项目经理",
    "瓦工",
    "木工",
    "墙体",
    "吊顶",
    "收口",
    "门洞",
    "现场",
    "拆除",
    "复尺",
    "交底",
    "验收",
    "整改",
    "放线",
    "动线",
    "收纳",
)

ACTION_RE = re.compile(r"发现|拆开|拆除|改造|调整|确认|沟通|交底|复尺|处理|安装|验收|整改|放线|落到")


def _metadata(material: Material) -> dict[str, Any]:
    try:
        parsed = json.loads(material.metadata_json or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _compact(value: object, limit: int = 1200) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit].rstrip("，。；;、")


def _source_file(material: Material) -> str:
    return str(_metadata(material).get("source_file") or "").replace("\\", "/").strip()


def _source_transcript(material: Material) -> str:
    content = material.content or ""
    match = re.search(r"(?ms)^## Transcript\s*(.*?)(?=^##\s|\Z)", content)
    return _compact(match.group(1) if match else (material.summary or ""), 6000)


def _list_value(value: object) -> tuple[str, ...]:
    if isinstance(value, list):
        return tuple(_compact(item, 120) for item in value if _compact(item, 120))
    if isinstance(value, str):
        return tuple(
            item
            for item in (_compact(part, 120) for part in re.split(r"[,，、;；|]", value))
            if item
        )
    return ()


def _case_story_key(material: Material) -> str:
    metadata = _metadata(material)
    explicit = _compact(metadata.get("case_story_key"), 120)
    if explicit:
        return explicit
    source_file = _source_file(material)
    if source_file:
        return source_file.lower()
    reference = _compact(metadata.get("project_reference") or material.title, 160)
    return re.sub(r"\s+", "", reference).lower()


def _first_value(materials: list[Material], *fields: str, limit: int = 800) -> str:
    for material in materials:
        metadata = _metadata(material)
        for field in fields:
            value = _compact(metadata.get(field), limit)
            if value:
                return value
    return ""


def _project_status(materials: list[Material], story_text: str) -> str:
    explicit = _first_value(materials, "project_status", "case_stage", limit=40)
    if explicit:
        return explicit
    combined = f"{story_text} {' '.join(item.title for item in materials)}"
    if re.search(r"已交付|完工|竣工", combined):
        return "已完工"
    if re.search(r"施工中|放线|拆砌|施工图|水电改造|水电阶段|瓦工阶段|木工阶段", combined):
        return "施工中"
    if re.search(r"开工", combined):
        return "开工"
    return "未说明"


@dataclass(frozen=True)
class CaseEvidence:
    material_id: int
    fact: str
    evidence_excerpt: str


@dataclass(frozen=True)
class CaseStoryDossier:
    story_key: str
    public_title: str
    project_reference: str
    project_status: str
    homeowner_goal: str
    original_condition: str
    core_conflict: str
    design_reasoning: str
    construction_actions: str
    visible_result: str
    reader_takeaway: str
    suitable_topics: tuple[str, ...]
    privacy_boundary: tuple[str, ...]
    evidence_material_ids: tuple[int, ...]
    source_files: tuple[str, ...]
    evidence: tuple[CaseEvidence, ...]
    source_story_material: str
    concrete_details: tuple[str, ...]
    completeness_score: int
    is_article_ready: bool

    def to_editorial_payload(self, key: str) -> dict[str, Any]:
        return {
            "key": key,
            "story_key": self.story_key,
            "public_title": self.public_title,
            "known_project_fact": self.project_reference,
            "project_status": self.project_status,
            "homeowner_goal": self.homeowner_goal,
            "original_problem": self.original_condition,
            "core_conflict": self.core_conflict,
            "design_reasoning": self.design_reasoning,
            "implemented_action": self.construction_actions,
            "visible_result": self.visible_result,
            "reader_takeaway": self.reader_takeaway,
            "suitable_topics": list(self.suitable_topics),
            "privacy_boundary": list(self.privacy_boundary),
            "approved_case_facts": [
                {
                    "material_id": item.material_id,
                    "fact": item.fact,
                    "evidence_excerpt": item.evidence_excerpt,
                }
                for item in self.evidence
            ],
            "evidence_material_ids": list(self.evidence_material_ids),
            "source_story_material": self.source_story_material,
            "available_concrete_details": list(self.concrete_details),
            "source_files": list(self.source_files),
            "source_file": self.source_files[0] if self.source_files else "",
            "completeness_score": self.completeness_score,
            "is_article_ready": self.is_article_ready,
        }


def _build_dossier(
    story_key: str,
    materials: list[Material],
    source_map: dict[str, Material],
) -> CaseStoryDossier:
    source_files = tuple(dict.fromkeys(_source_file(item) for item in materials if _source_file(item)))
    transcripts = tuple(
        transcript
        for source_file in source_files
        if (source := source_map.get(source_file)) is not None
        if (transcript := _source_transcript(source))
    )
    story_material = "\n\n".join(dict.fromkeys(transcripts))
    project_reference = _first_value(materials, "project_reference", limit=180) or materials[0].title
    public_title = _first_value(materials, "case_story_title", limit=100) or project_reference
    homeowner_goal = _first_value(materials, "homeowner_goal")
    original_condition = _first_value(materials, "original_condition", "original_problem")
    core_conflict = _first_value(materials, "core_conflict")
    design_reasoning = _first_value(materials, "design_reasoning")
    construction_actions = _first_value(materials, "construction_actions", "implemented_solution")
    visible_result = _first_value(materials, "visible_result")
    reader_takeaway = _first_value(materials, "reader_takeaway")
    suitable_topics = tuple(
        dict.fromkeys(
            topic
            for material in materials
            for topic in _list_value(_metadata(material).get("suitable_topics") or _metadata(material).get("suitable_topic"))
        )
    )
    privacy_boundary = tuple(
        dict.fromkeys(
            boundary
            for material in materials
            for boundary in _list_value(_metadata(material).get("privacy_boundary"))
        )
    )
    evidence: list[CaseEvidence] = []
    for material in materials:
        metadata = _metadata(material)
        fact = _compact(metadata.get("project_reference") or material.title, 240)
        if not fact:
            continue
        evidence.append(
            CaseEvidence(
                material_id=int(material.id or 0),
                fact=fact,
                evidence_excerpt=_compact(metadata.get("source_excerpt"), 700),
            )
        )

    concrete_details = tuple(term for term in CASE_DETAIL_TERMS if term in story_material)
    action_hits = len(ACTION_RE.findall(story_material))
    status = _project_status(materials, story_material)
    score = 1 if project_reference else 0
    score += 1 if status != "未说明" else 0
    score += 1 if homeowner_goal else 0
    score += 2 if original_condition else 0
    score += 2 if core_conflict else 0
    score += 2 if design_reasoning else 0
    score += 2 if construction_actions else 0
    score += 2 if visible_result else 0
    score += 1 if reader_takeaway else 0
    # A short transcript can still carry a complete on-site sequence when it
    # names several concrete conditions and actions. Award the base narrative
    # point from 80 characters; the separate detail/action checks keep generic
    # one-liners from being promoted as article-ready stories.
    score += 3 if len(story_material) >= 300 else (1 if len(story_material) >= 80 else 0)
    score += 2 if len(concrete_details) >= 4 else 0
    score += 2 if action_hits >= 3 else 0
    score += 1 if len(evidence) >= 2 else 0
    is_article_ready = score >= 8 and status != "开工"
    return CaseStoryDossier(
        story_key=story_key,
        public_title=public_title,
        project_reference=project_reference,
        project_status=status,
        homeowner_goal=homeowner_goal,
        original_condition=original_condition,
        core_conflict=core_conflict,
        design_reasoning=design_reasoning,
        construction_actions=construction_actions,
        visible_result=visible_result,
        reader_takeaway=reader_takeaway,
        suitable_topics=suitable_topics,
        privacy_boundary=privacy_boundary,
        evidence_material_ids=tuple(item.material_id for item in evidence),
        source_files=source_files,
        evidence=tuple(evidence),
        source_story_material=story_material,
        concrete_details=concrete_details,
        completeness_score=score,
        is_article_ready=is_article_ready,
    )


def build_case_story_dossiers(
    case_materials: list[Material],
    source_materials: list[Material] | None = None,
) -> list[CaseStoryDossier]:
    """Group atomic evidence by an explicit story key, falling back to source file."""

    groups: dict[str, list[Material]] = {}
    for material in case_materials:
        groups.setdefault(_case_story_key(material), []).append(material)
    source_map = {
        _source_file(material): material
        for material in (source_materials or [])
        if _source_file(material)
    }
    dossiers = [
        _build_dossier(story_key, materials, source_map)
        for story_key, materials in groups.items()
    ]
    return sorted(
        dossiers,
        key=lambda item: (-item.completeness_score, item.public_title, item.story_key),
    )
