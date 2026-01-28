import React from 'react';
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  ReferenceArea,
} from 'recharts';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';
import type { SensorHistoryPoint, BaselineBand } from '../types/api';

interface IndicatorTrendsProps {
  sensorHistory: SensorHistoryPoint[];
  baselineBands: Record<string, BaselineBand>;
}

function formatTime(value: string) {
  return new Date(value).toLocaleTimeString();
}

function TrendChart({
  title,
  dataKey,
  color,
  data,
  baseline,
}: {
  title: string;
  dataKey: keyof SensorHistoryPoint;
  color: string;
  data: SensorHistoryPoint[];
  baseline?: BaselineBand;
}) {
  const bandMin = baseline ? baseline.mean - baseline.std : undefined;
  const bandMax = baseline ? baseline.mean + baseline.std : undefined;

  return (
    <div className="h-64">
      <div className="text-sm font-medium text-gray-700 mb-2">{title}</div>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data}>
          <XAxis dataKey="timestamp" tickFormatter={formatTime} />
          <YAxis />
          <Tooltip labelFormatter={(value) => new Date(value as string).toLocaleString()} />
          {baseline && bandMin !== undefined && bandMax !== undefined && (
            <ReferenceArea y1={bandMin} y2={bandMax} fill="#E5E7EB" fillOpacity={0.4} />
          )}
          <Line type="monotone" dataKey={dataKey} stroke={color} strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function IndicatorTrends({ sensorHistory, baselineBands }: IndicatorTrendsProps) {
  if (!sensorHistory.length) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Indicator Trends</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-gray-500">No sensor history available.</CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Indicator Trends</CardTitle>
      </CardHeader>
      <CardContent className="space-y-6">
        <TrendChart
          title="Temperature (C)"
          dataKey="temperature"
          color="#DC2626"
          data={sensorHistory}
          baseline={baselineBands.temperature}
        />
        <TrendChart
          title="Vibration (mm/s)"
          dataKey="vibration"
          color="#2563EB"
          data={sensorHistory}
          baseline={baselineBands.vibration}
        />
        <TrendChart
          title="Alarm Frequency (count/hr)"
          dataKey="alarm_frequency"
          color="#059669"
          data={sensorHistory}
          baseline={baselineBands.alarm_frequency}
        />
      </CardContent>
    </Card>
  );
}
