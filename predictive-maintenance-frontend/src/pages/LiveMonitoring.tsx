import { useEffect, useMemo, useState, type ChangeEvent } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckSquare,
  ClipboardList,
  Gauge,
  Play,
  ShieldAlert,
  Square,
  Wrench,
} from 'lucide-react';
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Button } from '../components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '../components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../components/ui/table';
import { apiClient, getErrorMessage } from '../lib/api';
import type {
  LiveMonitoringHandoffNote,
  LiveMonitoringScenario,
  LiveMonitoringStateResponse,
  LiveMonitoringTimelineEvent,
} from '../types/api';

const SIGNAL_COLORS: Record<string, string> = {
  a: '#0f172a',
  b: '#2563eb',
  c: '#dc2626',
  d: '#9333ea',
  e: '#0891b2',
};

const ROLE_LABELS: Record<string, string> = {
  operator: 'Operator',
  controls_engineer: 'Controls Engineer',
  process_engineer: 'Process Engineer',
  maintenance_tech: 'Maintenance Tech',
};

const ANOMALY_STYLES: Record<string, string> = {
  normal: 'bg-slate-100 text-slate-700',
  point_anomaly: 'bg-amber-100 text-amber-700',
  persistent_drift: 'bg-red-100 text-red-700',
  instability_variance_burst: 'bg-violet-100 text-violet-700',
  sensor_dropout_flatline: 'bg-orange-100 text-orange-700',
  communication_issue: 'bg-rose-100 text-rose-700',
  mode_transition: 'bg-blue-100 text-blue-700',
};

type TimelineFilter = 'all' | 'selected' | 'actions' | 'system';
type IncidentTab = 'summary' | 'rootcause' | 'actions';
type DetailTab = 'timeline' | 'quality' | 'handoff' | 'methodology' | 'raw';

function pillClassName(active: boolean): string {
  return active
    ? 'rounded-full border border-slate-900 bg-slate-900 px-3 py-1 text-xs font-medium text-white'
    : 'rounded-full border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-600';
}

function anomalyClassName(category?: string): string {
  return `inline-flex rounded-full px-2 py-1 text-[11px] font-medium ${ANOMALY_STYLES[category ?? 'normal'] ?? ANOMALY_STYLES.normal}`;
}

function formatKey(key: string): string {
  return key.replace(/_/g, ' ');
}

export function LiveMonitoring() {
  const [scenarios, setScenarios] = useState<LiveMonitoringScenario[]>([]);
  const [selectedScenario, setSelectedScenario] = useState('upstream_b_to_a');
  const [streamId, setStreamId] = useState<string | null>(null);
  const [state, setState] = useState<LiveMonitoringStateResponse | null>(null);
  const [selectedIncidentId, setSelectedIncidentId] = useState<string | null>(null);
  const [streamName, setStreamName] = useState('Line 1 simulated process');
  const [sampleInterval, setSampleInterval] = useState(1.0);
  const [maxPoints, setMaxPoints] = useState(720);
  const [handoffAuthor, setHandoffAuthor] = useState('Shift Lead');
  const [handoffShift, setHandoffShift] = useState('Shift A');
  const [handoffText, setHandoffText] = useState('');
  const [incidentNote, setIncidentNote] = useState('');
  const [timelineFilter, setTimelineFilter] = useState<TimelineFilter>('selected');
  const [incidentTab, setIncidentTab] = useState<IncidentTab>('summary');
  const [detailTab, setDetailTab] = useState<DetailTab>('timeline');
  const [showTarget, setShowTarget] = useState(true);
  const [showControlLimits, setShowControlLimits] = useState(true);
  const [showSpecBand, setShowSpecBand] = useState(true);
  const [showGolden, setShowGolden] = useState(true);
  const [showHandoffComposer, setShowHandoffComposer] = useState(false);
  const [completedChecks, setCompletedChecks] = useState<Record<string, boolean>>({});
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const loadScenarios = async () => {
      try {
        const payload = await apiClient.getLiveMonitoringScenarios();
        setScenarios(payload.scenarios);
      } catch (err: unknown) {
        setError(getErrorMessage(err, 'Failed to load simulation scenarios.'));
      }
    };
    loadScenarios();
  }, []);

  useEffect(() => {
    if (!streamId) return;
    let cancelled = false;
    const refresh = async () => {
      try {
        const streamState = await apiClient.getLiveMonitoringState(streamId);
        if (cancelled) return;
        setState(streamState);
        setError(null);
        if (!selectedIncidentId && streamState.incidents[0]?.incident_id) {
          setSelectedIncidentId(streamState.incidents[0].incident_id);
        }
      } catch (err: unknown) {
        if (!cancelled) {
          setError(getErrorMessage(err, 'Failed to refresh live monitoring state.'));
        }
      }
    };
    refresh();
    const timer = window.setInterval(refresh, 1000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [streamId, selectedIncidentId]);

  const scenario = useMemo(
    () => scenarios.find((row) => row.scenario_id === selectedScenario) ?? null,
    [scenarios, selectedScenario]
  );
  const incidents = state?.incidents ?? [];
  const selectedIncident =
    incidents.find((row) => row.incident_id === selectedIncidentId) ?? incidents[0] ?? null;
  const rootCause =
    state?.root_cause && (!selectedIncident || state.root_cause.incident_id === selectedIncident.incident_id)
      ? state.root_cause
      : null;
  const signalStateMap = useMemo(
    () => new Map((state?.signal_states ?? []).map((row) => [row.parameter, row])),
    [state?.signal_states]
  );
  const targetSpecs = useMemo(
    () => state?.parameter_context.find((row) => row.parameter === (state?.target_parameter ?? 'a')) ?? null,
    [state?.parameter_context, state?.target_parameter]
  );
  const recommendedChecks = state?.recommended_checks ?? {};
  const handoffNotes = state?.handoff_notes ?? [];
  const dataQualitySummary = state?.data_quality.summary ?? state?.data_quality;

  const chartRows = useMemo(() => {
    if (!state) return [];
    return state.history.map((row) => row as Record<string, number | string>);
  }, [state]);

  const rawRows = useMemo(() => {
    return chartRows
      .slice(-20)
      .reverse()
      .map((row) => ({
        tick: Number(row.tick ?? 0),
        timestamp: String(row.timestamp ?? ''),
        mode: String((row as Record<string, unknown>).operating_mode ?? (row as Record<string, unknown>).mode ?? ''),
        a: Number(row.a ?? 0),
        b: Number(row.b ?? 0),
        c: Number(row.c ?? 0),
        d: Number(row.d ?? 0),
        e: Number(row.e ?? 0),
        outlier_parameters: Array.isArray((row as Record<string, unknown>).outlier_parameters)
          ? ((row as Record<string, unknown>).outlier_parameters as string[])
          : [],
      }));
  }, [chartRows]);
  const sparklineRows = useMemo(() => chartRows.slice(-24), [chartRows]);

  const activeDrifts = (state?.signal_states ?? []).filter((row) => row.drift_active).length;
  const activeOutliers = (state?.signal_states ?? []).filter((row) => row.latest_is_outlier).length;
  const healthScore = useMemo(() => {
    if (!state) return 100;
    let score = 100;
    score -= activeDrifts * 12;
    score -= activeOutliers * 6;
    score -= incidents.filter((incident) => incident.ack_state !== 'resolved').length * 10;
    if (dataQualitySummary) {
      score -= Math.min(15, Number(dataQualitySummary.packet_loss_pct ?? 0) * 3);
      score -= Math.min(10, Number(dataQualitySummary.latency_ms ?? 0) / 50);
      if (dataQualitySummary.comm_state && dataQualitySummary.comm_state !== 'online') score -= 15;
      if (dataQualitySummary.opc_quality && dataQualitySummary.opc_quality !== 'good') score -= 10;
    }
    return Math.max(0, Math.round(score));
  }, [activeDrifts, activeOutliers, dataQualitySummary, incidents, state]);
  const healthTone =
    healthScore >= 85 ? 'text-emerald-600' : healthScore >= 65 ? 'text-amber-600' : 'text-rose-600';
  const summarySentence = useMemo(() => {
    if (selectedIncident && rootCause?.candidates?.[0]) {
      return `${selectedIncident.parameter.toUpperCase()} is showing ${selectedIncident.anomaly_category.replace(/_/g, ' ')}. Most likely upstream driver: ${rootCause.candidates[0].parameter.toUpperCase()} with ${(rootCause.candidates[0].confidence_score * 100).toFixed(0)}% confidence.`;
    }
    if (selectedIncident) {
      return `${selectedIncident.parameter.toUpperCase()} drift is active. Review the incident panel for lifecycle, evidence, and operator actions.`;
    }
    if (streamId && state) {
      return `Live monitoring is running. ${activeDrifts} signals are drifting and ${activeOutliers} signals currently show point outliers.`;
    }
    return 'Start a simulation to watch live process drift, data quality faults, and root-cause ranking in one operational view.';
  }, [activeDrifts, activeOutliers, rootCause, selectedIncident, state, streamId]);
  const filteredTimeline = useMemo(() => {
    const selectedParameter = selectedIncident?.parameter;
    return (state?.timeline ?? []).filter((event: LiveMonitoringTimelineEvent) => {
      if (timelineFilter === 'all') return true;
      if (timelineFilter === 'selected') return !!selectedParameter && event.parameter === selectedParameter;
      if (timelineFilter === 'actions') return event.event_type.includes('acknowledged') || event.event_type.includes('updated') || event.event_type.includes('handoff');
      if (timelineFilter === 'system') return !event.actor || event.actor === 'system';
      return true;
    });
  }, [selectedIncident?.parameter, state?.timeline, timelineFilter]);
  const timelineRailEvents = useMemo(() => filteredTimeline.slice(0, 8), [filteredTimeline]);

  const handleStart = async () => {
    setIsBusy(true);
    setError(null);
    try {
      const started = await apiClient.startLiveMonitoringSimulation({
        stream_name: streamName,
        scenario_id: selectedScenario,
        target_parameter: 'a',
        parameters: ['a', 'b', 'c', 'd', 'e'],
        tick_seconds: sampleInterval,
        max_points: maxPoints,
      });
      setStreamId(started.stream_id);
      setSelectedIncidentId(null);
      setState(null);
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Failed to start simulation.'));
    } finally {
      setIsBusy(false);
    }
  };

  const handleStop = async () => {
    if (!streamId) return;
    setIsBusy(true);
    try {
      await apiClient.stopLiveMonitoringSimulation(streamId);
      setStreamId(null);
      setState(null);
      setSelectedIncidentId(null);
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Failed to stop simulation.'));
    } finally {
      setIsBusy(false);
    }
  };

  const handleIncidentAction = async (ackState: string) => {
    if (!streamId || !selectedIncident) return;
    try {
      await apiClient.updateLiveMonitoringIncident(streamId, selectedIncident.incident_id, {
        ack_state: ackState,
        owner_role: selectedIncident.owner_role,
        note: incidentNote.trim() || undefined,
      });
      setIncidentNote('');
      const next = await apiClient.getLiveMonitoringState(streamId);
      setState(next);
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Failed to update incident.'));
    }
  };

  const handleAddHandoff = async () => {
    if (!streamId || !handoffText.trim()) return;
    try {
      await apiClient.addLiveMonitoringHandoffNote(streamId, {
        author: handoffAuthor,
        shift: handoffShift,
        text: handoffText,
      });
      setHandoffText('');
      setShowHandoffComposer(false);
      const next = await apiClient.getLiveMonitoringState(streamId);
      setState(next);
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Failed to save handoff note.'));
    }
  };

  const toggleCheck = (role: string, check: string) => {
    const key = `${role}:${check}`;
    setCompletedChecks((current) => ({ ...current, [key]: !current[key] }));
  };

  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top,_rgba(14,165,233,0.08),_transparent_32%),linear-gradient(180deg,#f8fafc_0%,#eef2ff_100%)]">
      <div className="mx-auto max-w-[1500px] space-y-5 p-4 md:p-6">
        <div className="rounded-[30px] border border-white/70 bg-white/85 p-6 shadow-[0_24px_80px_rgba(15,23,42,0.08)] backdrop-blur">
          <div className="flex flex-col gap-6 xl:flex-row xl:items-start xl:justify-between">
            <div className="space-y-4">
              <div className="inline-flex items-center rounded-full border border-slate-200 bg-white px-3 py-1 text-[11px] font-medium uppercase tracking-[0.24em] text-slate-500">
                Live Monitoring / Operations View
              </div>
              <div>
                <h1 className="text-3xl font-semibold tracking-tight text-slate-950 md:text-4xl">Live Process Drift Monitor</h1>
                <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-600">{summarySentence}</p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <div className="rounded-2xl border border-slate-900 bg-slate-950 px-4 py-4 text-white">
                  <div className="text-[11px] uppercase tracking-[0.22em] text-slate-300">Process Health</div>
                  <div className="mt-3 text-3xl font-semibold">{healthScore}</div>
                  <div className="mt-1 text-xs text-slate-300">Composite of drift, incidents, and data quality.</div>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white px-4 py-4">
                  <div className="text-[11px] uppercase tracking-[0.22em] text-slate-500">Open Incidents</div>
                  <div className="mt-3 text-3xl font-semibold text-slate-950">{incidents.length}</div>
                  <div className="mt-1 text-xs text-slate-500">Active issues needing acknowledgement or review.</div>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white px-4 py-4">
                  <div className="text-[11px] uppercase tracking-[0.22em] text-slate-500">Signals In Drift</div>
                  <div className="mt-3 text-3xl font-semibold text-slate-950">{activeDrifts}</div>
                  <div className="mt-1 text-xs text-slate-500">Persistent shifts beyond the configured window.</div>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white px-4 py-4">
                  <div className="text-[11px] uppercase tracking-[0.22em] text-slate-500">Data Quality</div>
                  <div className={`mt-3 text-2xl font-semibold ${healthTone}`}>{dataQualitySummary?.opc_quality ?? 'Simulated'}</div>
                  <div className="mt-1 text-xs text-slate-500">
                    Latency {dataQualitySummary?.latency_ms ?? 0} ms / Packet loss {dataQualitySummary?.packet_loss_pct ?? 0}%
                  </div>
                </div>
              </div>
            </div>
            <div className="w-full max-w-[420px] rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="mb-3 flex items-center justify-between">
                <div>
                  <div className="text-sm font-medium text-slate-950">Live Command Strip</div>
                  <div className="text-xs text-slate-500">Configure the source, then move directly into investigation.</div>
                </div>
                <span className={`rounded-full px-3 py-1 text-xs font-medium transition-all ${streamId ? 'bg-emerald-100 text-emerald-700 shadow-[0_0_0_6px_rgba(16,185,129,0.08)]' : 'bg-slate-100 text-slate-600'}`}>
                  {streamId ? 'Running' : 'Idle'}
                </span>
              </div>
              <div className="grid gap-3">
                <label className="block text-sm">
                  <span className="mb-1 block text-xs font-medium uppercase tracking-[0.18em] text-slate-500">Stream name</span>
                  <input
                    className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm"
                    value={streamName}
                    onChange={(e: ChangeEvent<HTMLInputElement>) => setStreamName(e.target.value)}
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-xs font-medium uppercase tracking-[0.18em] text-slate-500">Scenario</span>
                  <select
                    className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm"
                    value={selectedScenario}
                    onChange={(e: ChangeEvent<HTMLSelectElement>) => setSelectedScenario(e.target.value)}
                  >
                    {scenarios.map((row) => (
                      <option key={row.scenario_id} value={row.scenario_id}>
                        {row.label}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="grid grid-cols-2 gap-3">
                  <label className="block text-sm">
                    <span className="mb-1 block text-xs font-medium uppercase tracking-[0.18em] text-slate-500">Tick sec</span>
                    <input
                      className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm"
                      type="number"
                      step="0.1"
                      min="0.25"
                      value={sampleInterval}
                      onChange={(e: ChangeEvent<HTMLInputElement>) => setSampleInterval(Number(e.target.value))}
                    />
                  </label>
                  <label className="block text-sm">
                    <span className="mb-1 block text-xs font-medium uppercase tracking-[0.18em] text-slate-500">History</span>
                    <input
                      className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm"
                      type="number"
                      min="180"
                      value={maxPoints}
                      onChange={(e: ChangeEvent<HTMLInputElement>) => setMaxPoints(Number(e.target.value))}
                    />
                  </label>
                </div>
                <div className="flex flex-wrap gap-2 pt-1">
                  <Button onClick={handleStart} disabled={isBusy || !!streamId} className="rounded-xl">
                    <Play className="mr-2 h-4 w-4" />
                    Start Simulation
                  </Button>
                  <Button variant="outline" onClick={handleStop} disabled={isBusy || !streamId} className="rounded-xl">
                    <Square className="mr-2 h-4 w-4" />
                    Stop
                  </Button>
                </div>
                {scenario ? (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
                    <div className="font-semibold text-slate-900">{scenario.label}</div>
                    <div className="mt-1">{scenario.description}</div>
                    <div className="mt-2 text-xs text-slate-500">Expected driver: {scenario.expected_driver}</div>
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </div>

        {state?.asset_context ? (
          <div className="sticky top-3 z-10 space-y-3 rounded-2xl border border-slate-200 bg-white/95 p-4 shadow-sm backdrop-blur">
            <div className="flex flex-wrap gap-2">
              {Object.entries(state.asset_context).map(([key, value]) => (
                <div key={key} className="inline-flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs">
                  <span className="uppercase tracking-[0.16em] text-slate-500">{formatKey(key)}</span>
                  <span className="font-medium text-slate-900">{String(value)}</span>
                </div>
              ))}
            </div>
            {dataQualitySummary ? (
              <div className="grid gap-2 md:grid-cols-5">
                <div className="rounded-xl border border-slate-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
                  OPC: {dataQualitySummary.opc_quality}
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                  Latency: {dataQualitySummary.latency_ms} ms
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                  Packet loss: {dataQualitySummary.packet_loss_pct}%
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                  Comm: {dataQualitySummary.comm_state}
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
                  Stale / frozen / bad: {state.data_quality.stale_tags.length} / {state.data_quality.frozen_tags.length} / {state.data_quality.bad_quality_tags.length}
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        {error ? (
          <Card className="border-red-200 bg-red-50">
            <CardContent className="flex items-center gap-3 p-4 text-sm text-red-700">
              <AlertTriangle className="h-4 w-4" />
              <span>{error}</span>
            </CardContent>
          </Card>
        ) : null}

        <div className="grid gap-6 xl:grid-cols-[300px,minmax(0,1fr)]">
          <Card className="rounded-[28px] border-white/70 bg-white/90 shadow-[0_18px_50px_rgba(15,23,42,0.08)]">
            <CardHeader>
              <CardTitle>Plant Status</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
                <div className="text-xs font-medium uppercase tracking-[0.2em] text-slate-500">Operational brief</div>
                <div className="mt-2 leading-6">{summarySentence}</div>
              </div>
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div className="rounded-2xl border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase tracking-[0.18em] text-slate-500">Source</div>
                  <div className="mt-2 font-medium text-slate-950">{streamId ? 'Simulation running' : 'Waiting to start'}</div>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-3">
                  <div className="text-[11px] uppercase tracking-[0.18em] text-slate-500">Mode</div>
                  <div className="mt-2 font-medium text-slate-950">{state?.asset_context.mode ?? 'steady_state'}</div>
                </div>
              </div>
              {state?.data_quality.per_signal ? (
                <div className="rounded-2xl border border-slate-200 p-3">
                  <div className="mb-2 flex items-center gap-2 text-sm font-medium text-slate-900">
                    <ShieldAlert className="h-4 w-4" />
                    Per-tag quality
                  </div>
                  <div className="space-y-2">
                    {state.data_quality.per_signal.map((item) => (
                      <div key={item.parameter} className="flex items-center justify-between rounded-xl bg-slate-50 px-3 py-2 text-xs">
                        <div className="font-medium text-slate-900">{item.parameter.toUpperCase()}</div>
                        <div className="flex items-center gap-2 text-slate-600">
                          <span>{item.opc_quality}</span>
                          {item.is_stale ? <span className="rounded-full bg-amber-100 px-2 py-0.5 text-amber-700">stale</span> : null}
                          {item.is_frozen ? <span className="rounded-full bg-orange-100 px-2 py-0.5 text-orange-700">frozen</span> : null}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>

          <div className="space-y-6">
            <div className="grid gap-4 md:grid-cols-5">
              {(['a', 'b', 'c', 'd', 'e'] as const).map((signal) => {
                const drift = signalStateMap.get(signal);
                return (
                  <Card key={signal} className={`rounded-[24px] border-white/70 bg-white/90 shadow-[0_14px_36px_rgba(15,23,42,0.06)] transition-all duration-300 ${selectedIncident?.parameter === signal ? 'border-slate-950 -translate-y-0.5 shadow-[0_18px_42px_rgba(15,23,42,0.12)]' : 'border-slate-200'}`}>
                    <CardContent className="p-4">
                      <div className="flex items-center justify-between">
                        <div className="text-xs uppercase tracking-[0.18em] text-slate-500">Signal {signal}</div>
                        <span className={anomalyClassName(drift?.anomaly_category)}>
                          {(drift?.anomaly_category ?? 'normal').replace(/_/g, ' ')}
                        </span>
                      </div>
                      <div className="mt-3 text-3xl font-semibold tracking-tight text-slate-950">
                        {typeof drift?.latest_value === 'number' ? drift.latest_value.toFixed(2) : '--'}
                      </div>
                      <div className="mt-2 grid grid-cols-2 gap-2 text-xs text-slate-500">
                        <div>Shift {drift ? `${drift.mean_shift_z.toFixed(2)} sigma` : '--'}</div>
                        <div>Point z {drift ? drift.latest_point_z.toFixed(2) : '--'}</div>
                      </div>
                      <div className="mt-3 h-14 overflow-hidden rounded-xl border border-slate-100 bg-slate-50/80 px-1 py-1">
                        <ResponsiveContainer width="100%" height="100%">
                          <AreaChart data={sparklineRows}>
                            <Area
                              type="monotone"
                              dataKey={signal}
                              stroke={SIGNAL_COLORS[signal]}
                              fill={SIGNAL_COLORS[signal]}
                              fillOpacity={0.16}
                              strokeWidth={2}
                              isAnimationActive={false}
                            />
                          </AreaChart>
                        </ResponsiveContainer>
                      </div>
                      <div className={`mt-3 inline-flex rounded-full px-2 py-1 text-[11px] font-medium ${drift?.drift_active ? 'bg-red-100 text-red-700' : 'bg-emerald-100 text-emerald-700'}`}>
                        {drift?.drift_active ? drift.severity : 'stable'}
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>

            <div className="grid gap-6 xl:grid-cols-[minmax(0,1.75fr)_390px]">
              <Card className="rounded-[28px] border-white/70 bg-white/92 shadow-[0_20px_60px_rgba(15,23,42,0.08)]">
                <CardHeader className="flex flex-row items-center justify-between border-b border-slate-100 bg-gradient-to-r from-slate-50 to-white">
                  <CardTitle className="flex items-center gap-2">
                    <Activity className="h-5 w-5" />
                    Live Signal Replay
                  </CardTitle>
                  <div className="flex flex-wrap gap-2">
                    <button className={pillClassName(showTarget)} onClick={() => setShowTarget((value) => !value)} type="button">Target</button>
                    <button className={pillClassName(showControlLimits)} onClick={() => setShowControlLimits((value) => !value)} type="button">UCL/LCL</button>
                    <button className={pillClassName(showSpecBand)} onClick={() => setShowSpecBand((value) => !value)} type="button">USL/LSL</button>
                    <button className={pillClassName(showGolden)} onClick={() => setShowGolden((value) => !value)} type="button">Golden</button>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4 p-5">
                  <div className="flex flex-wrap gap-2">
                    {(['a', 'b', 'c', 'd', 'e'] as const).map((signal) => {
                      const active = selectedIncident?.parameter === signal;
                      return (
                        <button
                          key={signal}
                          type="button"
                          onClick={() => {
                            const incident = incidents.find((row) => row.parameter === signal);
                            if (incident) setSelectedIncidentId(incident.incident_id);
                          }}
                          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-xs transition ${active ? 'border-slate-950 bg-slate-950 text-white' : 'border-slate-200 bg-white text-slate-600'}`}
                        >
                          <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: SIGNAL_COLORS[signal] }} />
                          {signal.toUpperCase()}
                        </button>
                      );
                    })}
                  </div>
                  <div className="h-[560px] rounded-[24px] border border-slate-100 bg-[linear-gradient(180deg,#ffffff_0%,#f8fafc_100%)] p-3">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={chartRows}>
                        <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" />
                        <XAxis dataKey="tick" stroke="#64748b" />
                        <YAxis stroke="#64748b" />
                        <Tooltip />
                        <Legend />
                        {targetSpecs && showSpecBand ? (
                          <ReferenceArea y1={targetSpecs.lsl} y2={targetSpecs.usl} fill="#dcfce7" fillOpacity={0.12} />
                        ) : null}
                        {targetSpecs && showTarget ? <ReferenceLine y={targetSpecs.target} stroke="#16a34a" strokeDasharray="4 4" /> : null}
                        {targetSpecs && showControlLimits ? (
                          <>
                            <ReferenceLine y={targetSpecs.ucl} stroke="#f59e0b" strokeDasharray="3 3" />
                            <ReferenceLine y={targetSpecs.lcl} stroke="#f59e0b" strokeDasharray="3 3" />
                          </>
                        ) : null}
                        {selectedIncident ? (
                          <ReferenceLine
                            x={selectedIncident.first_seen_tick}
                            stroke="#e11d48"
                            strokeDasharray="6 4"
                            label={{ value: `Incident ${selectedIncident.parameter.toUpperCase()}`, position: 'insideTopRight', fill: '#be123c', fontSize: 11 }}
                          />
                        ) : null}
                        {(['a', 'b', 'c', 'd', 'e'] as const).map((signal) => (
                          <Line
                            key={signal}
                            type="monotone"
                            dataKey={signal}
                            stroke={SIGNAL_COLORS[signal]}
                            dot={false}
                            strokeOpacity={!selectedIncident || signal === selectedIncident.parameter ? 1 : 0.22}
                            strokeWidth={signal === selectedIncident?.parameter ? 4 : signal === (state?.target_parameter ?? 'a') ? 3 : 2}
                          />
                        ))}
                        {targetSpecs && showGolden ? (
                          <Line
                            type="monotone"
                            data={chartRows.map((row) => ({ tick: row.tick, golden: targetSpecs.golden_mean }))}
                            dataKey="golden"
                            stroke="#475569"
                            dot={false}
                            strokeDasharray="2 4"
                          />
                        ) : null}
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </CardContent>
              </Card>

              <Card className="sticky top-24 self-start rounded-[28px] border-white/70 bg-white/92 shadow-[0_20px_60px_rgba(15,23,42,0.08)]">
                <CardHeader className="border-b border-slate-100">
                  <div className="flex items-center justify-between gap-3">
                    <div>
                      <CardTitle className="text-xl">Incident Drawer</CardTitle>
                      <p className="mt-1 text-sm text-slate-500">Summary, root cause, and actions in one place.</p>
                    </div>
                    <span className={`rounded-full px-3 py-1 text-xs font-medium ${incidents.length ? 'bg-rose-100 text-rose-700' : 'bg-emerald-100 text-emerald-700'}`}>
                      {incidents.length ? `${incidents.length} open` : 'Clear'}
                    </span>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4 p-5">
                  <div className="space-y-2">
                    {incidents.length === 0 ? <div className="text-sm text-slate-500">No incidents yet. Start a simulation and wait for sustained change.</div> : null}
                    {incidents.map((incident) => (
                      <button
                        key={incident.incident_id}
                        type="button"
                        onClick={() => setSelectedIncidentId(incident.incident_id)}
                        className={`w-full rounded-2xl border px-3 py-3 text-left transition ${selectedIncidentId === incident.incident_id ? 'border-slate-950 bg-slate-950 text-white' : 'border-slate-200 bg-white hover:border-slate-400'}`}
                      >
                        <div className="flex items-center justify-between text-sm font-medium">
                          <span>{incident.parameter.toUpperCase()} / {incident.anomaly_category.replace(/_/g, ' ')}</span>
                          <span className="text-xs opacity-80">{incident.current_severity}</span>
                        </div>
                        <div className="mt-1 text-xs opacity-80">Tick {incident.first_seen_tick} / {incident.latest_mean_shift_z.toFixed(2)} sigma / {incident.ack_state}</div>
                      </button>
                    ))}
                  </div>

                  <div className="flex flex-wrap gap-2">
                    <button type="button" className={pillClassName(incidentTab === 'summary')} onClick={() => setIncidentTab('summary')}>Summary</button>
                    <button type="button" className={pillClassName(incidentTab === 'rootcause')} onClick={() => setIncidentTab('rootcause')}>Root Cause</button>
                    <button type="button" className={pillClassName(incidentTab === 'actions')} onClick={() => setIncidentTab('actions')}>Actions</button>
                  </div>

                  {!selectedIncident ? <div className="text-sm text-slate-500">Select an incident to inspect the drawer.</div> : null}

                  {selectedIncident && incidentTab === 'summary' ? (
                    <div className="space-y-3 text-sm">
                      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-slate-700">
                        {state?.why_alert_fired
                          ? `Incident ${state.why_alert_fired.incident_id ?? '-'} fired on ${state.why_alert_fired.parameter.toUpperCase()} because the recent window moved ${state.why_alert_fired.sigma_shift.toFixed(2)} sigma from baseline during ${state.why_alert_fired.current_mode}.`
                          : `Incident ${selectedIncident.incident_id} is active on ${selectedIncident.parameter.toUpperCase()}.`}
                      </div>
                      <div className="grid grid-cols-2 gap-3 text-xs text-slate-600">
                        <div className="rounded-xl border border-slate-200 bg-white p-3">Lifecycle<br /><span className="font-medium text-slate-900">{selectedIncident.lifecycle?.status ?? selectedIncident.ack_state}</span></div>
                        <div className="rounded-xl border border-slate-200 bg-white p-3">Owner<br /><span className="font-medium text-slate-900">{selectedIncident.owner_role}</span></div>
                        <div className="rounded-xl border border-slate-200 bg-white p-3">Related mode<br /><span className="font-medium text-slate-900">{selectedIncident.related_mode ?? '-'}</span></div>
                        <div className="rounded-xl border border-slate-200 bg-white p-3">Baseline mode<br /><span className="font-medium text-slate-900">{selectedIncident.baseline_mode ?? '-'}</span></div>
                      </div>
                      {state?.why_alert_fired ? (
                        <div className="rounded-2xl border border-slate-200 bg-white p-4 text-xs text-slate-700">
                          <div className="mb-2 flex items-center gap-2 font-medium text-slate-900">
                            <Gauge className="h-4 w-4" />
                            Trigger proof
                          </div>
                          <div className="grid grid-cols-2 gap-2">
                            <div>Baseline mean: {state.why_alert_fired.baseline_mean.toFixed(2)}</div>
                            <div>Current mean: {state.why_alert_fired.current_mean.toFixed(2)}</div>
                            <div>Persistence: {(state.why_alert_fired.persistence * 100).toFixed(0)}%</div>
                            <div>Samples: {state.why_alert_fired.sample_count}</div>
                            <div>Baseline mode: {state.why_alert_fired.baseline_mode}</div>
                            <div>Current mode: {state.why_alert_fired.current_mode}</div>
                          </div>
                          <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
                            <div className="font-medium text-slate-900">Threshold rule</div>
                            <div className="mt-1">{state.why_alert_fired.threshold_rule}</div>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  {selectedIncident && incidentTab === 'rootcause' ? (
                    !rootCause ? (
                      <div className="text-sm text-slate-500">No root-cause evidence yet for the selected incident.</div>
                    ) : (
                      <div className="space-y-3">
                        <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">{rootCause.summary}</div>
                        <Table>
                          <TableHeader>
                            <TableRow>
                              <TableHead>Candidate</TableHead>
                              <TableHead>Lead</TableHead>
                              <TableHead>Lag corr</TableHead>
                              <TableHead>Class</TableHead>
                              <TableHead>Confidence</TableHead>
                            </TableRow>
                          </TableHeader>
                          <TableBody>
                            {rootCause.candidates.map((row) => (
                              <TableRow key={row.parameter}>
                                <TableCell className="font-medium text-slate-900">{row.parameter}</TableCell>
                                <TableCell>{row.lead_time_ticks ?? '-'}</TableCell>
                                <TableCell>{row.lagged_correlation.toFixed(2)}</TableCell>
                                <TableCell>{row.evidence_class}</TableCell>
                                <TableCell>{(row.confidence_score * 100).toFixed(0)}%</TableCell>
                              </TableRow>
                            ))}
                          </TableBody>
                        </Table>
                      </div>
                    )
                  ) : null}

                  {selectedIncident && incidentTab === 'actions' ? (
                    <div className="space-y-4">
                      <textarea
                        className="min-h-[92px] w-full rounded-2xl border border-slate-200 bg-slate-50 px-3 py-3 text-sm"
                        placeholder="Operator note or action taken"
                        value={incidentNote}
                        onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setIncidentNote(e.target.value)}
                      />
                      <div className="flex flex-wrap gap-2">
                        <Button size="sm" variant="outline" onClick={() => handleIncidentAction('acknowledged')}>Acknowledge</Button>
                        <Button size="sm" variant="outline" onClick={() => handleIncidentAction('escalated')}>Escalate</Button>
                        <Button size="sm" variant="outline" onClick={() => handleIncidentAction('resolved')}>Resolve</Button>
                      </div>
                      <div className="space-y-3 text-sm text-slate-700">
                        {Object.entries(recommendedChecks).map(([role, checks]) => (
                          <div key={role} className="rounded-2xl border border-slate-200 bg-slate-50 p-3">
                            <div className="font-medium text-slate-950">{ROLE_LABELS[role] ?? role}</div>
                            <div className="mt-2 space-y-2">
                              {checks.map((check) => {
                                const checked = completedChecks[`${role}:${check}`] ?? false;
                                return (
                                  <button
                                    key={check}
                                    type="button"
                                    onClick={() => toggleCheck(role, check)}
                                    className="flex w-full items-start gap-2 rounded-xl bg-white px-3 py-2 text-left text-xs text-slate-700"
                                  >
                                    <CheckSquare className={`mt-0.5 h-4 w-4 ${checked ? 'text-emerald-600' : 'text-slate-300'}`} />
                                    <span className={checked ? 'line-through text-slate-400' : ''}>{check}</span>
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}
                </CardContent>
              </Card>
            </div>
          </div>
        </div>

        <Card className="rounded-[28px] border-white/70 bg-white/92 shadow-[0_20px_60px_rgba(15,23,42,0.08)]">
          <CardHeader className="flex flex-col gap-3 border-b border-slate-100 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <CardTitle className="text-xl">Operational Details</CardTitle>
              <p className="mt-1 text-sm text-slate-500">Deep engineering detail stays below the main operational view and only opens when selected.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={pillClassName(detailTab === 'quality')} onClick={() => setDetailTab('quality')}>Data Quality</button>
              <button type="button" className={pillClassName(detailTab === 'timeline')} onClick={() => setDetailTab('timeline')}>Timeline</button>
              <button type="button" className={pillClassName(detailTab === 'handoff')} onClick={() => setDetailTab('handoff')}>Handoff</button>
              <button type="button" className={pillClassName(detailTab === 'methodology')} onClick={() => setDetailTab('methodology')}>Methodology</button>
              <button type="button" className={pillClassName(detailTab === 'raw')} onClick={() => setDetailTab('raw')}>Raw Data</button>
            </div>
          </CardHeader>
          {detailTab === 'quality' ? (
            <CardContent className="grid gap-5 p-5 lg:grid-cols-[0.95fr,1.05fr]">
              <div className="space-y-3">
                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-700">
                  <div className="text-xs font-medium uppercase tracking-[0.22em] text-slate-500">Quality summary</div>
                  <div className="mt-3 grid grid-cols-2 gap-3">
                    <div>OPC quality <span className="font-medium text-slate-900">{dataQualitySummary?.opc_quality ?? '-'}</span></div>
                    <div>Comm state <span className="font-medium text-slate-900">{dataQualitySummary?.comm_state ?? '-'}</span></div>
                    <div>Latency <span className="font-medium text-slate-900">{dataQualitySummary?.latency_ms ?? 0} ms</span></div>
                    <div>Packet loss <span className="font-medium text-slate-900">{dataQualitySummary?.packet_loss_pct ?? 0}%</span></div>
                    <div>Clock skew <span className="font-medium text-slate-900">{state?.data_quality.clock_skew_ms ?? 0} ms</span></div>
                    <div>Missing samples <span className="font-medium text-slate-900">{state?.data_quality.missing_samples ?? 0}</span></div>
                  </div>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4 text-xs text-slate-600">
                  Stale tags: {state?.data_quality.stale_tags.join(', ') || 'None'}<br />
                  Frozen tags: {state?.data_quality.frozen_tags.join(', ') || 'None'}<br />
                  Bad quality tags: {state?.data_quality.bad_quality_tags.join(', ') || 'None'}
                </div>
              </div>
              <div className="space-y-2">
                {state?.data_quality.per_signal?.map((item) => (
                  <div key={item.parameter} className="flex items-center justify-between rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm">
                    <div>
                      <div className="font-medium text-slate-900">{item.parameter.toUpperCase()}</div>
                      <div className="mt-1 text-xs text-slate-500">Freshness {item.freshness_sec}s / Latency {item.latency_ms ?? 0} ms</div>
                    </div>
                    <div className="flex items-center gap-2 text-xs">
                      <span className="rounded-full bg-white px-2 py-1 text-slate-600">{item.opc_quality}</span>
                      {item.is_stale ? <span className="rounded-full bg-amber-100 px-2 py-1 text-amber-700">stale</span> : null}
                      {item.is_frozen ? <span className="rounded-full bg-orange-100 px-2 py-1 text-orange-700">frozen</span> : null}
                    </div>
                  </div>
                ))}
              </div>
            </CardContent>
          ) : null}
        </Card>

        {false ? (
        <div className="grid gap-6 xl:grid-cols-[1.1fr,1.5fr,1.2fr]">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <AlertTriangle className="h-5 w-5" />
                Incidents
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {incidents.length === 0 ? <div className="text-sm text-slate-500">No incidents yet. Start a simulation and wait for drift.</div> : null}
              {incidents.map((incident) => (
                <button
                  key={incident.incident_id}
                  type="button"
                  onClick={() => setSelectedIncidentId(incident.incident_id)}
                  className={`w-full rounded-lg border px-3 py-3 text-left transition-colors ${selectedIncidentId === incident.incident_id ? 'border-slate-950 bg-slate-950 text-white' : 'border-slate-200 bg-white hover:border-slate-400'}`}
                >
                  <div className="flex items-center justify-between text-sm font-medium">
                    <span>{incident.parameter} / {(incident.anomaly_category ?? 'normal').replace(/_/g, ' ')}</span>
                    <span className="text-xs opacity-80">{incident.current_severity}</span>
                  </div>
                  <div className="mt-1 text-xs opacity-80">
                    Tick {incident.first_seen_tick} / {incident.latest_mean_shift_z.toFixed(2)} sigma / {incident.ack_state}
                  </div>
                </button>
              ))}
              {selectedIncident ? (
                <div className="rounded-lg border border-slate-200 p-3 space-y-3">
                  <div className="grid grid-cols-2 gap-2 text-xs text-slate-600">
                    <div>Lifecycle: {selectedIncident.lifecycle?.status ?? selectedIncident.ack_state}</div>
                    <div>Owner: {selectedIncident.owner_role}</div>
                    <div>Related mode: {selectedIncident.related_mode ?? '-'}</div>
                    <div>Baseline mode: {selectedIncident.baseline_mode ?? '-'}</div>
                  </div>
                  <textarea
                    className="min-h-[84px] w-full rounded-md border border-slate-300 px-3 py-2"
                    placeholder="Operator note or action taken"
                    value={incidentNote}
                    onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setIncidentNote(e.target.value)}
                  />
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" variant="outline" onClick={() => handleIncidentAction('acknowledged')}>Acknowledge</Button>
                    <Button size="sm" variant="outline" onClick={() => handleIncidentAction('escalated')}>Escalate</Button>
                    <Button size="sm" variant="outline" onClick={() => handleIncidentAction('resolved')}>Resolve</Button>
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Root-Cause Evidence Table</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {!rootCause ? <div className="text-sm text-slate-500">Select an incident to view likely upstream causes.</div> : null}
              {rootCause ? (
                <>
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">{rootCause?.summary}</div>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Candidate</TableHead>
                        <TableHead>Lead</TableHead>
                        <TableHead>Lag corr</TableHead>
                        <TableHead>Evidence class</TableHead>
                        <TableHead>Confidence</TableHead>
                        <TableHead>Counter-evidence</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {rootCause?.candidates.map((row) => (
                        <TableRow key={row.parameter}>
                          <TableCell className="font-medium text-slate-900">{row.parameter}</TableCell>
                          <TableCell>{row.lead_time_ticks ?? '-'}</TableCell>
                          <TableCell>{row.lagged_correlation.toFixed(2)}</TableCell>
                          <TableCell>{row.evidence_class}</TableCell>
                          <TableCell>{(row.confidence_score * 100).toFixed(0)}%</TableCell>
                          <TableCell className="max-w-[220px] text-xs text-amber-700">
                            {row.counter_evidence?.length ? row.counter_evidence.join(' ') : 'None'}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </>
              ) : null}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ClipboardList className="h-5 w-5" />
                Role-Based Checks
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm text-slate-700">
              {Object.entries(recommendedChecks).map(([role, checks]) => (
                <div key={role} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <div className="font-medium text-slate-950">{ROLE_LABELS[role] ?? role}</div>
                  <div className="mt-2 space-y-2">
                    {checks.map((check) => {
                      const checked = completedChecks[`${role}:${check}`] ?? false;
                      return (
                        <button
                          key={check}
                          type="button"
                          onClick={() => toggleCheck(role, check)}
                          className="flex w-full items-start gap-2 rounded-lg bg-white px-3 py-2 text-left text-xs text-slate-700"
                        >
                          <CheckSquare className={`mt-0.5 h-4 w-4 ${checked ? 'text-emerald-600' : 'text-slate-300'}`} />
                          <span className={checked ? 'line-through text-slate-400' : ''}>{check}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
        ) : null}

        {detailTab === 'timeline' || detailTab === 'handoff' ? (
        <div className="grid gap-6 xl:grid-cols-[1.15fr,0.85fr]">
          {detailTab === 'timeline' ? (
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle>Incident Timeline</CardTitle>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={pillClassName(timelineFilter === 'selected')} onClick={() => setTimelineFilter('selected')}>Selected</button>
                <button type="button" className={pillClassName(timelineFilter === 'all')} onClick={() => setTimelineFilter('all')}>All</button>
                <button type="button" className={pillClassName(timelineFilter === 'actions')} onClick={() => setTimelineFilter('actions')}>Actions</button>
                <button type="button" className={pillClassName(timelineFilter === 'system')} onClick={() => setTimelineFilter('system')}>System</button>
              </div>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="overflow-x-auto pb-2">
                <div className="flex min-w-max items-start gap-3">
                  {timelineRailEvents.map((event, index) => (
                    <div key={`rail-${event.event_id}`} className="flex items-center gap-3">
                      <div className="w-[220px] rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
                        <div className="text-[11px] uppercase tracking-[0.18em] text-slate-500">{event.event_type.replace(/_/g, ' ')}</div>
                        <div className="mt-1 text-sm font-medium text-slate-900">{event.title}</div>
                        <div className="mt-2 text-xs text-slate-500">{new Date((event.event_at ?? event.timestamp) || '').toLocaleString()}</div>
                      </div>
                      {index < timelineRailEvents.length - 1 ? <div className="h-px w-8 bg-slate-300" /> : null}
                    </div>
                  ))}
                  {timelineRailEvents.length === 0 ? (
                    <div className="rounded-2xl border border-dashed border-slate-200 bg-slate-50 px-4 py-6 text-sm text-slate-500">
                      No timeline rail events for this filter yet.
                    </div>
                  ) : null}
                </div>
              </div>
              {filteredTimeline.map((event) => (
                <div key={event.event_id} className="rounded-lg border border-slate-200 p-3 text-sm">
                  <div className="flex items-center justify-between gap-3">
                    <div className="font-medium text-slate-900">{event.title}</div>
                    <div className="text-xs text-slate-500">{new Date((event.event_at ?? event.timestamp) || '').toLocaleString()}</div>
                  </div>
                  <div className="mt-1 text-xs text-slate-600">{event.detail}</div>
                </div>
              ))}
              {filteredTimeline.length === 0 ? <div className="text-sm text-slate-500">No timeline entries for the selected filter yet.</div> : null}
            </CardContent>
          </Card>
          ) : null}

          {detailTab === 'handoff' ? (
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="flex items-center gap-2">
                <Wrench className="h-5 w-5" />
                Shift Handoff Notes
              </CardTitle>
              <Button variant="outline" size="sm" onClick={() => setShowHandoffComposer((value) => !value)}>
                {showHandoffComposer ? 'Hide composer' : 'Add note'}
              </Button>
            </CardHeader>
            <CardContent className="space-y-3">
              {showHandoffComposer ? (
                <div className="rounded-lg border border-slate-200 p-3 space-y-3">
                  <div className="grid grid-cols-2 gap-3">
                    <input
                      className="w-full rounded-md border border-slate-300 px-3 py-2"
                      placeholder="Author"
                      value={handoffAuthor}
                      onChange={(e: ChangeEvent<HTMLInputElement>) => setHandoffAuthor(e.target.value)}
                    />
                    <input
                      className="w-full rounded-md border border-slate-300 px-3 py-2"
                      placeholder="Shift"
                      value={handoffShift}
                      onChange={(e: ChangeEvent<HTMLInputElement>) => setHandoffShift(e.target.value)}
                    />
                  </div>
                  <div className="grid gap-2 md:grid-cols-3">
                    <button type="button" className={pillClassName(false)} onClick={() => setHandoffText('What changed: ')}>What changed</button>
                    <button type="button" className={pillClassName(false)} onClick={() => setHandoffText('What was checked: ')}>What was checked</button>
                    <button type="button" className={pillClassName(false)} onClick={() => setHandoffText('What to watch next: ')}>What to watch next</button>
                  </div>
                  <textarea
                    className="min-h-[96px] w-full rounded-md border border-slate-300 px-3 py-2"
                    placeholder="Add note for next shift..."
                    value={handoffText}
                    onChange={(e: ChangeEvent<HTMLTextAreaElement>) => setHandoffText(e.target.value)}
                  />
                  <Button variant="outline" onClick={handleAddHandoff} disabled={!streamId || !handoffText.trim()}>
                    Save handoff note
                  </Button>
                </div>
              ) : null}
              <div className="space-y-2">
                {(handoffNotes as LiveMonitoringHandoffNote[]).map((note) => (
                  <div key={note.note_id} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm">
                    <div className="flex items-center justify-between gap-3">
                      <div className="font-medium text-slate-900">{note.author} - {note.shift}</div>
                      <div className="text-xs text-slate-500">{new Date(note.created_at).toLocaleString()}</div>
                    </div>
                    <div className="mt-1 text-xs text-slate-600">{note.text}</div>
                  </div>
                ))}
                {handoffNotes.length === 0 ? <div className="text-sm text-slate-500">No shift handoff notes yet.</div> : null}
              </div>
            </CardContent>
          </Card>
          ) : null}
        </div>
        ) : null}

        {detailTab === 'methodology' ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <ClipboardList className="h-5 w-5" />
              Methodology / Integration Help
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 text-sm text-slate-700">
            <details className="rounded-lg border border-slate-200 bg-slate-50 p-4" open>
              <summary className="cursor-pointer font-medium text-slate-900">How to connect OPC / PLC data</summary>
              <div className="mt-3 space-y-3">
                <p>
                  Use the simulator contract first, then swap only the ingestion layer. Keep the internal event shape the same as the live-monitoring stream:
                  <code className="ml-1 rounded bg-white px-2 py-1 text-xs">{'{ asset_id, timestamp, signals: { a, b, c, d, e } }'}</code>
                </p>
                <div>
                  <div className="font-medium text-slate-900">Recommended path</div>
                  <ul className="mt-2 space-y-1 text-xs">
                    <li>1. Create an OPC UA or PLC polling adapter outside the page layer.</li>
                    <li>2. Read tag value, timestamp, and quality bit for each monitored signal.</li>
                    <li>3. Map plant tags into stable internal names such as `a`, `b`, `c`, `d`, `e` or real parameter ids.</li>
                    <li>4. Send each sample into the same live-monitoring service used by the simulator.</li>
                    <li>5. Preserve per-tag quality so `communication_issue` and `sensor_dropout_flatline` remain diagnosable.</li>
                  </ul>
                </div>
                <div>
                  <div className="font-medium text-slate-900">Minimum data needed from OPC / PLC</div>
                  <ul className="mt-2 space-y-1 text-xs">
                    <li>Tag name / parameter id</li>
                    <li>Value</li>
                    <li>Source timestamp</li>
                    <li>Quality status (`good`, `uncertain`, `bad`)</li>
                    <li>Optional mode context such as startup, steady state, changeover, cleaning</li>
                  </ul>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
                  <div className="font-medium text-slate-900">Suggested backend shape</div>
                  <pre className="mt-2 overflow-x-auto whitespace-pre-wrap text-slate-700">{`{
  "asset_id": "line_1",
  "timestamp": "2026-03-30T12:00:00Z",
  "mode": "steady_state",
  "signals": {
    "a": { "value": 45.2, "opc_quality": "good" },
    "b": { "value": 56.8, "opc_quality": "good" },
    "c": { "value": 61.1, "opc_quality": "uncertain" }
  }
}`}</pre>
                </div>
              </div>
            </details>

            <details className="rounded-lg border border-slate-200 bg-slate-50 p-4">
              <summary className="cursor-pointer font-medium text-slate-900">How to connect a SQL database or historian</summary>
              <div className="mt-3 space-y-3">
                <p>
                  Use SQL or historian data for replay, baseline building, and incident backfill. The live page should still consume a normalized stream, even if the source is a table.
                </p>
                <div>
                  <div className="font-medium text-slate-900">Recommended path</div>
                  <ul className="mt-2 space-y-1 text-xs">
                    <li>1. Create a database reader for SQL Server, PostgreSQL, MySQL, or historian API.</li>
                    <li>2. Read ordered rows by asset and timestamp.</li>
                    <li>3. Normalize columns into `timestamp`, `mode`, and signal values.</li>
                    <li>4. Feed that data into the same analysis service used by the live simulator.</li>
                    <li>5. Store incidents, notes, and acknowledgements in a separate incident table instead of the raw historian table.</li>
                  </ul>
                </div>
                <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
                  <div className="font-medium text-slate-900">Example SQL source table</div>
                  <pre className="mt-2 overflow-x-auto whitespace-pre-wrap text-slate-700">{`process_samples(
  asset_id VARCHAR,
  sample_time TIMESTAMP,
  operating_mode VARCHAR,
  a DOUBLE,
  b DOUBLE,
  c DOUBLE,
  d DOUBLE,
  e DOUBLE,
  opc_quality_a VARCHAR,
  opc_quality_b VARCHAR
)`}</pre>
                </div>
                <div>
                  <div className="font-medium text-slate-900">Best practice</div>
                  <ul className="mt-2 space-y-1 text-xs">
                    <li>Keep raw source data immutable.</li>
                    <li>Write alerts, acknowledgements, and handoff notes into separate event tables.</li>
                    <li>Use mode-aware and recipe-aware baselines when training thresholds from SQL history.</li>
                  </ul>
                </div>
              </div>
            </details>
          </CardContent>
        </Card>
        ) : null}

        {detailTab === 'raw' ? (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <CardTitle>Raw Generated Data</CardTitle>
            <div className="text-xs text-slate-500">
              Signals 5 / Open incidents {incidents.length} / Drifting {activeDrifts} / Outliers {activeOutliers}
            </div>
          </CardHeader>
          <CardContent>
            {rawRows.length === 0 ? (
              <div className="text-sm text-slate-500">Start a simulation to inspect generated timestamp/value rows.</div>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Tick</TableHead>
                    <TableHead>Timestamp</TableHead>
                    <TableHead>Mode</TableHead>
                    <TableHead>A</TableHead>
                    <TableHead>B</TableHead>
                    <TableHead>C</TableHead>
                    <TableHead>D</TableHead>
                    <TableHead>E</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rawRows.map((row) => (
                    <TableRow key={`${row.tick}-${row.timestamp}`}>
                      <TableCell className="font-medium text-slate-900">{row.tick}</TableCell>
                      <TableCell className="text-slate-600">{new Date(row.timestamp).toLocaleTimeString()}</TableCell>
                      <TableCell className="text-slate-600">{row.mode}</TableCell>
                      {(['a', 'b', 'c', 'd', 'e'] as const).map((signal) => (
                        <TableCell
                          key={`${row.tick}-${signal}`}
                          className={row.outlier_parameters.includes(signal) ? 'bg-amber-50 font-medium text-amber-700' : 'text-slate-700'}
                        >
                          {row[signal].toFixed(2)}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
        ) : null}
      </div>
    </div>
  );
}
