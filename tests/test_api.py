"""FastAPI smoke tests using an isolated temporary SQLite database."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from api.main import create_app
from models import database

ROOT = Path(__file__).resolve().parent.parent


def _make_client(tmp_path: Path):
    test_db = tmp_path / "test_equisync.db"
    test_engine = database.build_engine(f"sqlite:///{test_db}")
    database.engine = test_engine
    database.SessionLocal.configure(bind=test_engine)
    database.init_db(test_engine)
    app = create_app()
    return TestClient(app)


def test_api_end_to_end_workflow(tmp_path: Path):
    with _make_client(tmp_path) as client:
        # Health & Swagger docs
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["employee_count"] == 40

        docs = client.get("/docs")
        assert docs.status_code == 200

        connectors = client.get("/connectors")
        assert connectors.status_code == 200
        ids = {c["id"] for c in connectors.json()}
        assert {"csv", "excel", "rest", "sap_successfactors", "workday"}.issubset(ids)

        # Audit + dry-run webhook push
        audit = client.post("/audit", json={"push_alerts": True, "dry_run_webhook": True})
        assert audit.status_code == 200
        audit_body = audit.json()
        assert audit_body["report"]["summary"]["total_employees"] == 40
        assert audit_body["alert_delivery"]["success"] is True

        # Export CSV
        export = client.get("/audit/export?format=csv")
        assert export.status_code == 200
        assert "employee_id" in export.text

        # Ripple Effect Simulator
        sim = client.post("/simulate-raise", json={"employee_id": "EMP-1004", "raise_percent": 18})
        assert sim.status_code == 200
        assert sim.json()["new_base_pay"] > sim.json()["old_base_pay"]

        # Budget Plan (POST + GET query-string coercion & validation)
        plan = client.post("/budget-plan", json={"quarters": 4, "strategy": "risk_prioritized"})
        assert plan.status_code == 200
        assert len(plan.json()["schedule"]) == 4

        plan_get = client.get("/budget-plan?quarters=2&strategy=even")
        assert plan_get.status_code == 200
        assert len(plan_get.json()["schedule"]) == 2

        plan_bad = client.get("/budget-plan?quarters=3&strategy=even")
        assert plan_bad.status_code == 400

        # CSV Upload via /import
        sample_csv = (ROOT / "data" / "sample_payroll.csv").read_bytes()
        imp = client.post(
            "/import",
            files={"file": ("sample_payroll.csv", sample_csv, "text/csv")},
        )
        assert imp.status_code == 200
        assert imp.json()["imported_count"] == 40
        assert imp.json()["updated_count"] == 40
