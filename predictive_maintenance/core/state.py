"""
core/state.py — Shared application singletons.

All route modules should import from here instead of using
`from predictive_maintenance.core.legacy import *`.

Usage:
    from predictive_maintenance.core.state import (
        asset_data_store, comparison_report_store, ingestion_service, ...
    )
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from ..models.data_models import SensorDataPoint, MaintenanceLog
from ..ingestion.ingestion import DataIngestionService
from ..baseline.baseline import BaselineService
from ..rules.rules import RulesEngine
from ..risk_scoring.risk_scoring import RiskScoringService
from ..reports.reports import ReportsService
from ..copilot.copilot import CopilotService
from ..comparison.reports import ComparisonReportStore
from ..comparison.compare_copilot import CompareCopilotService
from ..analysis_engine.analyzer_copilot import AnalyzerCopilotService
from ..analysis_engine.report_store import AnalyzerReportStore
from ..doe.report_store import DOEReportStore
from ..agent.time_resolution_agent import TimeResolutionAgent

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("predictive_maintenance")

# ---------------------------------------------------------------------------
# Service singletons
# ---------------------------------------------------------------------------
ingestion_service = DataIngestionService()
baseline_service = BaselineService()
rules_engine = RulesEngine(baseline_service)
risk_scoring_service = RiskScoringService()
reports_service = ReportsService()
copilot_service = CopilotService()
compare_copilot_service = CompareCopilotService()
analyzer_copilot_service = AnalyzerCopilotService()
time_resolution_agent = TimeResolutionAgent()

# ---------------------------------------------------------------------------
# In-memory data stores
# (Improvement #2: these are replaced by session_store.py for session data;
#  sensor/comparison stores below still need DB persistence in a future sprint)
# ---------------------------------------------------------------------------
asset_data_store: Dict[str, List[SensorDataPoint]] = {}
maintenance_data_store: Dict[str, List[MaintenanceLog]] = {}
last_assessment_store: Dict[str, Any] = {}
ingestion_report_store: Dict[str, Dict[str, Any]] = {}
operator_confirmation_store: List[Dict[str, Any]] = []
comparison_job_store: Dict[str, Dict[str, Any]] = {}
doe_agent_log_store: Dict[str, List[Dict[str, Any]]] = {}
industrial_stream_store: Dict[str, Dict[str, Any]] = {}

# ---------------------------------------------------------------------------
# Report stores (use structured store objects)
# ---------------------------------------------------------------------------
comparison_report_store = ComparisonReportStore()
doe_report_store = DOEReportStore()
analyzer_report_store = AnalyzerReportStore()

# ---------------------------------------------------------------------------
# DOE tutor rate-limit cache
# ---------------------------------------------------------------------------
_DOE_TUTOR_LAST_429: float = 0.0
_DOE_TUTOR_CACHE: Dict[str, Dict[str, Any]] = {}
_DOE_TUTOR_CACHE_TTL_SEC: int = 600
_DOE_TUTOR_COPILOT = CompareCopilotService()

# ---------------------------------------------------------------------------
# Gemini model candidates (ordered by preference)
# ---------------------------------------------------------------------------
DEFAULT_MODEL_CANDIDATES = [
    "gemini-2.5-flash",
    "gemini-flash-latest",
    "gemini-2.5-pro",
    "gemini-pro-latest",
]
