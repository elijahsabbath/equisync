"""Generic REST/JSON importer, outbound webhook adapter, and HRIS extension stubs."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, Callable, Dict, List, Optional

import httpx
from pydantic import ValidationError

from connectors.base import PayrollConnector
from models.schema import (
    AuditAlert,
    DeliveryResult,
    EmployeeCompensation,
    RowValidationError,
)


def _extract_path(payload: Any, dot_path: str) -> Any:
    """Resolve a dot-separated path (e.g., 'data.employees') inside nested JSON."""
    if not dot_path:
        return payload
    current = payload
    for part in dot_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            idx = int(part)
            if 0 <= idx < len(current):
                current = current[idx]
            else:
                return None
        else:
            return None
    return current


class RESTWebhookConnector(PayrollConnector):
    """Generic REST/JSON API importer and outbound signed-webhook alert pusher.

    Can connect to almost any modern SaaS HRIS or internal payroll microservice
    by configuring ``endpoint_url``, ``records_path``, ``field_map``, and auth.
    """

    name = "rest_webhook"
    description = "Generic REST/JSON importer with HMAC-signed outbound webhook alert delivery."

    def __init__(
        self,
        endpoint_url: str = "",
        webhook_url: str = "",
        auth_token: Optional[str] = None,
        api_key: Optional[str] = None,
        api_key_header: str = "X-API-Key",
        headers: Optional[Dict[str, str]] = None,
        records_path: str = "data",
        field_map: Optional[Dict[str, str]] = None,
        defaults: Optional[Dict[str, Any]] = None,
        next_page_path: Optional[str] = None,
        webhook_secret: str = "",
        timeout_seconds: int = 10,
        dry_run: bool = False,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        super().__init__()
        self.endpoint_url = endpoint_url
        self.webhook_url = webhook_url
        self.auth_token = auth_token
        self.api_key = api_key
        self.api_key_header = api_key_header
        self.extra_headers = dict(headers or {})
        self.records_path = records_path
        self.field_map = dict(field_map or {})
        self.defaults = dict(defaults or {"currency": "USD"})
        self.next_page_path = next_page_path
        self.webhook_secret = webhook_secret
        self.timeout_seconds = timeout_seconds
        self.dry_run = dry_run
        self._transport = transport

    def _build_headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json", **self.extra_headers}
        if self.auth_token:
            headers["Authorization"] = f"Bearer {self.auth_token}"
        if self.api_key:
            headers[self.api_key_header] = self.api_key
        return headers

    def _map_record(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        canonical: Dict[str, Any] = dict(self.defaults)
        if not self.field_map:
            canonical.update(raw)
            return canonical

        for canonical_field, source_path in self.field_map.items():
            value = _extract_path(raw, source_path)
            if value is not None:
                canonical[canonical_field] = value
        return canonical

    def fetch_employees(self) -> List[EmployeeCompensation]:
        """GET JSON employee records (with optional pagination) and validate."""
        if not self.endpoint_url:
            raise ValueError("endpoint_url is required to fetch employees via RESTWebhookConnector.")

        self.last_errors = []
        employees: List[EmployeeCompensation] = []
        next_url: Optional[str] = self.endpoint_url
        row_cursor = 1

        with httpx.Client(timeout=self.timeout_seconds, transport=self._transport) as client:
            while next_url:
                response = client.get(next_url, headers=self._build_headers())
                response.raise_for_status()
                payload = response.json()

                records = _extract_path(payload, self.records_path) if self.records_path else payload
                if records is None and isinstance(payload, list):
                    records = payload
                if not isinstance(records, list):
                    raise ValueError(
                        f"Expected a JSON list at path '{self.records_path}', got {type(records).__name__}."
                    )

                for raw in records:
                    if not isinstance(raw, dict):
                        self.last_errors.append(
                            RowValidationError(row_number=row_cursor, error="Record is not a JSON object.")
                        )
                        row_cursor += 1
                        continue
                    mapped = self._map_record(raw)
                    try:
                        employees.append(EmployeeCompensation.model_validate(mapped))
                    except ValidationError as exc:
                        self.last_errors.append(
                            RowValidationError(
                                row_number=row_cursor,
                                error=exc.errors()[0]["msg"],
                                raw_record=raw,
                            )
                        )
                    row_cursor += 1

                next_url = _extract_path(payload, self.next_page_path) if self.next_page_path else None

        self.last_total_rows = row_cursor - 1
        return employees

    def sign_payload(self, body: bytes) -> Optional[str]:
        """Compute optional HMAC-SHA256 signature for outbound webhooks."""
        if not self.webhook_secret:
            return None
        digest = hmac.new(
            self.webhook_secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()
        return f"sha256={digest}"

    def push_audit_alerts(self, alerts: List[AuditAlert]) -> DeliveryResult:
        """POST flagged alerts to the configured webhook URL (or dry-run)."""
        envelope = {
            "source": "equisync",
            "version": "0.1.0",
            "alert_count": len(alerts),
            "alerts": [alert.model_dump() for alert in alerts],
        }
        body = json.dumps(envelope, sort_keys=True).encode("utf-8")
        signature = self.sign_payload(body)

        if self.dry_run or not self.webhook_url:
            return DeliveryResult(
                connector=self.name,
                success=True,
                delivered_count=len(alerts),
                destination=self.webhook_url or "dry-run://webhook",
                message=(
                    "Dry-run mode: payload prepared but no webhook URL was called."
                    if self.dry_run or not self.webhook_url
                    else ""
                ),
                details={"signed": bool(signature), "payload_bytes": len(body)},
            )

        headers = {"Content-Type": "application/json", **self._build_headers()}
        if signature:
            headers["X-EquiSync-Signature"] = signature

        with httpx.Client(timeout=self.timeout_seconds, transport=self._transport) as client:
            response = client.post(self.webhook_url, content=body, headers=headers)
            response.raise_for_status()

        return DeliveryResult(
            connector=self.name,
            success=True,
            delivered_count=len(alerts),
            destination=self.webhook_url,
            message=f"Delivered {len(alerts)} alert(s) (HTTP {response.status_code}).",
            details={"status_code": response.status_code, "signed": bool(signature)},
        )


# ---------------------------------------------------------------------------
# Ready-to-extend enterprise HRIS stubs
# ---------------------------------------------------------------------------


class SAPSuccessFactorsConnector(RESTWebhookConnector):
    """Extension stub for SAP SuccessFactors OData v2/v4 integration.

    Typical endpoints:
      - Compensation: ``https://<api-server>/odata/v2/EmpCompensation?$format=json``
      - Job/Level:    ``https://<api-server>/odata/v2/EmpJob?$format=json``
      - Performance:  ``https://<api-server>/odata/v2/FormHeader?$format=json``

    To activate:
      1. Authenticate via OAuth 2.0 SAML Bearer Assertion to obtain ``auth_token``.
      2. Merge EmpCompensation, EmpJob, and latest FormRating payloads by ``userId``.
      3. Return validated :class:`EmployeeCompensation` records.
    """

    name = "sap_successfactors"
    description = "Extension stub for SAP SuccessFactors OData v2/v4 (EmpCompensation/EmpJob)."

    DEFAULT_FIELD_MAP: Dict[str, str] = {
        "employee_id": "userId",
        "department": "jobInfo.department",
        "role": "jobInfo.jobTitle",
        "level": "jobInfo.payGrade",
        "base_pay": "payCompRecurring.paycompvalue",
        "compa_ratio": "compaRatio",
        "performance_rating": "latestRating",
        "tenure_months": "tenureMonths",
        "currency": "payCompRecurring.currencyCode",
    }

    def __init__(self, api_base_url: str = "", auth_token: Optional[str] = None, **kwargs: Any) -> None:
        endpoint = f"{api_base_url.rstrip('/')}/odata/v2/EmpCompensation?$format=json" if api_base_url else ""
        super().__init__(
            endpoint_url=endpoint,
            auth_token=auth_token,
            records_path="d.results",
            field_map=kwargs.pop("field_map", self.DEFAULT_FIELD_MAP),
            next_page_path="d.__next",
            **kwargs,
        )

    def fetch_employees(self) -> List[EmployeeCompensation]:
        if not self.endpoint_url or not self.auth_token:
            raise NotImplementedError(
                "SAPSuccessFactorsConnector is a stub. Provide api_base_url and an OAuth2 "
                "auth_token, and implement EmpCompensation + EmpJob join logic for your tenant."
            )
        return super().fetch_employees()


class WorkdayConnector(RESTWebhookConnector):
    """Extension stub for Workday RaaS (Report-as-a-Service) or REST API.

    Typical endpoints:
      - RaaS JSON: ``https://<tenant>.workday.com/ccx/service/customreport2/<tenant>/<owner>/<report>?format=json``
      - REST API:  ``https://<tenant>.workday.com/api/compensation/v1/workers``

    To activate:
      1. Configure an Integration System User (ISU) and OAuth2 refresh token or basic auth.
      2. Point ``endpoint_url`` to your RaaS JSON custom report or REST API endpoint.
      3. Adjust ``DEFAULT_FIELD_MAP`` to match your Workday calculated field names.
    """

    name = "workday"
    description = "Extension stub for Workday RaaS custom JSON report or REST Compensation API."

    DEFAULT_FIELD_MAP: Dict[str, str] = {
        "employee_id": "Worker_ID",
        "department": "Supervisory_Organization",
        "role": "Business_Title",
        "level": "Compensation_Grade",
        "base_pay": "Total_Base_Pay_Annualized",
        "compa_ratio": "Compa_Ratio",
        "performance_rating": "Latest_Performance_Rating",
        "tenure_months": "Length_of_Service_Months",
        "currency": "Currency",
    }

    def __init__(self, raas_url: str = "", auth_token: Optional[str] = None, **kwargs: Any) -> None:
        super().__init__(
            endpoint_url=raas_url,
            auth_token=auth_token,
            records_path="Report_Entry",
            field_map=kwargs.pop("field_map", self.DEFAULT_FIELD_MAP),
            **kwargs,
        )

    def fetch_employees(self) -> List[EmployeeCompensation]:
        if not self.endpoint_url or not self.auth_token:
            raise NotImplementedError(
                "WorkdayConnector is a stub. Provide your Workday RaaS JSON URL and "
                "Integration System User auth_token, then align DEFAULT_FIELD_MAP with your report."
            )
        return super().fetch_employees()
