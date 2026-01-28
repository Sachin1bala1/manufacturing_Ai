#!/usr/bin/env python3
"""
Test script for the Predictive Maintenance API.
This script tests the API endpoints and demonstrates functionality.
"""

import os
import sys
import json
import time
from pathlib import Path

# Add the predictive_maintenance directory to Python path
predictive_maintenance_path = str(Path(__file__).parent / 'predictive_maintenance')
sys.path.insert(0, predictive_maintenance_path)
sys.path.insert(0, str(Path(__file__).parent))

def test_imports():
    """Test that all modules can be imported."""
    print("Testing module imports...")

    try:
        # Test core dependencies
        import pandas as pd
        import numpy as np
        from pydantic import BaseModel
        print("[OK] Core dependencies imported")

        # Import our modules
        from models.data_models import SensorDataPoint, MaintenanceLog, RiskAssessment
        print("[OK] Data models imported")

        from ingestion.ingestion import DataIngestionService
        print("[OK] Ingestion service imported")

        from baseline.baseline import BaselineService
        print("[OK] Baseline service imported")

        from rules.rules import RulesEngine
        print("[OK] Rules engine imported")

        from risk_scoring.risk_scoring import RiskScoringService
        print("[OK] Risk scoring service imported")

        from reports.reports import ReportsService
        print("[OK] Reports service imported")

        from main import app
        print("[OK] FastAPI app imported")

        return True

    except Exception as e:
        print(f"[ERROR] Import error: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_data_processing():
    """Test data processing with sample data."""
    print("\nTesting data processing...")

    try:
        from ingestion.ingestion import DataIngestionService
        from models.data_models import SensorDataPoint

        # Create sample data
        sample_data = [
            SensorDataPoint(
                timestamp="2024-01-20T08:00:00Z",
                asset_id="MOTOR-001",
                temperature=75.2,
                vibration=2.1,
                run_hours=1200.5
            ),
            SensorDataPoint(
                timestamp="2024-01-20T09:00:00Z",
                asset_id="MOTOR-001",
                temperature=76.8,
                vibration=2.3,
                run_hours=1201.5
            )
        ]

        print(f"[OK] Created {len(sample_data)} sample sensor readings")

        # Test baseline computation
        from baseline.baseline import BaselineService
        baseline_service = BaselineService()
        baselines = baseline_service.compute_baselines(sample_data)

        print(f"[OK] Computed baselines for {len(baselines)} assets")

        # Test rules engine
        from rules.rules import RulesEngine
        rules_engine = RulesEngine(baseline_service)
        rules_evaluations = rules_engine.evaluate_asset(
            "MOTOR-001", "electric_motor", sample_data, []
        )

        print(f"[OK] Rules engine evaluated {len(rules_evaluations)} rules")

        # Test risk scoring
        from risk_scoring.risk_scoring import RiskScoringService
        risk_service = RiskScoringService()
        assessment = risk_service.compute_risk_assessment(
            "MOTOR-001", "electric_motor", rules_evaluations, sample_data, []
        )

        print(f"[OK] Risk assessment: {assessment.risk_score:.1f} ({assessment.risk_level})")

        return True

    except Exception as e:
        print(f"[ERROR] Data processing error: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_csv_processing():
    """Test CSV file processing."""
    print("\nTesting CSV processing...")

    try:
        from ingestion.ingestion import DataIngestionService

        service = DataIngestionService()

        # Test sensor data CSV
        sensor_file = "predictive_maintenance/example_sensor_data.csv"
        if os.path.exists(sensor_file):
            sensor_data, errors = service.process_sensor_csv(sensor_file)
            print(f"[OK] Processed {len(sensor_data)} sensor readings from CSV")
            if errors:
                print(f"   [WARN] {len(errors)} warnings/errors")
        else:
            print("[WARN] Sensor data CSV not found")

        # Test maintenance CSV
        maintenance_file = "predictive_maintenance/example_maintenance_logs.csv"
        if os.path.exists(maintenance_file):
            maintenance_data, errors = service.process_maintenance_csv(maintenance_file)
            print(f"[OK] Processed {len(maintenance_data)} maintenance records from CSV")
            if errors:
                print(f"   [WARN] {len(errors)} warnings/errors")
        else:
            print("[WARN] Maintenance logs CSV not found")

        return True

    except Exception as e:
        print(f"[ERROR] CSV processing error: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    """Run all tests."""
    print("PREDICTIVE MAINTENANCE SYSTEM TEST")
    print("=" * 50)

    # Test imports
    if not test_imports():
        print("\n[X] Import tests failed. Cannot continue.")
        return False

    # Test data processing
    if not test_data_processing():
        print("\n[X] Data processing tests failed.")
        return False

    # Test CSV processing
    if not test_csv_processing():
        print("\n[X] CSV processing tests failed.")
        return False

    print("\n[SUCCESS] ALL TESTS PASSED!")
    print("\nTo start the API server, run:")
    print("   python -m uvicorn predictive_maintenance.main:app --host 0.0.0.0 --port 8000 --reload")
    print("\nAPI Documentation will be available at:")
    print("   http://localhost:8000/docs")

    return True

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
