"""Abstract connector interface for all payroll and HRIS integrations."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from models.schema import AuditAlert, DeliveryResult, EmployeeCompensation, RowValidationError


class PayrollConnector(ABC):
    """Contract implemented by every EquiSync data source adapter.

    New HRIS integrations (BambooHR, Zoho People, SAP SuccessFactors, Workday,
    custom SQL databases, etc.) only need to subclass this interface and map
    their source payloads to :class:`EmployeeCompensation`. Core audit logic
    in ``engine/`` never needs to change.
    """

    name: str = "base"
    description: str = "Abstract payroll connector."
    supports_import: bool = True
    supports_alert_push: bool = True

    def __init__(self) -> None:
        self.last_errors: List[RowValidationError] = []
        self.last_total_rows: int = 0

    @abstractmethod
    def fetch_employees(self) -> List[EmployeeCompensation]:
        """Extract employees from the external source into canonical models."""

    @abstractmethod
    def push_audit_alerts(self, alerts: List[AuditAlert]) -> DeliveryResult:
        """Deliver flagged audit alerts back to the target system or export."""
