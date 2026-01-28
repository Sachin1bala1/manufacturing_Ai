import axios from 'axios';
import type {
  RiskSummaryResponse,
  UploadResponse,
  HealthResponse,
  AssetDetails,
  ApiError,
  CopilotContextResponse,
  CopilotQueryRequest,
  CopilotQueryResponse
} from '../types/api';

const API_BASE_URL = '/api';

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000, // 30 seconds
});

// Request interceptor for logging
api.interceptors.request.use(
  (config) => {
    console.log(`API Request: ${config.method?.toUpperCase()} ${config.url}`);
    return config;
  },
  (error) => {
    console.error('API Request Error:', error);
    return Promise.reject(error);
  }
);

// Response interceptor for logging
api.interceptors.response.use(
  (response) => {
    console.log(`API Response: ${response.status} ${response.config.url}`);
    return response;
  },
  (error) => {
    console.error('API Response Error:', error.response?.status, error.response?.data);
    return Promise.reject(error);
  }
);

export const apiClient = {
  // Health check
  async getHealth(): Promise<HealthResponse> {
    const response = await api.get<HealthResponse>('/health');
    return response.data;
  },

  // Upload sensor and maintenance data
  async uploadData(sensorFile: File, maintenanceFile?: File): Promise<UploadResponse> {
    const formData = new FormData();

    formData.append('sensor_data', sensorFile, 'sensor_data.csv');

    if (maintenanceFile) {
      formData.append('maintenance_logs', maintenanceFile, 'maintenance_logs.csv');
    }

    const response = await api.post<UploadResponse>('/upload', formData, {
      headers: {
        'Content-Type': 'multipart/form-data',
      },
    });

    return response.data;
  },

  // Get risk summary for all assets
  async getRiskSummary(): Promise<RiskSummaryResponse> {
    const response = await api.get<RiskSummaryResponse>('/risk_summary');
    return response.data;
  },

  // Get detailed information for specific asset
  async getAssetDetails(assetId: string): Promise<AssetDetails> {
    const response = await api.get<AssetDetails>(`/asset/${assetId}`);
    return response.data;
  },

  async getCopilotContext(assetId: string): Promise<CopilotContextResponse> {
    const response = await api.post<CopilotContextResponse>(`/copilot/context/${assetId}`);
    return response.data;
  },

  async queryCopilot(payload: CopilotQueryRequest): Promise<CopilotQueryResponse> {
    const response = await api.post<CopilotQueryResponse>('/copilot/query', payload);
    return response.data;
  },
};

// Error handling utility
export function isApiError(error: any): error is ApiError {
  return error && typeof error.detail === 'string';
}

// Risk level color mapping
export function getRiskColor(riskScore: number): string {
  if (riskScore <= 30) return 'green';
  if (riskScore <= 70) return 'yellow';
  return 'red';
}

// Risk level text mapping
export function getRiskLevel(riskScore: number): string {
  if (riskScore <= 30) return 'Low';
  if (riskScore <= 70) return 'Medium';
  return 'High';
}
