# EquiSync v0.1

Open-source, integration-ready pay equity auditing engine built with **Python**, **FastAPI**, and **SQLite/SQLAlchemy**.

EquiSync isolates external HRIS/payroll systems behind a canonical compensation schema and pluggable adapter layer so **SAP SuccessFactors, Workday, BambooHR, Zoho People, Excel, or custom SQL databases** can plug in without modifying the core audit logic.

> **Important Note on Metrics:** All flight-risk scores, estimated turnover exposure figures, expected attrition losses, and ROI multiples (such as the sample `5.92x` output on `data/sample_payroll.csv`) are **configurable heuristic estimates generated on synthetic data** for planning and demonstration. They are **not** empirically validated HR or actuarial benchmarks.

---

## Architecture

- **`models/`** — Canonical `EmployeeCompensation` schema (`schema.py`), SQLAlchemy ORM (`database.py`), and environment config (`config.py`).
- **`connectors/`** — Pluggable adapter pattern:
  - `base.py`: Abstract `PayrollConnector` (`fetch_employees()`, `push_audit_alerts()`).
  - `csv_adapter.py`: Working CSV/Excel importer & alert exporter with YAML/JSON column mapping (`connectors/mappings/`).
  - `rest_webhook_adapter.py`: Generic REST/JSON API importer & HMAC-signed outbound webhook pusher, plus extension stubs for `SAPSuccessFactorsConnector` and `WorkdayConnector`.
  - `registry.py`: Connector discovery & factory.
- **`engine/`** — Pure, non-mutating analytics engine:
  - `equity.py`: Role/level band statistics, outlier & performance-pay inversion detection, and 0–100 **Equity Health Score**.
  - `flight_risk.py`: Configurable predictive flight-risk heuristic & estimated turnover cost per employee.
  - `simulator.py`: **Ripple Effect Simulator** showing band median, peer compa-ratio, and department equity shifts before approving a raise.
  - `budget.py`: **CFO Budget Amortization** splitting remediation across `1`, `2`, or `4` quarters (`risk_prioritized` or `even`).
  - `auditor.py`: End-to-end orchestrator returning `AuditReport`.
- **`api/`** — Universal FastAPI REST service with OpenAPI/Swagger UI at `/docs` and ReDoc at `/redoc`.
- **`frontend/`** — Static HTML/CSS/JS dashboard served at `/app` calling relative API routes (zero build step, zero CDN dependency).
- **`data/sample_payroll.csv`** — 40 strictly fictional employee records auto-seeded on first start when `AUTO_SEED_SAMPLE=true`.

---

## Quickstart (Local)

```bash
# 1. Create and activate a virtual environment
python -m venv venv
# Windows (PowerShell): .\venv\Scripts\Activate.ps1
# macOS/Linux:          source venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Copy environment template (optional)
cp .env.example .env

# 4. Run the API + dashboard
uvicorn api.main:app --reload
```

Open:
- **Dashboard:** `/app` (e.g., `http://localhost:8000/app`)
- **Swagger / OpenAPI Docs:** `/docs`
- **ReDoc:** `/redoc`

---

## Quickstart (Docker)

```bash
docker build -t equisync:0.1 .
docker run -p 8000:8000 equisync:0.1
```

---

## Core API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Service status, DB count, reporting currency |
| `GET` | `/connectors` | Lists registered adapters and stubs |
| `GET` | `/employees` | Lists canonical employees (filters: `department`, `role`, `level`) |
| `POST` | `/import` | Upload CSV/Excel export (+ optional YAML/JSON column mapping file or preset) |
| `POST` | `/import/json` | Push canonical employee JSON records directly from REST workflows |
| `POST` | `/audit` | Run equity audit, persist snapshot, optionally push outbound webhook alerts |
| `GET` | `/audit/export?format=csv` | Download flagged alerts as `csv` or `xlsx` |
| `POST` | `/simulate-raise` | Run non-mutating Ripple Effect Simulator |
| `POST` / `GET` | `/budget-plan` | Split remediation cost across `1`, `2`, or `4` quarters |

### Example: Simulate a Raise

```bash
curl -X POST http://localhost:8000/simulate-raise \
  -H "Content-Type: application/json" \
  -d '{"employee_id": "EMP-1004", "proposed_base_pay": 114000}'
```

### Example: CFO Budget Amortization (4 Quarters, Risk-Prioritized)

```bash
curl -X POST http://localhost:8000/budget-plan \
  -H "Content-Type: application/json" \
  -d '{"quarters": 4, "strategy": "risk_prioritized"}'
```

---

## Mapping Any CSV or Excel Export (Zero Code)

Pass a YAML or JSON mapping file to `POST /import` alongside your export. See [`connectors/mappings/default.yaml`](connectors/mappings/default.yaml) and [`connectors/mappings/sample_hris.json`](connectors/mappings/sample_hris.json) for examples:

```json
{
  "fields": {
    "employee_id": ["Employee #"],
    "department": ["Division"],
    "role": ["Job Title"],
    "level": ["Pay Grade"],
    "base_pay": ["Annual Base Pay"],
    "performance_rating": ["Annual Review Score"],
    "tenure_months": ["Years of Service"]
  },
  "defaults": { "currency": "USD" },
  "multipliers": { "tenure_months": 12 }
}
```

If `compa_ratio` is missing or blank, EquiSync automatically derives it from the `(role, level)` band median. Malformed rows are reported in `errors` without crashing valid rows.

---

## Writing a New Connector

1. Create a module in `connectors/` (e.g., `connectors/bamboohr_adapter.py`).
2. Subclass `PayrollConnector` from `connectors/base.py` and implement:
   - `fetch_employees() -> List[EmployeeCompensation]`
   - `push_audit_alerts(alerts: List[AuditAlert]) -> DeliveryResult`
3. Register the class in `connectors/registry.py` (`CONNECTOR_REGISTRY["<id>"] = YourConnector`).

No changes to `engine/` or `api/main.py` are required.

---

## Running Tests

```bash
pytest -v
```

---

## Roadmap (v0.2)

- Full **SAP SuccessFactors OData v2/v4** connector (`EmpCompensation`, `EmpJob`, and rating joins with OAuth2 SAML Bearer flow)
- Full **Workday RaaS / REST Compensation** connector with pagination and ISU token refresh
- **Agentic negotiation workflows** for manager compensation reviews, approval routing, and policy-aware remediation drafting
- PostgreSQL reference deployment profile and role-based access control (RBAC)

---

## License

Licensed under the [MIT License](LICENSE).
