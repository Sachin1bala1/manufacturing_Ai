# Predictive Maintenance Frontend

A React-based dashboard for monitoring industrial asset health and predictive maintenance recommendations.

## Tech Stack

- **React 18** with TypeScript
- **Vite** for build tooling
- **Tailwind CSS** for styling
- **shadcn/ui** for UI components
- **Axios** for API calls
- **Recharts** for data visualization

## Prerequisites

1. **Backend Server**: Make sure the FastAPI backend is running at `http://localhost:8000`
   ```bash
   # In the backend directory
   cd predictive_maintenance
   python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
   ```

2. **Node.js**: Version 16 or higher

## Setup Instructions

### 1. Install Dependencies

```bash
npm install
```

### 2. Start Development Server

```bash
npm run dev
```

The application will be available at `http://localhost:3000`

### 3. Build for Production

```bash
npm run build
npm run preview
```

## Project Structure

```
predictive-maintenance-frontend/
├── public/                 # Static assets
├── src/
│   ├── components/         # Reusable UI components
│   │   ├── ui/            # shadcn/ui components
│   │   ├── FileUpload.tsx # File upload component
│   │   └── RiskTable.tsx  # Asset risk table
│   ├── lib/               # Utilities and API client
│   │   ├── api.ts         # Axios API client
│   │   └── utils.ts       # Utility functions
│   ├── pages/             # Page components
│   │   └── Dashboard.tsx  # Main dashboard
│   ├── types/             # TypeScript type definitions
│   │   └── api.ts         # API response types
│   ├── App.tsx            # Main app component
│   ├── main.tsx           # App entry point
│   └── index.css          # Global styles
├── package.json           # Dependencies and scripts
├── tailwind.config.ts     # Tailwind configuration
├── vite.config.ts         # Vite configuration
└── tsconfig.json          # TypeScript configuration
```

## Features

### File Upload Panel
- Upload sensor data CSV files
- Upload maintenance log CSV files (optional)
- File validation and error handling
- Upload progress and status feedback

### Risk Dashboard
- Real-time asset risk assessment
- Color-coded risk levels (Green/Yellow/Red)
- Responsive table that converts to cards on mobile
- Risk scores from 0-100 based on engineering logic

### Key Design Principles

- **Clean & Industrial**: White/gray backgrounds, high contrast text
- **Professional**: No consumer-style animations or playful colors
- **Mobile-Responsive**: Works on phones, tablets, and desktops
- **Risk-Focused**: Color + number for risk visualization
- **Action-Oriented**: Clear maintenance verbs (Inspect, Replace, Monitor)

## API Integration

The frontend connects to the FastAPI backend at `http://localhost:8000`:

- `POST /upload` - Upload CSV files
- `GET /risk_summary` - Get risk assessments
- `GET /health` - System health check

## Development

### Adding New Components

1. Use shadcn/ui components from `src/components/ui/`
2. Follow the established design patterns
3. Ensure mobile responsiveness

### API Calls

Use the centralized API client in `src/lib/api.ts`:

```typescript
import { apiClient } from '../lib/api';

// Get risk summary
const riskData = await apiClient.getRiskSummary();

// Upload files
const result = await apiClient.uploadData(sensorFile, maintenanceFile);
```

### Styling

- Use Tailwind CSS classes
- Follow the established color scheme
- Ensure proper contrast ratios
- Test on mobile devices

## Deployment

1. Build the application:
   ```bash
   npm run build
   ```

2. Serve the `dist/` directory with any static file server

3. Ensure the backend API is accessible from the frontend domain

## Troubleshooting

### Backend Connection Issues
- Verify the backend is running at `http://localhost:8000`
- Check browser console for CORS errors
- Ensure both frontend and backend are running

### Build Issues
- Clear node_modules: `rm -rf node_modules && npm install`
- Check Node.js version: `node --version`

### TypeScript Errors
- Run type checking: `npm run build`
- Check import paths and type definitions

## Contributing

1. Follow the established code style
2. Ensure mobile responsiveness
3. Test with both backend running and offline
4. Update documentation for new features
