"""EquiSync v0.1 — FastAPI universal REST API."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.deps import (
    Settings,
    get_db,
    get_settings,
    load_employees,
    save_audit_snapshot,
    upsert_employees,
)
from api.schemas import (
    AuditAPIResponse,
    AuditRequest,
    BudgetPlanRequest,
    ConnectorInfo,
    HealthResponse,
    JSONImportRequest,
    SimulateRaiseRequest,
)
from connectors.csv_adapter import CSVExcelConnector, ColumnMapping
from connectors.registry import list_connectors
from connectors.rest_webhook_adapter import RESTWebhookConnector
from engine.auditor import run_audit
from engine.budget import build_budget_plan
from engine.simulator import simulate_raise
from models.database import EmployeeORM, SessionLocal, init_db
from models.schema import (
    AmortizationStrategy,
    BudgetPlanResult,
    EmployeeCompensation,
    ImportResult,
    RippleSimulationResult,
)

BASE_DIR = Path(__file__).resolve().parent.parent
MAPPINGS_DIR = BASE_DIR / "connectors" / "mappings"
FRONTEND_DIR = BASE_DIR / "frontend"


def _seed_sample_data_if_needed(settings: Settings) -> None:
    if not settings.auto_seed_sample:
        return
    sample_path = Path(settings.sample_data_path)
    if not sample_path.is_absolute():
        sample_path = BASE_DIR / sample_path
    if not sample_path.exists():
        return

    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(EmployeeORM)) or 0
        if count > 0:
            return
        connector = CSVExcelConnector(source_path=sample_path)
        employees = connector.fetch_employees()
        if employees:
            upsert_employees(db, employees, source_system="sample_seed")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    init_db()
    _seed_sample_data_if_needed(settings)
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EquiSync API",
        description=(
            "Open-source, integration-ready pay equity auditing engine. "
            "Plug in CSV/Excel exports, REST APIs, SAP SuccessFactors, Workday, or custom SQL sources "
            "using the canonical employee compensation schema."
        ),
        version=settings.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.parsed_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if FRONTEND_DIR.exists():
        app.mount("/app", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

    @app.get("/", include_in_schema=False)
    def root():
        if FRONTEND_DIR.exists():
            return RedirectResponse(url="/app/")
        return RedirectResponse(url="/docs")

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    def health_check(
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> HealthResponse:
        count = db.scalar(select(func.count()).select_from(EmployeeORM)) or 0
        # Mask credentials if a non-SQLite DB URL is configured
        safe_url = cfg.database_url.split("@")[-1] if "@" in cfg.database_url else cfg.database_url
        return HealthResponse(
            status="ok",
            app_name=cfg.app_name,
            version=cfg.app_version,
            employee_count=count,
            reporting_currency=cfg.reporting_currency,
            database_url=safe_url,
        )

    @app.get("/connectors", response_model=List[ConnectorInfo], tags=["Connectors"])
    def get_connectors() -> List[ConnectorInfo]:
        return [ConnectorInfo(**item) for item in list_connectors()]

    @app.get("/employees", response_model=List[EmployeeCompensation], tags=["Employees"])
    def get_employees(
        department: Optional[str] = Query(default=None),
        role: Optional[str] = Query(default=None),
        level: Optional[str] = Query(default=None),
        db: Session = Depends(get_db),
    ) -> List[EmployeeCompensation]:
        return load_employees(db, department=department, role=role, level=level)

    @app.post("/import", response_model=ImportResult, tags=["Import"])
    async def import_payroll_file(
        file: UploadFile = File(..., description="CSV or Excel (.xlsx/.xls) payroll export."),
        mapping_file: Optional[UploadFile] = File(
            default=None,
            description="Optional YAML or JSON column mapping file.",
        ),
        mapping_preset: Optional[str] = Form(
            default=None,
            description="Optional built-in mapping preset filename in connectors/mappings/ (e.g., default.yaml, sample_hris.json).",
        ),
        db: Session = Depends(get_db),
    ) -> ImportResult:
        if not file.filename:
            raise HTTPException(status_code=400, detail="Uploaded file must have a filename.")

        raw_bytes = await file.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        mapping: Optional[ColumnMapping] = None
        if mapping_file is not None and mapping_file.filename:
            mapping_bytes = await mapping_file.read()
            fmt = Path(mapping_file.filename).suffix.lstrip(".") or "yaml"
            try:
                mapping = ColumnMapping.from_text(mapping_bytes.decode("utf-8"), fmt=fmt)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Invalid mapping file: {exc}") from exc
        elif mapping_preset:
            preset_path = (MAPPINGS_DIR / Path(mapping_preset).name).resolve()
            if not preset_path.exists() or preset_path.parent != MAPPINGS_DIR.resolve():
                raise HTTPException(status_code=404, detail=f"Mapping preset '{mapping_preset}' not found.")
            mapping = ColumnMapping.from_file(preset_path)

        connector = CSVExcelConnector(
            source_bytes=raw_bytes,
            filename=file.filename,
            mapping=mapping,
        )
        try:
            employees = connector.fetch_employees()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Failed to parse payroll file: {exc}") from exc

        inserted, updated = upsert_employees(db, employees, source_system=f"upload:{file.filename}")
        return ImportResult(
            source=file.filename,
            total_rows=connector.last_total_rows,
            imported_count=len(employees),
            inserted_count=inserted,
            updated_count=updated,
            failed_count=len(connector.last_errors),
            errors=connector.last_errors,
        )

    @app.post("/import/json", response_model=ImportResult, tags=["Import"])
    def import_payroll_json(
        payload: JSONImportRequest,
        db: Session = Depends(get_db),
    ) -> ImportResult:
        inserted, updated = upsert_employees(db, payload.employees, source_system=payload.source)
        return ImportResult(
            source=payload.source,
            total_rows=len(payload.employees),
            imported_count=len(payload.employees),
            inserted_count=inserted,
            updated_count=updated,
            failed_count=0,
            errors=[],
        )

    @app.post("/audit", response_model=AuditAPIResponse, tags=["Audit"])
    def run_equity_audit(
        request: AuditRequest = AuditRequest(),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> AuditAPIResponse:
        employees = request.employees if request.employees is not None else load_employees(db)
        if not employees:
            raise HTTPException(
                status_code=400,
                detail="No employees found. Import payroll data via POST /import first.",
            )

        try:
            report = run_audit(employees, cfg)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        snapshot_id = save_audit_snapshot(db, report).id if request.persist_snapshot else None

        delivery = None
        if request.push_alerts:
            webhook_url = request.webhook_url or cfg.default_webhook_url
            connector = RESTWebhookConnector(
                webhook_url=webhook_url,
                webhook_secret=cfg.webhook_secret,
                timeout_seconds=cfg.webhook_timeout_seconds,
                dry_run=request.dry_run_webhook or not bool(webhook_url),
            )
            try:
                delivery = connector.push_audit_alerts(report.alerts)
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"Webhook delivery failed: {exc}") from exc

        return AuditAPIResponse(
            report=report,
            snapshot_id=snapshot_id,
            alert_delivery=delivery,
        )

    @app.get("/audit", response_model=AuditAPIResponse, tags=["Audit"])
    def get_equity_audit(
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> AuditAPIResponse:
        return run_equity_audit(AuditRequest(persist_snapshot=False), db=db, cfg=cfg)

    @app.get("/audit/export", tags=["Audit"])
    def export_audit_alerts(
        fmt: Literal["csv", "xlsx"] = Query(default="csv", alias="format"),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> Response:
        employees = load_employees(db)
        if not employees:
            raise HTTPException(status_code=400, detail="No employees available to export.")
        report = run_audit(employees, cfg)
        connector = CSVExcelConnector()
        data = connector.export_alerts_bytes(report.alerts, fmt=fmt)
        media_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            if fmt == "xlsx"
            else "text/csv; charset=utf-8"
        )
        return Response(
            content=data,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="equisync_audit_alerts.{fmt}"'},
        )

    @app.post("/simulate-raise", response_model=RippleSimulationResult, tags=["Simulation"])
    def simulate_employee_raise(
        request: SimulateRaiseRequest,
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> RippleSimulationResult:
        employees = request.employees if request.employees is not None else load_employees(db)
        if not employees:
            raise HTTPException(status_code=400, detail="No employees available for simulation.")
        try:
            return simulate_raise(
                employees=employees,
                employee_id=request.employee_id,
                settings=cfg,
                proposed_base_pay=request.proposed_base_pay,
                raise_amount=request.raise_amount,
                raise_percent=request.raise_percent,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/budget-plan", response_model=BudgetPlanResult, tags=["Budget"])
    def create_budget_plan(
        request: BudgetPlanRequest = BudgetPlanRequest(),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> BudgetPlanResult:
        employees = request.employees if request.employees is not None else load_employees(db)
        if not employees:
            raise HTTPException(status_code=400, detail="No employees available for budget planning.")
        try:
            report = run_audit(employees, cfg)
            return build_budget_plan(
                report=report,
                quarters=request.quarters,
                strategy=request.strategy,
                department=request.department,
                min_severity=request.min_severity,
                min_risk_score=request.min_risk_score,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/budget-plan", response_model=BudgetPlanResult, tags=["Budget"])
    def get_budget_plan(
        quarters: int = Query(default=4, description="Amortization window: 1, 2, or 4 quarters."),
        strategy: AmortizationStrategy = Query(default="risk_prioritized"),
        department: Optional[str] = Query(default=None),
        db: Session = Depends(get_db),
        cfg: Settings = Depends(get_settings),
    ) -> BudgetPlanResult:
        if quarters not in (1, 2, 4):
            raise HTTPException(status_code=400, detail="quarters must be 1, 2, or 4.")
        return create_budget_plan(
            BudgetPlanRequest(quarters=quarters, strategy=strategy, department=department),
            db=db,
            cfg=cfg,
        )

    return app


app = create_app()
