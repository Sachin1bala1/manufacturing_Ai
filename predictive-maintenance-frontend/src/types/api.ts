// API Types for Predictive Maintenance System

export interface RiskAssessment {
  asset_id: string;
  asset_type: string;
  risk_score: number;
  risk_level: string;
  failure_mode: string | null;
  recommended_action: string;
  risk_factors: {
    severity: number;
    persistence: number;
    rate_of_change: number;
    historical_failure_rate: number;
  };
  confidence_level: number;
  assessment_timestamp: string;
  next_inspection_days: number | null;
  urgency_bucket?: string | null;
  inspection_interval_days?: number | null;
  primary_failure_mode?: string | null;
  secondary_failure_modes?: string[];
  failure_mode_assessments?: FailureModeAssessment[];
}

export interface RiskSummaryResponse {
  total_assets: number;
  high_risk_assets: number;
  critical_assets: number;
  assessments: RiskAssessment[];
  generated_at: string;
}

export interface UploadResponse {
  success: boolean;
  message: string;
  records_processed: number;
  assets_updated: string[];
  errors: string[];
  warnings?: string[];
  ingestion_report_id?: string | null;
  transformation_report?: Record<string, any> | null;
}

export interface HealthResponse {
  status: string;
  timestamp: string;
  assets_monitored: number;
  total_sensor_readings: number;
  total_maintenance_records: number;
}

export interface AssetDetails {
  asset_id: string;
  asset_type: string;
  risk_assessment: RiskAssessment;
  sensor_readings_count: number;
  maintenance_records_count: number;
  sensor_history: SensorHistoryPoint[];
  baseline_bands: Record<string, BaselineBand>;
  failure_mode_timeline: FailureModeTimelineEvent[];
  baseline_metrics: Array<{
    parameter: string;
    mean: number;
    std: number;
  }>;
  failure_mode_breakdown: FailureModeAssessment[];
  triggered_rules: Array<{
    rule_name: string;
    severity_score: number;
    confidence: number;
    description: string;
  }>;
  last_updated: string;
}

export interface FailureModeIndicator {
  name: string;
  value: number | null;
  status: string;
  evidence?: string | null;
  window_hours?: number | null;
}

export interface FailureModeAssessment {
  failure_mode_id: string;
  stage: string;
  risk_score: number;
  confidence: number;
  skill_level_required: string;
  recommended_action: string;
  explanation: string;
  indicators: FailureModeIndicator[];
}

export interface FailureModeTimelineEvent {
  failure_mode_id: string;
  stage: string;
  timestamp: string;
  description: string;
}

export interface SensorHistoryPoint {
  timestamp: string;
  temperature: number | null;
  vibration: number | null;
  alarm_frequency: number | null;
  run_hours: number | null;
}

export interface BaselineBand {
  mean: number;
  std: number;
}

export interface CopilotContextResponse {
  context: Record<string, any>;
  generated_at: string;
}

export interface CopilotQueryRequest {
  asset_id: string;
  question: string;
  role: string;
}

export interface CopilotEvidence {
  source: string;
  detail: string;
}

export interface CopilotQueryResponse {
  summary: string;
  evidence_used: CopilotEvidence[];
  suggested_next_checks: string[];
  confidence_disclaimer: string;
  decision_support: string;
  hypotheses?: Array<Record<string, any>>;
}

export interface ApiError {
  detail: string;
}
