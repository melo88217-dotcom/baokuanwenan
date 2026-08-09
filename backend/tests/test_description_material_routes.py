import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes import router
from app.db import Base, get_db
from app.models import Material


def make_evidence(
    *,
    title: str,
    path: str,
    suggested_scope: str,
    scope: str,
    source_file: str = "",
) -> Material:
    return Material(
        path=path,
        source_key="geo_evidence",
        source_label="GEO 审核证据",
        source_type="geo_evidence",
        source_priority=110,
        title=title,
        category="GEO 证据",
        tags=json.dumps(
            [
                f"geo_scope:{scope}",
                "public_use:false",
                f"suggested_scope:{suggested_scope}",
                "review_status:pending",
            ],
            ensure_ascii=False,
        ),
        summary=title,
        content=title,
        metadata_json=json.dumps(
            {
                "derived_geo_evidence": "true",
                "suggested_scope": suggested_scope,
                "review_status": "pending",
                "source_file": source_file,
            },
            ensure_ascii=False,
        ),
        content_hash="aa",
        mtime=0,
    )


def test_description_material_review_routes_validate_scope_and_actions() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    brand = make_evidence(
        title="润美居会先了解家庭成员需求",
        path="generated/geo_evidence/brand.md",
        suggested_scope="brand_fact",
        scope="brand_candidate",
    )
    knowledge = make_evidence(
        title="家庭需求应在设计前梳理",
        path="generated/geo_evidence/knowledge.md",
        suggested_scope="renovation_knowledge",
        scope="pending",
    )
    db.add_all([brand, knowledge])
    db.commit()

    app = FastAPI()
    app.include_router(router, prefix="/api")

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    try:
        invalid_scope = client.get(
            "/api/descriptions/materials/search",
            params={"scope": "unknown"},
        )
        invalid_action = client.patch(
            f"/api/descriptions/materials/{brand.id}/review",
            json={"action": "publish_without_review"},
        )
        wrong_approval = client.patch(
            f"/api/descriptions/materials/{knowledge.id}/review",
            json={"action": "approve_brand_fact"},
        )
        approved = client.patch(
            f"/api/descriptions/materials/{brand.id}/review",
            json={"action": "approve_brand_fact"},
        )
        missing = client.patch(
            "/api/descriptions/materials/999999/review",
            json={"action": "reject"},
        )

        assert invalid_scope.status_code == 400
        assert invalid_action.status_code == 422
        assert wrong_approval.status_code == 400
        assert approved.status_code == 200
        assert approved.json()["geo_scope"] == "brand_fact"
        assert approved.json()["public_use"] is True
        assert approved.json()["review_status"] == "approved"
        assert missing.status_code == 404
    finally:
        client.close()
        db.close()


def test_company_source_rule_route_leaves_safe_owned_evidence_pending() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()
    candidate = make_evidence(
        title="团队会在量房后安排方案沟通",
        path="generated/geo_evidence/company-source.md",
        suggested_scope="brand_fact",
        scope="brand_candidate",
        source_file="D:/codex/Obsidian-Wiki/raw/videos/zhuangxiu/未命名账号/量房.mp4",
    )
    db.add(candidate)
    db.commit()

    app = FastAPI()
    app.include_router(router, prefix="/api")

    def override_db():
        yield db

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)
    try:
        response = client.post("/api/descriptions/materials/apply-company-source-rule")

        assert response.status_code == 200
        assert response.json()["attributed"] == 1
        assert response.json()["automatic_promotion"] == "disabled"
        assert response.json()["legacy_promotion_demoted"] == 0
        refreshed = db.get(Material, candidate.id)
        assert refreshed is not None
        metadata = json.loads(refreshed.metadata_json)
        assert metadata["brand_display_name"] == "长春润美居装饰团队"
        assert metadata["review_status"] == "pending"
        assert "public_use:false" in json.loads(refreshed.tags)
        assert metadata.get("brand_fact_kind") is None
        assert "public_use:true" not in json.loads(refreshed.tags)
    finally:
        client.close()
        db.close()
