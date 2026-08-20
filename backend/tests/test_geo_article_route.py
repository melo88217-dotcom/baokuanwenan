from datetime import datetime
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.api.routes as api_routes
from app.db import Base, get_db
from app.models import Material


def generated_result(evidence_bindings=None) -> dict:
    return {
        "title": "长春装修公司怎么选",
        "article_markdown": "# 长春装修公司怎么选",
        "article_html": "<h1>长春装修公司怎么选</h1>",
        "schema_json_ld": {"article": {}},
        "sources": [],
        "evidence_bindings": evidence_bindings or [],
        "publication_checklist": ["发布到可公开网页"],
        "doubao_retest_plan": ["复测问题：长春装修公司怎么选"],
        "geo_readiness": {"total": 40, "publication_ready": False, "blocking_reasons": ["待补齐"], "items": []},
        "model": "local-evidence-template",
        "web_research_used": False,
    }


def make_material(material_id: int, title: str) -> Material:
    return Material(
        id=material_id,
        path=f"D:/vault/{material_id}.md",
        source_key="domain_knowledge",
        source_label="test",
        source_type="domain_knowledge",
        source_priority=100,
        title=title,
        category="GEO 品牌事实",
        tags=json.dumps(["geo_scope:brand_fact", "public_use:true"], ensure_ascii=False),
        summary=title,
        content=title,
        metadata_json="{}",
        content_hash=f"{material_id:064x}",
        mtime=0,
        updated_at=datetime.now(),
    )


def build_test_app(db):
    app = FastAPI()
    app.include_router(api_routes.router, prefix="/api")

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    return app


def test_geo_article_route_returns_the_article_package(monkeypatch) -> None:
    async def fake_generate(payload, brand_facts, cases, knowledge_materials, **kwargs):
        return generated_result()

    monkeypatch.setattr(api_routes, "generate_geo_article", fake_generate)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSession = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    client = TestClient(build_test_app(db))
    try:
        response = client.post("/api/geo-articles/generate", json={"primary_question": "长春装修公司怎么选？", "use_web_research": False})
        assert response.status_code == 200
        assert response.json()["title"] == "长春装修公司怎么选"
        assert response.json()["geo_readiness"]["publication_ready"] is False
    finally:
        client.close()
        db.close()


def test_geo_article_route_rejects_a_whitespace_question() -> None:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSession = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    client = TestClient(build_test_app(db))
    try:
        response = client.post("/api/geo-articles/generate", json={"primary_question": "   "})

        assert response.status_code == 400
        assert response.json()["detail"] == {
            "code": "question_required",
            "message": "请先填写业主会自然搜索的问题。",
        }
    finally:
        client.close()
        db.close()


def test_geo_article_route_returns_only_evidence_bound_to_the_article(monkeypatch) -> None:
    primary = make_material(11, "正文采用的事实")
    supporting = make_material(12, "同一案例的补充证据")
    unused = make_material(13, "候选池中未采用的事实")
    blocked = make_material(14, "未通过公开核验的资料")
    context = SimpleNamespace(
        brand_facts=[primary, unused],
        cases=[supporting],
        case_source_materials=[],
        renovation_knowledge=[],
        blocked=[blocked],
    )

    async def fake_generate(payload, brand_facts, cases, knowledge_materials, **kwargs):
        return generated_result(
            [
                {
                    "material_id": 11,
                    "title": primary.title,
                    "claim": "正文采用的事实",
                    "evidence_type": "brand_fact",
                    "supporting_material_ids": [12],
                    "source_file": "",
                }
            ]
        )

    monkeypatch.setattr(api_routes, "get_geo_article_context_materials", lambda *args, **kwargs: context)
    monkeypatch.setattr(api_routes, "generate_geo_article", fake_generate)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSession = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    client = TestClient(build_test_app(db))
    try:
        response = client.post(
            "/api/geo-articles/generate",
            json={"primary_question": "长春装修公司怎么选？", "use_web_research": False},
        )

        assert response.status_code == 200
        assert {item["id"] for item in response.json()["brand_evidence"]} == {11, 12}
        assert {item["id"] for item in response.json()["blocked_evidence"]} == {14}
    finally:
        client.close()
        db.close()
