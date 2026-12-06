"""
Offline provenance, bounds, and abstention tests for Stage 09 SatelliteService
and Stage 13 ResilienceService (mocked DB, zero SQLite dependency).
"""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from fastapi import HTTPException
import pytest

from backend.app.core.exceptions import NotFoundError
from backend.app.models.satellite import SATELLITE_EVIDENCE_DISCLAIMER
from backend.app.services.resilience_service import ResilienceService
from backend.app.services.satellite_service import SatelliteService


def test_satellite_indices_zero_denom_and_range_clamping():
    """Zero denominators return 0.0 and valid indices stay within documented bounds."""
    assert SatelliteService.calculate_ndvi(0.0, 0.0) == 0.0
    assert SatelliteService.calculate_evi(0.0, 0.0, 0.0) == 0.0
    assert SatelliteService.calculate_ndmi(0.0, 0.0) == 0.0
    assert -1.0 <= SatelliteService.calculate_ndvi(0.8, 0.1) <= 1.0
    assert -1.0 <= SatelliteService.calculate_evi(0.8, 0.1, 0.05) <= 2.5
    assert -1.0 <= SatelliteService.calculate_ndmi(0.6, 0.2) <= 1.0


def test_satellite_vigor_trend_classification():
    """Insufficient observations return STABLE; clear deltas classify accurately."""
    t1 = datetime(2026, 11, 1, tzinfo=timezone.utc)
    t2 = datetime(2026, 11, 15, tzinfo=timezone.utc)
    assert SatelliteService.classify_vigor_trend([]) == "STABLE"
    assert SatelliteService.classify_vigor_trend([SimpleNamespace(observation_date=t1, mean_ndvi=0.4)]) == "STABLE"
    assert SatelliteService.classify_vigor_trend(
        [SimpleNamespace(observation_date=t1, mean_ndvi=0.3), SimpleNamespace(observation_date=t2, mean_ndvi=0.5)]
    ) == "VIGOR_INCREASING"
    assert SatelliteService.classify_vigor_trend(
        [SimpleNamespace(observation_date=t1, mean_ndvi=0.6), SimpleNamespace(observation_date=t2, mean_ndvi=0.5)]
    ) == "DECLINING_STRESS"
    assert SatelliteService.classify_vigor_trend(
        [SimpleNamespace(observation_date=t1, mean_ndvi=0.7), SimpleNamespace(observation_date=t2, mean_ndvi=0.3)]
    ) == "HARVEST_CLEARING"


def test_satellite_time_series_empty_and_missing_plot_provenance():
    """Missing/archived plots fail closed; empty series preserves mandatory disclaimer."""
    db = MagicMock()
    db.get.return_value = None
    with pytest.raises(NotFoundError):
        SatelliteService.get_time_series(db, "missing-plot")

    db.get.return_value = SimpleNamespace(id="plot-1", is_archived=False)
    db.execute.return_value.scalars.return_value.all.return_value = []
    res = SatelliteService.get_time_series(db, "plot-1")
    assert res["trend_summary"] == "NO_OBSERVATIONS"
    assert res["observations_count"] == 0
    assert res["evidence_disclaimer"] == SATELLITE_EVIDENCE_DISCLAIMER


def test_resilience_missing_plot_fails_closed_404():
    """Missing plot raises HTTP 404 rather than fabricating resilience scores."""
    db = MagicMock()
    db.get.return_value = None
    with pytest.raises(HTTPException) as exc:
        ResilienceService.assess_plot_resilience(db, "missing-plot")
    assert exc.value.status_code == 404
