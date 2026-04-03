import { fileURLToPath } from 'url';
import path from 'path';
import { expect, test } from '@playwright/test';

const currentDir = path.dirname(fileURLToPath(import.meta.url));
const manufacturingRoot = path.resolve(currentDir, '..', '..');
const sensorDataPath = path.join(manufacturingRoot, 'manufacturing_sensor_test_data.csv');
const maintenanceLogsPath = path.join(
  manufacturingRoot,
  'predictive_maintenance',
  'example_maintenance_logs.csv'
);

test.describe.serial('manufacturing app end-to-end flows', () => {
  test('covers dashboard, compare, analyzer, and doe flows', async ({ page }) => {
    test.setTimeout(300_000);

    await page.goto('/');
    await expect(page.getByRole('heading', { name: /One manufacturing app/i })).toBeVisible();
    await expect(page.getByText('AI Data Analysis')).toBeVisible();
    await page.getByRole('link', { name: 'Preventive Maintenance' }).click();
    await expect(page.getByRole('heading', { name: 'Preventive Maintenance' })).toBeVisible();
    await expect(page.getByText('DOE Validation')).toBeVisible();

    const dashboardUpload = page.waitForResponse(
      (response) =>
        response.url().includes('/upload') && response.request().method() === 'POST' && response.ok()
    );
    await page.locator('input[type="file"]').nth(0).setInputFiles(sensorDataPath);
    await page.locator('input[type="file"]').nth(1).setInputFiles(maintenanceLogsPath);
    await page.getByRole('button', { name: 'Upload Data' }).click();
    await dashboardUpload;
    await expect(page.getByText('Upload successful!')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Asset Risk Assessment' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Engineering Copilot (Decision Support)' })).toBeVisible();

    await page.getByPlaceholder('Ask about this asset: e.g., Why is it high risk?').fill(
      'Why is this asset at risk?'
    );
    await page.getByRole('button', { name: 'Ask' }).click();
    await expect(page.getByText('Summary')).toBeVisible();

    await page.getByRole('link', { name: 'Baseline vs Experiment' }).click();
    await expect(page.getByRole('heading', { name: 'Baseline vs Experiment Analysis' })).toBeVisible();
    await page.locator('input[type="file"]').nth(0).setInputFiles(sensorDataPath);
    await page.locator('input[type="file"]').nth(1).setInputFiles(sensorDataPath);
    await page.getByRole('button', { name: 'Run Comparison' }).click();
    await expect(page.getByRole('heading', { name: 'Executive Summary' })).toBeVisible({ timeout: 120_000 });
    await expect(page.getByRole('heading', { name: 'Engineering Copilot (Baseline vs Experiment)' })).toBeVisible();

    await page.getByPlaceholder('Ask about the comparison: e.g., Which signal drives the deviation?').fill(
      'Which signal matters most here?'
    );
    await page.getByRole('button', { name: 'Ask' }).click();
    await expect(page.getByText('Conversation Memory')).toBeVisible({ timeout: 60_000 });

    await page.getByRole('link', { name: 'Engineering Analyzer' }).click();
    await expect(page.getByRole('heading', { name: 'Dataset Upload' })).toBeVisible();
    await page.locator('input[type="file"]').nth(0).setInputFiles(sensorDataPath);
    await page.getByRole('button', { name: 'Generate Analysis Plan' }).click();
    await expect(page.getByRole('heading', { name: 'Dataset Preview' })).toBeVisible({ timeout: 120_000 });
    await page.getByLabel('Approve plan for execution').check();
    await page.getByRole('button', { name: 'Run Analysis' }).click();
    await expect(page.getByRole('heading', { name: 'Results Panel' })).toBeVisible({ timeout: 120_000 });
    await expect(page.getByRole('heading', { name: 'Engineering Copilot (Analyzer)' })).toBeVisible();

    await page.getByPlaceholder('Ask about the analyzer results: e.g., Which signal looks unstable?').fill(
      'Which signal looks unstable?'
    );
    await page.getByRole('button', { name: 'Ask' }).click();
    await expect(page.getByText('Conversation Memory')).toBeVisible({ timeout: 60_000 });

    await page.getByRole('link', { name: 'DOE Validation' }).click();
    await expect(page.getByRole('heading', { name: 'Upload & Mapping' })).toBeVisible();
    await page.locator('input[type="file"]').nth(0).setInputFiles(sensorDataPath);
    await page.locator('input[type="file"]').nth(1).setInputFiles(sensorDataPath);
    await page.getByPlaceholder('Process name').fill('Pump Stability Trial');
    await page.getByPlaceholder('Engineer').fill('Codex');
    await page.getByPlaceholder('Baseline description').fill('Baseline operating window');
    await page.getByPlaceholder('Experiment description').fill('Experiment operating window');
    await page.getByRole('button', { name: 'Run DOE Comparison' }).click();
    await expect(page.getByRole('heading', { name: 'Quantitative Comparison Table' })).toBeVisible({
      timeout: 120_000,
    });
    await page.getByRole('button', { name: /Show .*% Chart/ }).click();
    await expect(page.getByRole('heading', { name: 'Stability & Process Risk' })).toBeVisible();
    await page.getByRole('button', { name: 'DOE Validation Report' }).click();
    await expect(page.getByRole('heading', { name: 'DOE Validation Report' })).toBeVisible();
  });
});
