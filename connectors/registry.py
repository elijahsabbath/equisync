"""Registry for discovering and resolving EquiSync payroll connectors."""

from __future__ import annotations

from typing import Any, Dict, List, Type

from connectors.base import PayrollConnector
from connectors.csv_adapter import CSVExcelConnector
from connectors.rest_webhook_adapter import (
    RESTWebhookConnector,
    SAPSuccessFactorsConnector,
    WorkdayConnector,
)


CONNECTOR_REGISTRY: Dict[str, Type[PayrollConnector]] = {
    "csv": CSVExcelConnector,
    "excel": CSVExcelConnector,
    "rest": RESTWebhookConnector,
    "sap_successfactors": SAPSuccessFactorsConnector,
    "workday": WorkdayConnector,
}


def get_connector_class(name: str) -> Type[PayrollConnector]:
    """Look up a connector class by registry identifier."""
    key = name.strip().lower()
    if key not in CONNECTOR_REGISTRY:
        available = ", ".join(sorted(CONNECTOR_REGISTRY))
        raise KeyError(f"Unknown connector '{name}'. Available: {available}")
    return CONNECTOR_REGISTRY[key]


def list_connectors() -> List[Dict[str, Any]]:
    """Return metadata describing all registered connectors and stubs."""
    status_map = {
        "csv": "ready",
        "excel": "ready",
        "rest": "ready",
        "sap_successfactors": "extension_stub",
        "workday": "extension_stub",
    }
    return [
        {
            "id": key,
            "class_name": cls.__name__,
            "status": status_map.get(key, "ready"),
            "description": cls.description,
            "supports_import": cls.supports_import,
            "supports_alert_push": cls.supports_alert_push,
        }
        for key, cls in CONNECTOR_REGISTRY.items()
    ]
