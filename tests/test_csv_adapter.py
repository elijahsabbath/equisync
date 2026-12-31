"""Tests for CSV/Excel column mapping, validation, and alert export."""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from connectors.csv_adapter import CSVExcelConnector, ColumnMapping
from connectors.rest_webhook_adapter import (
    RESTWebhookConnector,
    SAPSuccessFactorsConnector,
    WorkdayConnector,
)
from engine.auditor import run_audit
from models.config import Settings

ROOT = Path(__file__).resolve().parent.parent


def test_import_sample_payroll_csv():
    connector = CSVExcelConnector(source_path=ROOT / "data" / "sample_payroll.csv")
    employees = connector.fetch_employees()

    assert connector.last_total_rows == 40
    assert len(employees) == 40
    assert connector.last_errors == []

    # Verify rows with blank compa_ratio are imported with compa_ratio=None for derivation
    emp_1008 = next(e for e in employees if e.employee_id == "EMP-1008")
    assert emp_1008.compa_ratio is None
    assert emp_1008.currency == "USD"


def test_custom_json_mapping_with_multiplier_and_default_currency():
    csv_text = (
        "Employee #,Division,Job Title,Pay Grade,Annual Base Pay,Annual Review Score,Years of Service\n"
        'E-1,Engineering,Backend Engineer,L4,"$140,000",4.5,2.5\n'
        'E-2,Product,Product Manager,L3,"$115,000",3.9,1.0\n'
    )
    mapping_path = ROOT / "connectors" / "mappings" / "sample_hris.json"
    connector = CSVExcelConnector(
        source_bytes=csv_text.encode("utf-8"),
        filename="export.csv",
        mapping=mapping_path,
    )
    employees = connector.fetch_employees()

    assert len(employees) == 2
    assert connector.last_errors == []
    assert employees[0].employee_id == "E-1"
    assert employees[0].base_pay == 140000.0
    assert employees[0].tenure_months == 30  # 2.5 years * 12
    assert employees[0].currency == "USD"  # applied from defaults


def test_custom_yaml_mapping_and_row_validation_errors():
    yaml_mapping = """
fields:
  employee_id: Worker Code
  department: Org
  role: Title
  level: Grade
  base_pay: Comp
  performance_rating: Score
  tenure_months: Months
defaults:
  currency: EUR
"""
    csv_text = (
        "Worker Code,Org,Title,Grade,Comp,Score,Months\n"
        "W-10,Sales,AE,L3,90000,4.2,24\n"
        "W-11,Sales,AE,L3,-5000,4.0,12\n"
        "W-12,Sales,AE,L3,not-a-number,3.8,10\n"
    )
    mapping = ColumnMapping.from_text(yaml_mapping, fmt="yaml")
    connector = CSVExcelConnector(
        source_bytes=csv_text.encode("utf-8"),
        filename="custom.csv",
        mapping=mapping,
    )
    employees = connector.fetch_employees()

    assert len(employees) == 1
    assert employees[0].employee_id == "W-10"
    assert employees[0].currency == "EUR"
    assert len(connector.last_errors) == 2


def test_excel_roundtrip_import_and_alert_export(tmp_path: Path):
    df = pd.DataFrame(
        [
            {
                "employee_id": "X-1",
                "department": "Engineering",
                "role": "SWE",
                "level": "L4",
                "base_pay": 150000,
                "compa_ratio": 1.0,
                "performance_rating": 4.0,
                "tenure_months": 30,
                "currency": "USD",
            },
            {
                "employee_id": "X-2",
                "department": "Engineering",
                "role": "SWE",
                "level": "L4",
                "base_pay": 120000,
                "compa_ratio": 0.80,
                "performance_rating": 4.8,
                "tenure_months": 34,
                "currency": "USD",
            },
        ]
    )
    xlsx_buf = io.BytesIO()
    with pd.ExcelWriter(xlsx_buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)

    export_file = tmp_path / "alerts.xlsx"
    connector = CSVExcelConnector(
        source_bytes=xlsx_buf.getvalue(),
        filename="payroll.xlsx",
        export_path=export_file,
    )
    employees = connector.fetch_employees()
    assert len(employees) == 2

    report = run_audit(employees, Settings())
    delivery = connector.push_audit_alerts(report.alerts)
    assert delivery.success is True
    assert delivery.delivered_count == len(report.alerts)
    assert export_file.exists()

    exported_df = pd.read_excel(export_file)
    assert "X-2" in exported_df["employee_id"].tolist()


def test_rest_webhook_dry_run_and_enterprise_stubs():
    connector = RESTWebhookConnector(dry_run=True, webhook_secret="test-secret")
    sig = connector.sign_payload(b'{"hello":"world"}')
    assert sig is not None and sig.startswith("sha256=")

    delivery = connector.push_audit_alerts([])
    assert delivery.success is True
    assert delivery.details["signed"] is True

    try:
        SAPSuccessFactorsConnector().fetch_employees()
        assert False, "Expected NotImplementedError for unconfigured SAP stub"
    except NotImplementedError:
        pass

    try:
        WorkdayConnector().fetch_employees()
        assert False, "Expected NotImplementedError for unconfigured Workday stub"
    except NotImplementedError:
        pass
