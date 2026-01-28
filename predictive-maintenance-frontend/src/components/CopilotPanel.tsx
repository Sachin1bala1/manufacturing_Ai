import React, { useState } from 'react';
import { Button } from './ui/button';
import { Card, CardContent, CardHeader, CardTitle } from './ui/card';
import type { CopilotQueryResponse } from '../types/api';
import { apiClient } from '../lib/api';

interface CopilotPanelProps {
  assetId: string;
}

const roles = [
  { value: 'operator', label: 'Operator' },
  { value: 'technician', label: 'Maintenance Technician' },
  { value: 'engineer', label: 'Reliability Engineer' },
];

export function CopilotPanel({ assetId }: CopilotPanelProps) {
  const [role, setRole] = useState('operator');
  const [question, setQuestion] = useState('');
  const [response, setResponse] = useState<CopilotQueryResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async () => {
    if (!question.trim()) return;
    setIsLoading(true);
    setError(null);
    try {
      const result = await apiClient.queryCopilot({
        asset_id: assetId,
        question,
        role,
      });
      setResponse(result);
    } catch (err: any) {
      setError(err.response?.data?.detail || err.message || 'Copilot request failed');
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Engineering Copilot (Decision Support)</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-col md:flex-row gap-3 items-start md:items-center">
          <select
            value={role}
            onChange={(event) => setRole(event.target.value)}
            className="border border-gray-300 rounded-md px-3 py-2 text-sm bg-white"
          >
            {roles.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
          <input
            type="text"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Ask about this asset: e.g., Why is it high risk?"
            className="flex-1 border border-gray-300 rounded-md px-3 py-2 text-sm"
          />
          <Button onClick={handleSubmit} disabled={isLoading || !question.trim()}>
            {isLoading ? 'Analyzing...' : 'Ask'}
          </Button>
        </div>

        {error && <div className="text-sm text-red-600">{error}</div>}

        {response && (
          <div className="space-y-3 text-sm text-gray-700">
            <div className="font-medium text-gray-900">Summary</div>
            <div>{response.summary}</div>

            <div className="font-medium text-gray-900">Evidence Used</div>
            <ul className="list-disc ml-5 space-y-1">
              {response.evidence_used.map((item, idx) => (
                <li key={idx}>{item.source}: {item.detail}</li>
              ))}
            </ul>

            <div className="font-medium text-gray-900">Suggested Next Checks</div>
            <ul className="list-disc ml-5 space-y-1">
              {response.suggested_next_checks.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>

            <div className="text-xs text-gray-500">{response.confidence_disclaimer}</div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
