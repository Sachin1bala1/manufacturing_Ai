import { BrowserRouter, NavLink, Routes, Route } from 'react-router-dom';
import { Factory } from 'lucide-react';
import { ManufacturingHome } from './pages/ManufacturingHome';
import { Dashboard } from './pages/Dashboard';
import { Compare } from './pages/Compare';
import { Analyzer } from './pages/Analyzer';
import { Doe } from './pages/Doe';
import { LiveMonitoring } from './pages/LiveMonitoring';
import './index.css';

const navItems = [
  { to: '/', label: 'Home', end: true },
  { to: '/maintenance', label: 'Preventive Maintenance' },
  { to: '/compare', label: 'Baseline vs Experiment' },
  { to: '/analyzer', label: 'AI Data Analysis' },
  { to: '/live-monitoring', label: 'Live Drift AI' },
  { to: '/doe', label: 'DOE Validation' },
];

function App() {
  return (
    <BrowserRouter>
      <div className="App min-h-screen bg-slate-100">
        <nav className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur">
          <div className="mx-auto flex max-w-7xl flex-col gap-3 px-4 py-3 md:flex-row md:items-center md:justify-between md:px-6">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-slate-950 text-white">
                <Factory className="h-5 w-5" />
              </div>
              <div>
                <div className="text-xs uppercase tracking-[0.24em] text-slate-500">Manufacturing</div>
                <div className="text-sm font-semibold text-slate-950">Operations Intelligence</div>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              {navItems.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    `rounded-full px-3 py-2 transition-colors ${
                      isActive
                        ? 'bg-slate-950 text-white'
                        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-950'
                    }`
                  }
                >
                  {item.label}
                </NavLink>
              ))}
            </div>
          </div>
        </nav>
        <Routes>
          <Route path="/" element={<ManufacturingHome />} />
          <Route path="/maintenance" element={<Dashboard />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/analyzer" element={<Analyzer />} />
          <Route path="/live-monitoring" element={<LiveMonitoring />} />
          <Route path="/doe" element={<Doe />} />
        </Routes>
      </div>
    </BrowserRouter>
  );
}

export default App;
