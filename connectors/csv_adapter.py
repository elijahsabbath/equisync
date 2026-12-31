"""Configurable CSV and Excel connector with YAML/JSON column mapping."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

import pandas as pd
import yaml
from pydantic import BaseModel, Field, ValidationError

from connectors.base import PayrollConnector
from models.schema import (
    AuditAlert,
    DeliveryResult,
    EmployeeCompensation,
    RowValidationError,
)


CANONICAL_FIELDS = (
    "employee_id",
    "department",
    "role",
    "level",
    "base_pay",
    "compa_ratio",
    "performance_rating",
    "tenure_months",
    "currency",
)

DEFAULT_FIELD_MAP: Dict[str, List[str]] = {
    "employee_id": ["employee_id", "emp_id", "id", "worker_id"],
    "department": ["department", "dept", "team"],
    "role": ["role", "job_title", "title", "position"],
    "level": ["level", "grade", "band", "job_level"],
    "base_pay": ["base_pay", "salary", "annual_salary", "base_salary", "compensation"],
    "compa_ratio": ["compa_ratio", "compa", "comparatio"],
    "performance_rating": ["performance_rating", "perf_rating", "rating", "performance"],
    "tenure_months": ["tenure_months", "tenure", "months_of_service"],
    "currency": ["currency", "currency_code", "pay_currency"],
}


class ColumnMapping(BaseModel):
    """Declarative mapping from any vendor CSV/Excel export to EquiSync's schema."""

    fields: Dict[str, Union[str, List[str]]] = Field(
        default_factory=lambda: dict(DEFAULT_FIELD_MAP),
        description="Maps canonical field names to source column name(s) in priority order.",
    )
    defaults: Dict[str, Any] = Field(
        default_factory=lambda: {"currency": "USD"},
        description="Fallback default values when a column is missing or blank.",
    )
    multipliers: Dict[str, float] = Field(
        default_factory=dict,
        description="Optional numeric multipliers per canonical field (e.g., tenure_months: 12 for years).",
    )
    sheet_name: Optional[Union[str, int]] = Field(
        default=0,
        description="Excel sheet name or zero-based index.",
    )

    @classmethod
    def from_file(cls, path: Union[str, Path]) -> "ColumnMapping":
        """Load column mapping from a YAML or JSON file."""
        file_path = Path(path)
        content = file_path.read_text(encoding="utf-8")
        return cls.from_text(content, fmt=file_path.suffix.lstrip(".").lower())

    @classmethod
    def from_text(cls, content: str, fmt: str = "yaml") -> "ColumnMapping":
        """Parse column mapping from raw YAML or JSON string."""
        fmt_lower = fmt.lower()
        if fmt_lower == "json":
            raw = json.loads(content)
        elif fmt_lower in ("yaml", "yml"):
            raw = yaml.safe_load(content)
        else:
            # Try JSON first, then YAML fallback
            try:
                raw = json.loads(content)
            except json.JSONDecodeError:
                raw = yaml.safe_load(content)
        if not isinstance(raw, dict):
            raise ValueError("Column mapping file must define a YAML/JSON object.")
        return cls.model_validate(raw)


def _normalize_col(name: str) -> str:
    return str(name).strip().lower().replace(" ", "_").replace("-", "_")


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and pd.isna(value):
        return True
    if isinstance(value, str) and value.strip() == "":
        return True
    return False


class CSVExcelConnector(PayrollConnector):
    """Import employee payroll from CSV/Excel files and export audit alerts."""

    name = "csv_excel"
    description = "Working CSV/Excel importer and exporter with configurable YAML/JSON column mapping."

    def __init__(
        self,
        source_path: Optional[Union[str, Path]] = None,
        source_bytes: Optional[bytes] = None,
        filename: Optional[str] = None,
        mapping: Optional[Union[ColumnMapping, Dict[str, Any], str, Path]] = None,
        export_path: Optional[Union[str, Path]] = None,
    ) -> None:
        super().__init__()
        self.source_path = Path(source_path) if source_path else None
        self.source_bytes = source_bytes
        self.filename = filename or (self.source_path.name if self.source_path else "payroll.csv")
        self.export_path = Path(export_path) if export_path else Path("exports/audit_alerts.csv")
        self.mapping = self._resolve_mapping(mapping)

    @staticmethod
    def _resolve_mapping(
        mapping: Optional[Union[ColumnMapping, Dict[str, Any], str, Path]]
    ) -> ColumnMapping:
        if mapping is None:
            return ColumnMapping()
        if isinstance(mapping, ColumnMapping):
            return mapping
        if isinstance(mapping, dict):
            return ColumnMapping.model_validate(mapping)
        return ColumnMapping.from_file(mapping)

    def _read_dataframe(self) -> pd.DataFrame:
        ext = Path(self.filename).suffix.lower()
        if self.source_bytes is not None:
            buffer = io.BytesIO(self.source_bytes)
            if ext in (".xlsx", ".xls", ".xlsm"):
                return pd.read_excel(buffer, sheet_name=self.mapping.sheet_name)
            return pd.read_csv(buffer)

        if self.source_path is None:
            raise ValueError("Provide either source_path or source_bytes to CSVExcelConnector.")
        if not self.source_path.exists():
            raise FileNotFoundError(f"Payroll file not found: {self.source_path}")
        if ext in (".xlsx", ".xls", ".xlsm"):
            return pd.read_excel(self.source_path, sheet_name=self.mapping.sheet_name)
        return pd.read_csv(self.source_path)

    def _resolve_source_columns(self, df_columns: Iterable[str]) -> Dict[str, str]:
        """Map canonical fields to actual dataframe column names."""
        normalized_lookup = {_normalize_col(col): col for col in df_columns}
        resolved: Dict[str, str] = {}

        for canonical_field in CANONICAL_FIELDS:
            candidates = self.mapping.fields.get(canonical_field, [])
            if isinstance(candidates, str):
                candidates = [candidates]
            for candidate in candidates:
                norm_candidate = _normalize_col(candidate)
                if norm_candidate in normalized_lookup:
                    resolved[canonical_field] = normalized_lookup[norm_candidate]
                    break
        return resolved

    def _clean_value(self, field: str, value: Any) -> Any:
        if _is_blank(value):
            return self.mapping.defaults.get(field)

        if field in ("base_pay", "compa_ratio", "performance_rating", "tenure_months"):
            if isinstance(value, str):
                cleaned = value.strip().replace(",", "").replace("$", "").replace("€", "").replace("£", "")
                num = float(cleaned)
            else:
                num = float(value)
            if field in self.mapping.multipliers:
                num *= self.mapping.multipliers[field]
            if field == "tenure_months":
                return int(round(num))
            return num

        if field == "currency":
            return str(value).strip().upper()

        return str(value).strip()

    def fetch_employees(self) -> List[EmployeeCompensation]:
        """Read CSV/Excel rows, apply column mapping, and validate canonical records."""
        df = self._read_dataframe()
        self.last_total_rows = len(df)
        self.last_errors = []

        column_map = self._resolve_source_columns(list(df.columns))
        employees: List[EmployeeCompensation] = []

        for idx, row in df.iterrows():
            raw_dict = {str(k): (None if _is_blank(v) else v) for k, v in row.to_dict().items()}
            canonical_payload: Dict[str, Any] = {}

            for field in CANONICAL_FIELDS:
                if field in column_map:
                    raw_val = row[column_map[field]]
                else:
                    raw_val = None
                try:
                    cleaned = self._clean_value(field, raw_val)
                except (ValueError, TypeError) as exc:
                    self.last_errors.append(
                        RowValidationError(
                            row_number=int(idx) + 2,  # +1 for 0-index, +1 for header row
                            error=f"Invalid value for '{field}': {exc}",
                            raw_record=raw_dict,
                        )
                    )
                    canonical_payload = {}
                    break

                if cleaned is not None:
                    canonical_payload[field] = cleaned

            if not canonical_payload:
                continue

            try:
                employees.append(EmployeeCompensation.model_validate(canonical_payload))
            except ValidationError as exc:
                msg = "; ".join(
                    f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
                    for err in exc.errors()
                )
                self.last_errors.append(
                    RowValidationError(
                        row_number=int(idx) + 2,
                        error=msg,
                        raw_record=raw_dict,
                    )
                )

        return employees

    def export_alerts_bytes(self, alerts: List[AuditAlert], fmt: str = "csv") -> bytes:
        """Serialize audit alerts to in-memory CSV or Excel bytes."""
        rows = [
            {
                **alert.model_dump(exclude={"flag_reasons"}),
                "flag_reasons": "; ".join(alert.flag_reasons),
            }
            for alert in alerts
        ]
        columns = [
            "employee_id",
            "department",
            "role",
            "level",
            "severity",
            "flag_reasons",
            "current_base_pay",
            "normalized_base_pay",
            "compa_ratio",
            "target_base_pay",
            "remediation_gap",
            "flight_risk_score",
            "flight_risk_tier",
            "estimated_turnover_cost",
            "expected_attrition_loss",
            "currency",
        ]
        df = pd.DataFrame(rows, columns=columns)

        fmt_lower = fmt.lower().lstrip(".")
        if fmt_lower in ("xlsx", "xls"):
            buffer = io.BytesIO()
            with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
                df.to_excel(writer, index=False, sheet_name="Audit Alerts")
            return buffer.getvalue()

        return df.to_csv(index=False).encode("utf-8")

    def push_audit_alerts(self, alerts: List[AuditAlert]) -> DeliveryResult:
        """Write audit alerts to CSV or Excel on disk."""
        target = self.export_path
        target.parent.mkdir(parents=True, exist_ok=True)
        fmt = target.suffix.lstrip(".").lower() or "csv"
        data = self.export_alerts_bytes(alerts, fmt=fmt)
        target.write_bytes(data)
        return DeliveryResult(
            connector=self.name,
            success=True,
            delivered_count=len(alerts),
            destination=str(target),
            message=f"Exported {len(alerts)} alert(s) to {target.name}.",
            details={"format": fmt, "bytes": len(data)},
        )
