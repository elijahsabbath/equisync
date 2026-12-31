"""Pluggable connector adapters for integrating HRIS and payroll systems."""

from connectors.base import PayrollConnector
from connectors.csv_adapter import CSVExcelConnector, ColumnMapping
from connectors.rest_webhook_adapter import (
    RESTWebhookConnector,
    SAPSuccessFactorsConnector,
    WorkdayConnector,
)
from connectors.registry import CONNECTOR_REGISTRY, list_connectors, get_connector_class

__all__ = [
    "PayrollConnector",
    "CSVExcelConnector",
    "ColumnMapping",
    "RESTWebhookConnector",
    "SAPSuccessFactorsConnector",
    "WorkdayConnector",
    "CONNECTOR_REGISTRY",
    "list_connectors",
    "get_connector_class",
]
