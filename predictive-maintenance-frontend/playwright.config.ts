import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  timeout: 180_000,
  expect: {
    timeout: 20_000,
  },
  fullyParallel: false,
  retries: 0,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:3000',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
    ...devices['Desktop Chrome'],
  },
  webServer: [
    {
      command:
        'C:\\Users\\sachi\\OneDrive\\Desktop\\software\\manufacturing\\.venv\\Scripts\\python -m uvicorn predictive_maintenance.main:app --host 127.0.0.1 --port 8000',
      cwd: 'C:\\Users\\sachi\\OneDrive\\Desktop\\software\\manufacturing',
      url: 'http://127.0.0.1:8000/health',
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: 'npm.cmd run dev -- --host 127.0.0.1 --port 3000',
      cwd: 'C:\\Users\\sachi\\OneDrive\\Desktop\\software\\manufacturing\\predictive-maintenance-frontend',
      url: 'http://127.0.0.1:3000',
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
});
