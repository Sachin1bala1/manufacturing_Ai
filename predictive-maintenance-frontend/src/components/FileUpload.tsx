import React, { useState, useRef } from 'react';
import { Upload, FileText, AlertCircle, CheckCircle } from 'lucide-react';
import { Button } from './ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from './ui/card';
import { apiClient } from '../lib/api';
import type { UploadResponse } from '../types/api';

interface FileUploadProps {
  onUploadSuccess?: () => void;
}

export function FileUpload({ onUploadSuccess }: FileUploadProps) {
  const [sensorFile, setSensorFile] = useState<File | null>(null);
  const [maintenanceFile, setMaintenanceFile] = useState<File | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState<UploadResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const sensorInputRef = useRef<HTMLInputElement>(null);
  const maintenanceInputRef = useRef<HTMLInputElement>(null);

  const validateFile = (file: File): string | null => {
    if (!file.name.toLowerCase().endsWith('.csv')) {
      return 'Only CSV files are allowed';
    }
    if (file.size > 10 * 1024 * 1024) { // 10MB limit
      return 'File size must be less than 10MB';
    }
    return null;
  };

  const handleFileSelect = (
    event: React.ChangeEvent<HTMLInputElement>,
    fileType: 'sensor' | 'maintenance'
  ) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const validationError = validateFile(file);
    if (validationError) {
      setError(validationError);
      return;
    }

    setError(null);
    if (fileType === 'sensor') {
      setSensorFile(file);
    } else {
      setMaintenanceFile(file);
    }
  };

  const handleUpload = async () => {
    if (!sensorFile) {
      setError('Sensor data file is required');
      return;
    }

    setIsUploading(true);
    setError(null);
    setUploadResult(null);

    try {
      const result = await apiClient.uploadData(sensorFile, maintenanceFile || undefined);
      setUploadResult(result);

      if (result.success) {
        onUploadSuccess?.();
      }
    } catch (err: any) {
      const errorMessage = err.response?.data?.detail || err.message || 'Upload failed';
      setError(errorMessage);
    } finally {
      setIsUploading(false);
    }
  };

  const clearFiles = () => {
    setSensorFile(null);
    setMaintenanceFile(null);
    setUploadResult(null);
    setError(null);
    if (sensorInputRef.current) sensorInputRef.current.value = '';
    if (maintenanceInputRef.current) maintenanceInputRef.current.value = '';
  };

  return (
    <Card className="w-full">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Upload className="h-5 w-5" />
          Data Upload
        </CardTitle>
        <CardDescription>
          Upload sensor data and maintenance logs to update the predictive maintenance system.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">
        {/* Sensor Data Upload */}
        <div className="space-y-2">
          <label className="text-sm font-medium">Sensor Data (Required)</label>
          <div className="flex items-center gap-4">
            <input
              ref={sensorInputRef}
              type="file"
              accept=".csv"
              onChange={(e) => handleFileSelect(e, 'sensor')}
              className="hidden"
            />
            <Button
              variant="outline"
              onClick={() => sensorInputRef.current?.click()}
              className="flex items-center gap-2"
            >
              <FileText className="h-4 w-4" />
              {sensorFile ? sensorFile.name : 'Select Sensor CSV'}
            </Button>
            {sensorFile && (
              <CheckCircle className="h-5 w-5 text-green-600" />
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            CSV file containing timestamp, asset_id, temperature, vibration, run_hours
          </p>
        </div>

        {/* Maintenance Logs Upload */}
        <div className="space-y-2">
          <label className="text-sm font-medium">Maintenance Logs (Optional)</label>
          <div className="flex items-center gap-4">
            <input
              ref={maintenanceInputRef}
              type="file"
              accept=".csv"
              onChange={(e) => handleFileSelect(e, 'maintenance')}
              className="hidden"
            />
            <Button
              variant="outline"
              onClick={() => maintenanceInputRef.current?.click()}
              className="flex items-center gap-2"
            >
              <FileText className="h-4 w-4" />
              {maintenanceFile ? maintenanceFile.name : 'Select Maintenance CSV'}
            </Button>
            {maintenanceFile && (
              <CheckCircle className="h-5 w-5 text-green-600" />
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            CSV file containing asset_id, failure_type, failure_date
          </p>
        </div>

        {/* Action Buttons */}
        <div className="flex gap-4">
          <Button
            onClick={handleUpload}
            disabled={!sensorFile || isUploading}
            className="flex items-center gap-2"
          >
            {isUploading ? (
              <>
                <div className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
                Uploading...
              </>
            ) : (
              <>
                <Upload className="h-4 w-4" />
                Upload Data
              </>
            )}
          </Button>

          {(sensorFile || maintenanceFile) && (
            <Button variant="outline" onClick={clearFiles}>
              Clear Files
            </Button>
          )}
        </div>

        {/* Error Display */}
        {error && (
          <div className="flex items-center gap-2 p-4 border border-red-200 bg-red-50 rounded-lg">
            <AlertCircle className="h-5 w-5 text-red-600" />
            <div className="text-sm text-red-800">{error}</div>
          </div>
        )}

        {/* Success Display */}
        {uploadResult && uploadResult.success && (
          <div className="flex items-center gap-2 p-4 border border-green-200 bg-green-50 rounded-lg">
            <CheckCircle className="h-5 w-5 text-green-600" />
            <div className="text-sm text-green-800">
              <div className="font-medium">Upload successful!</div>
              <div className="mt-1">
                Processed {uploadResult.records_processed} records for assets: {uploadResult.assets_updated.join(', ')}
              </div>
            </div>
          </div>
        )}

        {/* Upload Errors */}
        {uploadResult && uploadResult.errors.length > 0 && (
          <div className="flex items-start gap-2 p-4 border border-yellow-200 bg-yellow-50 rounded-lg">
            <AlertCircle className="h-5 w-5 text-yellow-600 mt-0.5" />
            <div className="text-sm text-yellow-800">
              <div className="font-medium">Upload completed with warnings:</div>
              <ul className="mt-1 ml-4 list-disc">
                {uploadResult.errors.map((err, index) => (
                  <li key={index}>{err}</li>
                ))}
              </ul>
            </div>
          </div>
        )}

        {/* Ingestion Warnings */}
        {uploadResult && uploadResult.warnings && uploadResult.warnings.length > 0 && (
          <div className="flex items-start gap-2 p-4 border border-yellow-200 bg-yellow-50 rounded-lg">
            <AlertCircle className="h-5 w-5 text-yellow-600 mt-0.5" />
            <div className="text-sm text-yellow-800">
              <div className="font-medium">Ingestion adjustments:</div>
              <ul className="mt-1 ml-4 list-disc">
                {uploadResult.warnings.map((warn, index) => (
                  <li key={index}>{warn}</li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
